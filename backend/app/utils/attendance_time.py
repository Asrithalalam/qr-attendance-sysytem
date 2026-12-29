from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.core.config import DEFAULT_TIMEZONE, LATE_GRACE_MINUTES


AttendanceStatus = Literal["ON_TIME", "LATE"]


def get_local_date(
    dt: datetime | None = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> date:
    """Return the calendar date in the given institution timezone."""
    tz = ZoneInfo(tz_name)
    if dt is None:
        return datetime.now(tz).date()
    if dt.tzinfo is None:
        raise ValueError("dt must be timezone-aware")
    return dt.astimezone(tz).date()


def calculate_attendance_status(
    marked_at: datetime,
    opening_time: time,
    tz_name: str = DEFAULT_TIMEZONE,
    grace_minutes: int = LATE_GRACE_MINUTES,
) -> AttendanceStatus:
    """Determine ON_TIME vs LATE in the institution timezone.

    With opening_time=09:00 and grace_minutes=30 in Asia/Kolkata:
    - Before 09:31:00 (including 09:00:00 through 09:30:59) -> ON_TIME
    - 09:31:00 or later -> LATE
    """
    if marked_at.tzinfo is None:
        raise ValueError("marked_at must be timezone-aware")
    if grace_minutes < 0:
        raise ValueError("grace_minutes must be non-negative")

    tz = ZoneInfo(tz_name)
    local_marked_at = marked_at.astimezone(tz)

    opening_dt = datetime.combine(
        local_marked_at.date(),
        opening_time,
        tzinfo=tz,
    )
    on_time_limit = opening_dt + timedelta(minutes=grace_minutes)
    late_start = on_time_limit.replace(second=0, microsecond=0) + timedelta(minutes=1)

    if local_marked_at < late_start:
        return "ON_TIME"
    return "LATE"
