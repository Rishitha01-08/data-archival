"""Estimate online-tier costs from explicit, source-linked provider profiles."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit


RATE_FIELDS = ("storage_per_unit_month", "read_per_request", "retrieval_per_unit",
               "transition_per_object")


def rate(tier, name):
    try:
        value = Decimal(str(tier[name]))
    except (KeyError, InvalidOperation) as error:
        raise ValueError(f"Missing or invalid rate: {name}") from error
    if not value.is_finite() or value < 0 or value > 10**9:
        raise ValueError(f"Invalid nonnegative rate: {name}")
    return value


def count(item, name):
    value = item.get(name)
    if type(value) is not int or not 0 <= value <= 10**12:
        raise ValueError(f"{name} must be a nonnegative integer up to one trillion")
    return value


def identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value):
        raise ValueError(f"Invalid {label}")
    return value


def load_online_adapters(document, workloads):
    if not isinstance(document, dict) or document.get("schema_version") != "1":
        raise ValueError("Expected a version 1 online-tier profile document")
    profiles = document.get("profiles")
    if not isinstance(profiles, list) or not 1 <= len(profiles) <= 50:
        raise ValueError("Provide 1?50 provider profiles")
    adapters = {}
    for profile in profiles:
        if not isinstance(profile, dict):
            raise ValueError("Each profile must be an object")
        provider = identifier(profile.get("provider"), "provider")
        region = identifier(profile.get("region"), "region")
        if provider == "aws-s3":
            raise ValueError("The aws-s3 provider uses its bundled AWS adapter")
        if profile.get("currency") != "USD":
            raise ValueError("Online-tier profile rates must be in USD")
        if profile.get("billing_unit") not in ("GB", "GiB"):
            raise ValueError("Use GB or GiB for billing_unit")
        try:
            date.fromisoformat(profile.get("snapshot_date"))
        except (TypeError, ValueError) as error:
            raise ValueError("Provide a valid snapshot_date") from error
        source = profile.get("source_url")
        if not isinstance(source, str) or urlsplit(source).scheme != "https" or not urlsplit(source).hostname:
            raise ValueError("Provide an HTTPS source_url for the rates and tier behavior")
        tiers = profile.get("tiers")
        if not isinstance(tiers, dict) or not 1 <= len(tiers) <= 30:
            raise ValueError("Each profile requires 1?30 tiers")
        for name, tier in tiers.items():
            identifier(name, "tier")
            if not isinstance(tier, dict):
                raise ValueError("Each tier must be an object")
            for field in RATE_FIELDS:
                rate(tier, field)
            for field in ("minimum_days", "minimum_billable_bytes"):
                count(tier, field)
            destinations = tier.get("transitions_to")
            if (not isinstance(destinations, list)
                    or any(not isinstance(target, str) or target not in tiers or target == name
                           for target in destinations)
                    or len(set(destinations)) != len(destinations)):
                raise ValueError(f"Invalid transitions_to for {name}")
        adapter = adapters.setdefault(provider, OnlineTierAdapter(workloads))
        if region in adapter.regions:
            raise ValueError(f"Duplicate profile for {provider}/{region}")
        adapter.regions[region] = profile
    return adapters


class OnlineTierAdapter:
    """Online access only. Cross-tier mechanics are declared by each profile."""

    def __init__(self, workloads):
        self.regions = {}
        self.workloads = workloads

    def profile(self, policy):
        profile = self.regions.get(policy["region"])
        if profile is None:
            raise ValueError(f"No online-tier profile for {policy['provider']}/{policy['region']}")
        return profile

    def eligible(self, policy, size_bytes, decision_date):
        tiers = self.profile(policy)["tiers"]
        current = policy["current_storage_class"]
        if current not in tiers:
            raise ValueError(f"Unsupported storage class {current!r} in this profile")
        minimum = tiers[current]["minimum_days"]
        entry = policy["class_entry_date"]
        if entry is not None and entry > decision_date:
            raise ValueError("class_entry_date is after the decision date")
        if minimum and entry is None:
            raise ValueError(f"class_entry_date is required for {current}")
        if minimum and (decision_date - entry).days < minimum:
            return [], ["Current class minimum storage duration has not elapsed."]
        eligible, blocked = [], []
        for target in tiers[current]["transitions_to"]:
            if policy["minimum_retention_days"] < tiers[target]["minimum_days"]:
                blocked.append(f"{target}: remaining retention is shorter than its minimum storage duration.")
            else:
                eligible.append(target)
        return eligible, blocked

    def pricing_issues(self, policy, storage_class, transition):
        tier = self.profile(policy)["tiers"][storage_class]
        if rate(tier, "retrieval_per_unit") and policy["verified_read_count"]:
            row = self.workloads.get(policy["object_id"])
            if row is None:
                return [{"rate": "retrieval_per_unit", "reason": "Supply retrieved bytes for the analysis window."}]
            if int(row["retrieved_bytes"]) == 0:
                return [{"rate": "retrieval_per_unit", "reason": "Positive reads need a positive retrieved-byte estimate."}]
        return []

    def quote(self, policy, storage_class, size_bytes, verified_reads, month_factor, transition):
        profile = self.profile(policy)
        tier = profile["tiers"][storage_class]
        unit = Decimal(10**9 if profile["billing_unit"] == "GB" else 2**30)
        row = self.workloads.get(policy["object_id"], {})
        downloaded = Decimal(row.get("retrieved_bytes", "0"))
        additional = Decimal(row.get("additional_get_requests", "0"))
        charges = {
            "storage": Decimal(max(size_bytes, tier["minimum_billable_bytes"])) / unit * rate(tier, "storage_per_unit_month"),
            "get_requests": (Decimal(verified_reads) + additional) * month_factor * rate(tier, "read_per_request"),
            "retrieval_bytes": downloaded / unit * month_factor * rate(tier, "retrieval_per_unit"),
            "transition": rate(tier, "transition_per_object") if transition else Decimal(0),
        }
        return {**charges, "total": sum(charges.values())}
