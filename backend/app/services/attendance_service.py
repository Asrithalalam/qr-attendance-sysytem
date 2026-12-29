from datetime import date
from uuid import UUID

from asyncpg import Connection

from app.core.config import LATE_GRACE_MINUTES
from app.services.qr_service import validate_qr_token_for_marking
from app.services.settings_service import get_institution_settings
from app.services.student_service import StudentNotFoundError
from app.utils.attendance_time import calculate_attendance_status
from app.utils.geofence import (
    calculate_haversine_distance_metres,
    is_within_geofence,
)


class StudentInactiveError(Exception):
    pass


class SettingsNotConfiguredError(Exception):
    pass


class OutsideGeofenceError(Exception):
    def __init__(self, distance_metres: float, allowed_radius: int):
        self.distance_metres = distance_metres
        self.allowed_radius = allowed_radius
        super().__init__(
            f"You are outside the allowed geofence ({distance_metres:.1f}m away; max {allowed_radius}m)"
        )


class DuplicateAttendanceError(Exception):
    pass


async def mark_attendance(
    db: Connection,
    user_id: UUID | str,
    raw_qr_token: str,
    latitude: float,
    longitude: float,
) -> dict:
    """Validate QR token, geofence, server time, and record attendance atomically."""
    uid = UUID(str(user_id))

    student = await db.fetchrow(
        "SELECT id, is_active FROM students WHERE user_id = $1",
        uid,
    )
    if student is None:
        raise StudentNotFoundError("Student profile not found for this user")
    if not student["is_active"]:
        raise StudentInactiveError("Student account is inactive")

    settings = await get_institution_settings(db)
    if settings is None:
        raise SettingsNotConfiguredError(
            "Institution settings have not been configured yet"
        )

    insert_query = """
        INSERT INTO attendance (
            student_id,
            session_id,
            marked_at,
            latitude,
            longitude,
            distance_metres,
            attendance_status,
            created_at
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $3)
        ON CONFLICT (student_id, session_id) DO NOTHING
        RETURNING
            id,
            student_id,
            session_id,
            marked_at,
            latitude,
            longitude,
            distance_metres,
            attendance_status,
            created_at
    """

    async with db.transaction():
        # Always use PostgreSQL server time, never a client-provided timestamp
        db_now = await db.fetchval("SELECT NOW()")

        token_info = await validate_qr_token_for_marking(
            db,
            raw_token=raw_qr_token,
            db_now=db_now,
            tz_name=settings["timezone"],
        )

        distance_metres = calculate_haversine_distance_metres(
            latitude,
            longitude,
            settings["latitude"],
            settings["longitude"],
        )

        if not is_within_geofence(distance_metres, settings["geofence_radius"]):
            raise OutsideGeofenceError(
                distance_metres=distance_metres,
                allowed_radius=settings["geofence_radius"],
            )

        attendance_status = calculate_attendance_status(
            marked_at=db_now,
            opening_time=settings["opening_time"],
            tz_name=settings["timezone"],
            grace_minutes=LATE_GRACE_MINUTES,
        )

        row = await db.fetchrow(
            insert_query,
            student["id"],
            token_info["session_id"],
            db_now,
            latitude,
            longitude,
            distance_metres,
            attendance_status,
        )
        if row is None:
            raise DuplicateAttendanceError("Attendance already marked for this session")

    result = dict(row)
    result["session_date"] = token_info["session_date"]
    return result


async def list_my_attendance(
    db: Connection,
    user_id: UUID | str,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    uid = UUID(str(user_id))

    student = await db.fetchrow(
        "SELECT id FROM students WHERE user_id = $1",
        uid,
    )
    if student is None:
        raise StudentNotFoundError("Student profile not found for this user")

    conditions = ["a.student_id = $1"]
    params: list = [student["id"]]

    if date_from is not None:
        params.append(date_from)
        conditions.append(f"s.session_date >= ${len(params)}")

    if date_to is not None:
        params.append(date_to)
        conditions.append(f"s.session_date <= ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}"

    params.append(limit)
    limit_idx = len(params)
    params.append(offset)
    offset_idx = len(params)

    query = f"""
        SELECT
            a.id,
            a.student_id,
            a.session_id,
            s.session_date,
            a.marked_at,
            a.latitude,
            a.longitude,
            a.distance_metres,
            a.attendance_status,
            a.created_at
        FROM attendance a
        JOIN attendance_sessions s ON s.id = a.session_id
        {where_clause}
        ORDER BY s.session_date DESC, a.marked_at DESC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
    """

    rows = await db.fetch(query, *params)
    return [dict(row) for row in rows]
