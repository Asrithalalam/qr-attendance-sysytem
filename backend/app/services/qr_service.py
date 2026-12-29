from datetime import datetime
from uuid import UUID

from asyncpg import Connection

from app.core.config import QR_TOKEN_EXPIRE_SECONDS
from app.services.session_service import (
    SessionAlreadyClosedError,
    SessionNotFoundError,
)
from app.utils.attendance_time import get_local_date
from app.utils.qr_tokens import generate_raw_qr_token, hash_qr_token


class InvalidQRTokenError(Exception):
    pass


class QRTokenExpiredError(Exception):
    pass


class QRTokenRevokedError(Exception):
    pass


class QRSessionDateMismatchError(Exception):
    pass


async def generate_session_qr_token(
    db: Connection,
    session_id: UUID,
    expire_seconds: int = QR_TOKEN_EXPIRE_SECONDS,
) -> dict:
    """Rotate the active QR token for an ACTIVE attendance session.

    Revokes any previous unrevoked tokens for the session atomically, stores
    only the SHA-256 hash in qr_tokens using PostgreSQL server time, and
    returns the raw token ONLY in this response.
    """
    if expire_seconds <= 0:
        raise ValueError("expire_seconds must be positive")

    select_session_query = """
        SELECT id, session_date, status
        FROM attendance_sessions
        WHERE id = $1
        FOR UPDATE
    """

    revoke_existing_query = """
        UPDATE qr_tokens
        SET revoked_at = GREATEST(NOW(), created_at)
        WHERE session_id = $1
          AND revoked_at IS NULL
    """

    insert_token_query = """
        INSERT INTO qr_tokens (session_id, token_hash, created_at, expires_at)
        VALUES ($1, $2, NOW(), NOW() + ($3 * INTERVAL '1 second'))
        RETURNING id, session_id, created_at, expires_at
    """

    raw_token = generate_raw_qr_token()
    token_hash = hash_qr_token(raw_token)

    async with db.transaction():
        session = await db.fetchrow(select_session_query, session_id)
        if session is None:
            raise SessionNotFoundError("Attendance session not found")
        if session["status"] != "ACTIVE":
            raise SessionAlreadyClosedError(
                "Cannot generate QR token for a closed attendance session"
            )

        await db.execute(revoke_existing_query, session_id)
        row = await db.fetchrow(
            insert_token_query,
            session_id,
            token_hash,
            expire_seconds,
        )

    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "token": raw_token,
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "expires_in_seconds": expire_seconds,
    }


async def revoke_session_qr_tokens(db: Connection, session_id: UUID) -> dict:
    """Revoke all unrevoked QR tokens for a session."""
    select_session_query = """
        SELECT id
        FROM attendance_sessions
        WHERE id = $1
        FOR UPDATE
    """

    revoke_query = """
        UPDATE qr_tokens
        SET revoked_at = GREATEST(NOW(), created_at)
        WHERE session_id = $1
          AND revoked_at IS NULL
    """

    async with db.transaction():
        session = await db.fetchrow(select_session_query, session_id)
        if session is None:
            raise SessionNotFoundError("Attendance session not found")

        result = await db.execute(revoke_query, session_id)

    # asyncpg execute returns strings like "UPDATE 1"
    revoked_count = int(result.split()[-1]) if result else 0
    return {"session_id": session_id, "revoked_count": revoked_count}


async def get_active_qr_token_status(db: Connection, session_id: UUID) -> dict:
    """Return metadata for the currently active QR token without exposing secrets."""
    session = await db.fetchrow(
        "SELECT id FROM attendance_sessions WHERE id = $1",
        session_id,
    )
    if session is None:
        raise SessionNotFoundError("Attendance session not found")

    row = await db.fetchrow(
        """
        SELECT id, created_at, expires_at
        FROM qr_tokens
        WHERE session_id = $1
          AND revoked_at IS NULL
          AND expires_at > NOW()
        ORDER BY created_at DESC
        LIMIT 1
        """,
        session_id,
    )

    if row is None:
        return {
            "session_id": session_id,
            "has_active_token": False,
            "qr_token_id": None,
            "created_at": None,
            "expires_at": None,
        }

    return {
        "session_id": session_id,
        "has_active_token": True,
        "qr_token_id": row["id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


async def validate_qr_token_for_marking(
    db: Connection,
    raw_token: str,
    db_now: datetime,
    tz_name: str,
) -> dict:
    """Validate a raw QR token against DB hash, session state, revocation, expiry, and date.

    Must be called inside the attendance-marking transaction so the FOR SHARE
    lock prevents a concurrent close_session from racing with the insert.
    """
    cleaned = raw_token.strip()
    if not cleaned:
        raise InvalidQRTokenError("QR token is required")

    token_hash = hash_qr_token(cleaned)

    query = """
        SELECT
            qt.id AS token_id,
            qt.session_id,
            qt.expires_at,
            qt.revoked_at,
            qt.created_at,
            s.session_date,
            s.status AS session_status
        FROM qr_tokens qt
        JOIN attendance_sessions s ON s.id = qt.session_id
        WHERE qt.token_hash = $1
        FOR SHARE OF s
    """

    row = await db.fetchrow(query, token_hash)
    if row is None:
        raise InvalidQRTokenError("Invalid QR token")

    if row["session_status"] != "ACTIVE":
        raise SessionAlreadyClosedError("Attendance session is closed")

    if row["revoked_at"] is not None:
        raise QRTokenRevokedError("QR token has been revoked")

    if row["expires_at"] <= db_now:
        raise QRTokenExpiredError("QR token has expired")

    today_local = get_local_date(db_now, tz_name=tz_name)
    if row["session_date"] != today_local:
        raise QRSessionDateMismatchError("QR token is not valid for today's session")

    return dict(row)
