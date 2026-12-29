from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.attendance import AttendanceStatus


class SessionSummaryReport(BaseModel):
    session_id: UUID
    session_date: date
    session_status: Literal["ACTIVE", "CLOSED"]
    batch_id: UUID | None = None
    batch_name: str | None = None
    total_active_students: int
    present_count: int
    on_time_count: int
    late_count: int
    absent_count: int
    attendance_percentage: float


class AbsenteeItem(BaseModel):
    student_id: UUID
    user_id: UUID
    full_name: str
    roll_number: str
    email: str
    phone: str | None = None
    batch_id: UUID
    batch_name: str


class SessionAttendanceItem(BaseModel):
    attendance_id: UUID
    student_id: UUID
    full_name: str
    roll_number: str
    email: str
    batch_id: UUID
    batch_name: str
    marked_at: datetime
    distance_metres: float
    attendance_status: AttendanceStatus


class StudentAttendanceHistoryItem(BaseModel):
    attendance_id: UUID
    session_id: UUID
    session_date: date
    marked_at: datetime
    distance_metres: float
    attendance_status: AttendanceStatus


class StudentAttendanceReport(BaseModel):
    student_id: UUID
    user_id: UUID
    full_name: str
    roll_number: str
    email: str
    batch_id: UUID
    batch_name: str
    is_active: bool
    date_from: date | None = None
    date_to: date | None = None
    total_sessions: int
    present_count: int
    on_time_count: int
    late_count: int
    absent_count: int
    attendance_percentage: float
    records: list[StudentAttendanceHistoryItem]


class BatchStudentSummaryItem(BaseModel):
    student_id: UUID
    full_name: str
    roll_number: str
    email: str
    is_active: bool
    present_count: int
    on_time_count: int
    late_count: int
    absent_count: int
    attendance_percentage: float


class BatchAttendanceReport(BaseModel):
    batch_id: UUID
    batch_name: str
    description: str | None = None
    is_active: bool
    date_from: date | None = None
    date_to: date | None = None
    total_sessions: int
    total_active_students: int
    total_possible_marks: int
    present_count: int
    on_time_count: int
    late_count: int
    absent_count: int
    attendance_percentage: float
    students: list[BatchStudentSummaryItem]
