from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_student
from app.schemas.attendance import AttendanceMarkRequest, AttendanceResponse
from app.services.attendance_service import (
    DuplicateAttendanceError,
    OutsideGeofenceError,
    SettingsNotConfiguredError,
    StudentInactiveError,
    list_my_attendance,
    mark_attendance,
)
from app.services.qr_service import (
    InvalidQRTokenError,
    QRSessionDateMismatchError,
    QRTokenExpiredError,
    QRTokenRevokedError,
)
from app.services.session_service import SessionAlreadyClosedError
from app.services.student_service import StudentNotFoundError


router = APIRouter(prefix="/api/attendance", tags=["Attendance"])


@router.post(
    "/mark",
    response_model=AttendanceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def mark_student_attendance(
    request: AttendanceMarkRequest,
    db: Connection = Depends(get_db),
    current_user: dict = Depends(require_student),
):
    try:
        return await mark_attendance(
            db,
            user_id=current_user["id"],
            raw_qr_token=request.qr_token,
            latitude=request.latitude,
            longitude=request.longitude,
        )
    except StudentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except (StudentInactiveError, OutsideGeofenceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    except SettingsNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except (
        InvalidQRTokenError,
        QRTokenExpiredError,
        QRTokenRevokedError,
        QRSessionDateMismatchError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except (SessionAlreadyClosedError, DuplicateAttendanceError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.get("/me", response_model=list[AttendanceResponse])
async def read_my_attendance(
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    current_user: dict = Depends(require_student),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_from cannot be after date_to",
        )
    try:
        return await list_my_attendance(
            db,
            user_id=current_user["id"],
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    except StudentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
