# scripts/enforce_cutoff.py
import datetime, zoneinfo

TZ = zoneinfo.ZoneInfo("America/Los_Angeles")

def cutoff_for_service_date(service_date_str: str) -> datetime.datetime:
    """Return cutoff dt = 10:00 PM PT the night before the service date (YYYY-MM-DD)."""
    d = datetime.date.fromisoformat(service_date_str)
    cutoff_day = d - datetime.timedelta(days=1)
    return datetime.datetime.combine(cutoff_day, datetime.time(22, 0, tzinfo=TZ))

def is_after_cutoff(now: datetime.datetime, service_date_str: str) -> bool:
    return now.astimezone(TZ) > cutoff_for_service_date(service_date_str)

