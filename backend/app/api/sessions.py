from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_admin
from app.schemas.qr import (
    QRRevokeResponse,
    QRTokenGenerateResponse,
    QRTokenStatusResponse,
)
from app.schemas.session import AttendanceSessionResponse, SessionStatus
from app.services.qr_service import (
    generate_session_qr_token,
    get_active_qr_token_status,
    revoke_session_qr_tokens,
)
from app.services.session_service import (
    SessionAlreadyClosedError,
    SessionAlreadyExistsError,
    SessionNotFoundError,
    close_session,
    get_session_by_id,
    get_today_session,
    list_sessions,
    open_today_session,
)


router = APIRouter(prefix="/api/sessions", tags=["Attendance Sessions"])


@router.post(
    "",
    response_model=AttendanceSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_today_session(
    db: Connection = Depends(get_db),
    current_admin: dict = Depends(require_admin),
):
    try:
        return await open_today_session(db, created_by=current_admin["id"])
    except SessionAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.get("/today", response_model=AttendanceSessionResponse)
async def read_today_session(
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await get_today_session(db)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.get("", response_model=list[AttendanceSessionResponse])
async def read_sessions(
    session_status: SessionStatus | None = Query(default=None, alias="status"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to",
        )
    return await list_sessions(
        db,
        session_status=session_status,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/{session_id}", response_model=AttendanceSessionResponse)
async def read_session(
    session_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await get_session_by_id(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.post("/{session_id}/close", response_model=AttendanceSessionResponse)
async def close_attendance_session(
    session_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await close_session(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except SessionAlreadyClosedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.post(
    "/{session_id}/qr",
    response_model=QRTokenGenerateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_qr_for_session(
    session_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await generate_session_qr_token(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except SessionAlreadyClosedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.get("/{session_id}/qr/status", response_model=QRTokenStatusResponse)
async def read_qr_status_for_session(
    session_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await get_active_qr_token_status(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.post("/{session_id}/qr/revoke", response_model=QRRevokeResponse)
async def revoke_qr_for_session(
    session_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await revoke_session_qr_tokens(db, session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
