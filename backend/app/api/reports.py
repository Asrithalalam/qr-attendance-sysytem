from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_admin
from app.schemas.attendance import AttendanceStatus
from app.schemas.report import (
    AbsenteeItem,
    BatchAttendanceReport,
    SessionAttendanceItem,
    SessionSummaryReport,
    StudentAttendanceReport,
)
from app.services.batch_service import AmbiguousBatchError, BatchNotFoundError
from app.services.report_service import (
    get_batch_attendance_report,
    get_session_absentees,
    get_session_attendance_list,
    get_session_summary_report,
    get_student_attendance_report,
)
from app.services.session_service import SessionNotFoundError
from app.services.student_service import StudentNotFoundError


router = APIRouter(prefix="/api/reports", tags=["Reports"])


def _validate_date_range(date_from: date | None, date_to: date | None) -> None:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to",
        )


def _validate_batch_number_param(batch_number: str | None) -> str | None:
    if batch_number is None:
        return None
    cleaned = batch_number.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="batch_number cannot be empty or whitespace only",
        )
    return cleaned


@router.get("/sessions/{session_id}/summary", response_model=SessionSummaryReport)
async def read_session_summary(
    session_id: UUID,
    batch_number: str | None = Query(default=None),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    cleaned_batch = _validate_batch_number_param(batch_number)
    try:
        return await get_session_summary_report(db, session_id, batch_number=cleaned_batch)
    except (SessionNotFoundError, BatchNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AmbiguousBatchError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/sessions/{session_id}/absentees", response_model=list[AbsenteeItem])
async def read_session_absentees(
    session_id: UUID,
    batch_number: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    cleaned_batch = _validate_batch_number_param(batch_number)
    try:
        return await get_session_absentees(
            db,
            session_id,
            batch_number=cleaned_batch,
            limit=limit,
            offset=offset,
        )
    except (SessionNotFoundError, BatchNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AmbiguousBatchError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get(
    "/sessions/{session_id}/attendance",
    response_model=list[SessionAttendanceItem],
)
async def read_session_attendance(
    session_id: UUID,
    batch_number: str | None = Query(default=None),
    attendance_status: AttendanceStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    cleaned_batch = _validate_batch_number_param(batch_number)
    try:
        return await get_session_attendance_list(
            db,
            session_id,
            batch_number=cleaned_batch,
            attendance_status=attendance_status,
            limit=limit,
            offset=offset,
        )
    except (SessionNotFoundError, BatchNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except AmbiguousBatchError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/students/{student_id}", response_model=StudentAttendanceReport)
async def read_student_report(
    student_id: UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    _validate_date_range(date_from, date_to)
    try:
        return await get_student_attendance_report(
            db,
            student_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    except StudentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/batches/{batch_id}", response_model=BatchAttendanceReport)
async def read_batch_report(
    batch_id: UUID,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    _validate_date_range(date_from, date_to)
    try:
        return await get_batch_attendance_report(
            db,
            batch_id,
            date_from=date_from,
            date_to=date_to,
        )
    except BatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
