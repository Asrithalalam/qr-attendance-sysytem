from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_admin
from app.schemas.batch import (
    BatchCreateRequest,
    BatchResponse,
    BatchUpdateRequest,
)
from app.services.batch_service import (
    BatchAlreadyExistsError,
    BatchNotFoundError,
    create_batch,
    get_batch_by_id,
    list_active_batches,
    list_all_batches,
    update_batch,
)


router = APIRouter(prefix="/api/batches", tags=["Batches"])


@router.get("", response_model=list[BatchResponse])
async def get_active_batches(
    db: Connection = Depends(get_db),
):
    return await list_active_batches(db)


@router.get("/all", response_model=list[BatchResponse])
async def get_all_batches(
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    return await list_all_batches(db)


@router.get("/{batch_id}", response_model=BatchResponse)
async def read_batch(
    batch_id: UUID,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await get_batch_by_id(db, batch_id)
    except BatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )


@router.post("", response_model=BatchResponse, status_code=status.HTTP_201_CREATED)
async def create_new_batch(
    request: BatchCreateRequest,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    try:
        return await create_batch(
            db,
            batch_name=request.batch_name,
            description=request.description,
            is_active=request.is_active,
        )
    except BatchAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )


@router.patch("/{batch_id}", response_model=BatchResponse)
async def modify_batch(
    batch_id: UUID,
    request: BatchUpdateRequest,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    updates = request.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one field must be provided for update",
        )
    if "batch_name" in updates and updates["batch_name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="batch_name cannot be null",
        )
    if "is_active" in updates and updates["is_active"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="is_active cannot be null",
        )

    try:
        return await update_batch(db, batch_id, updates)
    except BatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except BatchAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
