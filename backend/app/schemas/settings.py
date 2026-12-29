import math
from datetime import datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from app.core.config import DEFAULT_TIMEZONE


class InstitutionSettingsUpdate(BaseModel):
    institution_name: str = Field(min_length=1, max_length=200)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    geofence_radius: int = Field(default=50, gt=0)
    opening_time: time
    timezone: str = Field(default=DEFAULT_TIMEZONE, min_length=1, max_length=50)

    @field_validator("institution_name")
    @classmethod
    def trim_institution_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Institution name cannot be empty or whitespace only")
        return cleaned

    @field_validator("latitude", "longitude")
    @classmethod
    def ensure_finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinate must be a finite number")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Timezone cannot be empty")
        try:
            ZoneInfo(cleaned)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid IANA timezone: '{cleaned}'") from exc
        return cleaned


class InstitutionSettingsResponse(BaseModel):
    id: UUID
    institution_name: str
    latitude: float
    longitude: float
    geofence_radius: int
    opening_time: time
    timezone: str
    updated_at: datetime
