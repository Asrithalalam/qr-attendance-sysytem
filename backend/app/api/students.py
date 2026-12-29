from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_admin, require_student
from app.schemas.student import StudentResponse, StudentUpdateRequest
from app.services.batch_service import (
    AmbiguousBatchError,
    BatchInactiveError,
    BatchNotFoundError,
)
from app.services.student_service import (
    RollNumberAlreadyExistsError,
    StudentNotFoundError,
    get_student_by_id,
    get_student_by_user_id,
    list_students,
    update_student,
)


router = APIRouter(prefix="/api/students", tags=["Students"])


@router.get("/me", response_model=StudentResponse)
async def read_my_student_profile(
    db: Connection = Depends(get_db),
    current_user: dict = Depends(require_student),
):
    try:
        return await get_student_by_user_id(db, current_user["id"])
    except StudentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.get("", response_model=list[StudentResponse])
async def read_students(
    batch_number: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    search: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    return await list_students(
        db,
        batch_number=batch_number,
        is_active=is_active,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/{student_id}", response_model=StudentResponse)
async def read_student(
    student_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await get_student_by_id(db, student_id)
    except StudentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.patch("/{student_id}", response_model=StudentResponse)
async def modify_student(
    student_id: UUID,
    request: StudentUpdateRequest,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    updates = request.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one field must be provided for update",
        )

    for required_field in ("full_name", "roll_number", "batch_number", "is_active"):
        if required_field in updates and updates[required_field] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{required_field} cannot be null",
            )

    try:
        return await update_student(db, student_id, updates)
    except StudentNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except BatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except BatchInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except (AmbiguousBatchError, RollNumberAlreadyExistsError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
