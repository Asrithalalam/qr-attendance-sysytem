import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from project root .env
ROOT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(dotenv_path=ROOT_ENV_PATH)

# Database configuration
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise ValueError("DATABASE_URL is not configured")

# JWT configuration
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

if not JWT_SECRET_KEY:
    raise ValueError("JWT_SECRET_KEY is not configured")

JWT_ALGORITHM = "HS256"

# Token expiration time (minutes)
ACCESS_TOKEN_EXPIRE_MINUTES = 30

# Attendance & QR configuration
DEFAULT_TIMEZONE = "Asia/Kolkata"
LATE_GRACE_MINUTES = 30
QR_TOKEN_EXPIRE_SECONDS = 30
