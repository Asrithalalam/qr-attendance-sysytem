from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.batch import _normalize_batch_name


def _strip_required_text(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be empty or whitespace only")
    return cleaned


class StudentResponse(BaseModel):
    id: UUID
    user_id: UUID
    email: EmailStr
    role: str
    full_name: str
    roll_number: str
    phone: str | None = None
    batch_id: UUID
    batch_name: str
    batch_description: str | None = None
    is_active: bool
    user_is_active: bool
    created_at: datetime


class StudentUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    roll_number: str | None = Field(default=None, min_length=1, max_length=50)
    phone: str | None = Field(default=None, max_length=20)
    batch_number: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None

    @field_validator("full_name", "roll_number")
    @classmethod
    def trim_optional_required_fields(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required_text(value)

    @field_validator("batch_number", mode="before")
    @classmethod
    def normalize_batch_number(cls, value):
        if value is None:
            return None
        return _normalize_batch_name(value)

    @field_validator("phone")
    @classmethod
    def trim_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None
