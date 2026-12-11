"""Whole UTC dates for the web analysis picker."""

from datetime import date, time, timedelta
from io import StringIO

from import_external import EVENT_FIELDS, INVENTORY_FIELDS, parse_timestamp, read_rows


DAY = timedelta(days=1)


def dates_to_window(start, last):
    """Translate inclusive calendar dates to the importer's half-open UTC window."""
    try:
        first_date, last_date = date.fromisoformat(start), date.fromisoformat(last)
        if start != first_date.isoformat() or last != last_date.isoformat() or last_date == date.max:
            raise ValueError
    except (TypeError, ValueError) as error:
        raise ValueError("Choose valid first and last UTC dates.") from error
    if last_date < first_date:
        raise ValueError("Last day must be on or after the first day.")
    end = last_date + DAY
    return f"{first_date}T00:00:00Z", f"{end}T00:00:00Z"


def csv_rows(text, fields, name):
    if isinstance(text, str):
        for _, row in read_rows(StringIO(text.removeprefix("\ufeff"), newline=""), fields, name, []):
            yield row


def suggest_window(payload):
    """Prefer full UTC days shared by complete coverage records, then use observed reads."""
    starts, ends = [], []
    for row in csv_rows(payload.get("inventory.csv"), INVENTORY_FIELDS, "inventory"):
        if row["coverage_status"] != "complete":
            continue
        try:
            start = parse_timestamp(row["coverage_start"])
            end = parse_timestamp(row["coverage_end"])
        except ValueError:
            continue
        if start < end:
            starts.append(start)
            ends.append(end)
    if starts:
        latest_start, earliest_end = max(starts), min(ends)
        first = latest_start.date()
        if latest_start.time() != time():
            first = first + DAY if first != date.max else first
        end = earliest_end.date()
        if first < end:
            return {"start_date": first.isoformat(), "last_date": (end - DAY).isoformat(),
                    "source": "shared_coverage"}

    first = last = None
    for row in csv_rows(payload.get("access-events.csv"), EVENT_FIELDS, "access events"):
        try:
            day = parse_timestamp(row["accessed_at"]).date()
        except ValueError:
            continue
        first = day if first is None else min(first, day)
        last = day if last is None else max(last, day)
    if first is not None and last < date.max:
        return {"start_date": first.isoformat(), "last_date": last.isoformat(), "source": "observed_reads"}
    return None
