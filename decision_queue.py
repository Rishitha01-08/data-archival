"""Convert audited cost recommendations into operator next steps."""

from decimal import Decimal


def attach_actions(recommendations, forecasts=None):
    for row in recommendations:
        status = row["status"]
        estimates = row.get("estimates_usd", {})
        current = estimates.get(row["current_storage_class"], {}).get("total")
        proposed = estimates.get(row["recommended_storage_class"], {}).get("total")
        saving = Decimal(current) - Decimal(proposed) if current is not None and proposed is not None else None
        forecast = (forecasts or {}).get(row["object_id"])
        if status == "transition":
            action = "Review archive candidate"
            next_step = "Check the workload and cost assumptions, then route the proposed move to the storage owner for approval."
        elif status == "keep":
            action = "Keep current class"
            next_step = "Leave the object in its current class. Recheck after the workload or policy changes."
        elif status == "insufficient_pricing":
            action = "Verify regional pricing"
            next_step = "Resolve the missing rate for the current class before comparing storage options."
        else:
            action = "Resolve missing evidence"
            next_step = "Resolve the issue shown below and rerun the analysis."
        row["review"] = {
            "action": action,
            "next_step": next_step,
            "first_month_savings_usd": f"{saving:.8f}" if saving is not None else None,
            "forecast": forecast,
        }
    return recommendations
