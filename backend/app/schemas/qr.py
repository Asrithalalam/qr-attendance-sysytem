from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class QRTokenGenerateResponse(BaseModel):
    id: UUID
    session_id: UUID
    token: str
    created_at: datetime
    expires_at: datetime
    expires_in_seconds: int


class QRTokenStatusResponse(BaseModel):
    session_id: UUID
    has_active_token: bool
    qr_token_id: UUID | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None


class QRRevokeResponse(BaseModel):
    session_id: UUID
    revoked_count: int
