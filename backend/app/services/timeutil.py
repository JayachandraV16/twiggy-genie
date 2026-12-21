"""Time helpers. Everything is Asia/Kolkata. Tests pass `now` to set the clock."""
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist(now: datetime | None = None) -> datetime:
    """Return `now` in IST, or the real current time if not given."""
    if now is None:
        return datetime.now(IST)
    return now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)


def is_within_hours(open_hours: str, now: datetime | None = None) -> bool:
    """open_hours looks like '10:00-23:00' or '18:00-02:00' (crosses midnight)."""
    start_s, end_s = open_hours.split("-")
    start = time.fromisoformat(start_s)
    end = time.fromisoformat(end_s)
    t = now_ist(now).time()
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # window crosses midnight


def to_utc(dt: datetime) -> datetime:
    """Always work in UTC. SQLite returns naive datetimes; treat those as UTC."""
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def now_utc(now: datetime | None = None) -> datetime:
    """`now` converted to UTC, or the real current time."""
    return to_utc(now) if now else datetime.now(timezone.utc)
