from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel


SessionStatus = Literal["ACTIVE", "CLOSED"]


class AttendanceSessionResponse(BaseModel):
    id: UUID
    session_date: date
    status: SessionStatus
    created_by: UUID
    created_at: datetime
    closed_at: datetime | None = None
