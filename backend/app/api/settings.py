from fastapi import APIRouter, Depends, HTTPException, status
from asyncpg import Connection

from app.core.dependencies import get_db, require_admin
from app.schemas.settings import (
    InstitutionSettingsResponse,
    InstitutionSettingsUpdate,
)
from app.services.settings_service import (
    get_institution_settings,
    upsert_institution_settings,
)


router = APIRouter(prefix="/api/settings", tags=["Institution Settings"])


@router.get("", response_model=InstitutionSettingsResponse)
async def read_settings(
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    settings = await get_institution_settings(db)
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Institution settings have not been configured yet",
        )
    return settings


@router.put("", response_model=InstitutionSettingsResponse)
async def update_settings(
    request: InstitutionSettingsUpdate,
    db: Connection = Depends(get_db),
    _admin: dict = Depends(require_admin),
):
    return await upsert_institution_settings(
        db,
        institution_name=request.institution_name,
        latitude=request.latitude,
        longitude=request.longitude,
        geofence_radius=request.geofence_radius,
        opening_time=request.opening_time,
        timezone=request.timezone,
    )
