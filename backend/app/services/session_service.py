from datetime import date
from uuid import UUID

from asyncpg import Connection

from app.core.config import DEFAULT_TIMEZONE
from app.services.settings_service import get_institution_settings
from app.utils.attendance_time import get_local_date


class SessionAlreadyExistsError(Exception):
    pass


class SessionNotFoundError(Exception):
    pass


class SessionAlreadyClosedError(Exception):
    pass


_SESSION_COLUMNS = """
    id,
    session_date,
    status,
    created_by,
    created_at,
    closed_at
"""


async def _get_institution_timezone(db: Connection) -> str:
    settings = await get_institution_settings(db)
    if settings and settings.get("timezone"):
        return settings["timezone"]
    return DEFAULT_TIMEZONE


async def open_today_session(db: Connection, created_by: UUID | str) -> dict:
    tz_name = await _get_institution_timezone(db)
    today = get_local_date(tz_name=tz_name)
    creator_id = UUID(str(created_by))

    query = f"""
        INSERT INTO attendance_sessions (session_date, status, created_by)
        VALUES ($1, 'ACTIVE', $2)
        ON CONFLICT (session_date) DO NOTHING
        RETURNING {_SESSION_COLUMNS}
    """

    row = await db.fetchrow(query, today, creator_id)
    if row is None:
        raise SessionAlreadyExistsError(
            f"Attendance session already exists for {today.isoformat()}"
        )
    return dict(row)


async def get_today_session(db: Connection) -> dict:
    tz_name = await _get_institution_timezone(db)
    today = get_local_date(tz_name=tz_name)

    query = f"""
        SELECT {_SESSION_COLUMNS}
        FROM attendance_sessions
        WHERE session_date = $1
    """

    row = await db.fetchrow(query, today)
    if row is None:
        raise SessionNotFoundError(
            f"No attendance session found for {today.isoformat()}"
        )
    return dict(row)


async def get_session_by_id(db: Connection, session_id: UUID) -> dict:
    query = f"""
        SELECT {_SESSION_COLUMNS}
        FROM attendance_sessions
        WHERE id = $1
    """

    row = await db.fetchrow(query, session_id)
    if row is None:
        raise SessionNotFoundError("Attendance session not found")
    return dict(row)


async def list_sessions(
    db: Connection,
    session_status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    conditions: list[str] = []
    params: list = []

    if session_status is not None:
        params.append(session_status)
        conditions.append(f"status = ${len(params)}")

    if date_from is not None:
        params.append(date_from)
        conditions.append(f"session_date >= ${len(params)}")

    if date_to is not None:
        params.append(date_to)
        conditions.append(f"session_date <= ${len(params)}")

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    params.append(limit)
    limit_idx = len(params)
    params.append(offset)
    offset_idx = len(params)

    query = f"""
        SELECT {_SESSION_COLUMNS}
        FROM attendance_sessions
        {where_clause}
        ORDER BY session_date DESC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
    """

    rows = await db.fetch(query, *params)
    return [dict(row) for row in rows]


async def close_session(db: Connection, session_id: UUID) -> dict:
    select_query = f"""
        SELECT {_SESSION_COLUMNS}
        FROM attendance_sessions
        WHERE id = $1
        FOR UPDATE
    """

    close_query = f"""
        UPDATE attendance_sessions
        SET status = 'CLOSED',
            closed_at = GREATEST(NOW(), created_at)
        WHERE id = $1
        RETURNING {_SESSION_COLUMNS}
    """

    revoke_tokens_query = """
        UPDATE qr_tokens
        SET revoked_at = GREATEST(NOW(), created_at)
        WHERE session_id = $1
          AND revoked_at IS NULL
    """

    async with db.transaction():
        current = await db.fetchrow(select_query, session_id)
        if current is None:
            raise SessionNotFoundError("Attendance session not found")

        if current["status"] == "CLOSED":
            raise SessionAlreadyClosedError("Attendance session is already closed")

        closed = await db.fetchrow(close_query, session_id)
        await db.execute(revoke_tokens_query, session_id)

    return dict(closed)
