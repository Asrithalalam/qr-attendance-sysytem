from pydantic import BaseModel, EmailStr, Field, field_validator


def _strip_required_text(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be empty or whitespace only")
    return cleaned


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=150)
    roll_number: str = Field(min_length=1, max_length=50)
    phone: str | None = Field(default=None, max_length=20)
    batch_number: str = Field(min_length=1, max_length=100)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("batch_number", mode="before")
    @classmethod
    def normalize_batch_number(cls, value):
        if isinstance(value, bool):
            raise ValueError("Batch number must be a string or positive integer")
        if isinstance(value, int):
            if value <= 0:
                raise ValueError("Batch number must be a positive integer")
            return str(value)
        if isinstance(value, str):
            return _strip_required_text(value)
        return value

    @field_validator("full_name", "roll_number")
    @classmethod
    def trim_required_fields(cls, value: str) -> str:
        return _strip_required_text(value)

    @field_validator("phone")
    @classmethod
    def trim_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


# Data received during login
class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# User information returned by backend
class UserResponse(BaseModel):
    id: str
    email: EmailStr
    role: str
    is_active: bool


# Registration response including created student profile
class StudentRegisterResponse(UserResponse):
    student_id: str
    full_name: str
    roll_number: str
    phone: str | None = None
    batch_id: str
    batch_name: str


# Response returned after successful login
class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
