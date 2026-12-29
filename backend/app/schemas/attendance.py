import math
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


AttendanceStatus = Literal["ON_TIME", "LATE"]


class AttendanceMarkRequest(BaseModel):
    qr_token: str = Field(min_length=1, max_length=256)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    @field_validator("qr_token")
    @classmethod
    def trim_qr_token(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("qr_token cannot be empty or whitespace only")
        return cleaned

    @field_validator("latitude", "longitude")
    @classmethod
    def ensure_finite_coordinate(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Coordinate must be a finite number")
        return value


class AttendanceResponse(BaseModel):
    id: UUID
    student_id: UUID
    session_id: UUID
    session_date: date
    marked_at: datetime
    latitude: float
    longitude: float
    distance_metres: float
    attendance_status: AttendanceStatus
    created_at: datetime
