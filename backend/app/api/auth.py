from fastapi import APIRouter, Depends, HTTPException, status
from asyncpg import Connection

from app.core.dependencies import get_db, get_current_user
from app.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    UserResponse,
    StudentRegisterResponse,
    TokenResponse,
)
from app.services.auth_service import (
    register_user,
    authenticate_user,
    EmailAlreadyExistsError,
    RollNumberAlreadyExistsError,
)
from app.services.batch_service import (
    BatchNotFoundError,
    BatchInactiveError,
    AmbiguousBatchError,
)
from app.utils.security import create_access_token


router = APIRouter(prefix="/api/auth", tags=["Authentication"])


# Student registration
@router.post(
    "/register",
    response_model=StudentRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    request: RegisterRequest,
    db: Connection = Depends(get_db),
):
    try:
        user = await register_user(
            db,
            email=request.email,
            password=request.password,
            full_name=request.full_name,
            roll_number=request.roll_number,
            batch_number=request.batch_number,
            phone=request.phone,
        )
    except BatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except BatchInactiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except AmbiguousBatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    except EmailAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )
    except RollNumberAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Roll number already registered",
        )

    return user


# Student login
@router.post("/login", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    db: Connection = Depends(get_db),
):
    user = await authenticate_user(
        db,
        request.email,
        request.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    access_token = create_access_token(
        user_id=user["id"],
        role=user["role"],
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user,
    }


# Get currently logged-in user
@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: dict = Depends(get_current_user),
):
    return current_user
