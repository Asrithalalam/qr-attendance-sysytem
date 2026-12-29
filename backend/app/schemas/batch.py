from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


def _normalize_batch_name(value):
    """Accept a batch number string or positive int and return a trimmed string."""
    if isinstance(value, bool):
        raise ValueError("Batch number must be a string or positive integer")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError("Batch number must be a positive integer")
        return str(value)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Batch name cannot be empty or whitespace only")
        return cleaned
    return value


class BatchCreateRequest(BaseModel):
    batch_name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    is_active: bool = True

    @field_validator("batch_name", mode="before")
    @classmethod
    def normalize_batch_name(cls, value):
        return _normalize_batch_name(value)

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class BatchUpdateRequest(BaseModel):
    batch_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    is_active: bool | None = None

    @field_validator("batch_name", mode="before")
    @classmethod
    def normalize_batch_name(cls, value):
        if value is None:
            return None
        return _normalize_batch_name(value)

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class BatchResponse(BaseModel):
    id: UUID
    batch_name: str
    description: str | None = None
    is_active: bool
    created_at: datetime
