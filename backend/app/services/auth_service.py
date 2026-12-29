from asyncpg import Connection

from app.services.batch_service import resolve_batch_by_number
from app.utils.security import hash_password, verify_password


class EmailAlreadyExistsError(Exception):
    pass


class RollNumberAlreadyExistsError(Exception):
    pass


# Register a new student (creates users + students atomically)
async def register_user(
    db: Connection,
    email: str,
    password: str,
    full_name: str,
    roll_number: str,
    batch_number: str,
    phone: str | None = None,
):
    email = email.strip().lower()
    full_name = full_name.strip()
    roll_number = roll_number.strip()
    batch_number = batch_number.strip()
    phone = phone.strip() if phone else None
    if phone == "":
        phone = None

    # Hash before opening the DB transaction so Argon2 work doesn't hold a DB lock
    hashed_password = hash_password(password)

    user_query = """
        INSERT INTO users (email, password_hash, role)
        VALUES ($1, $2, 'STUDENT')
        ON CONFLICT (email) DO NOTHING
        RETURNING id, email, role, is_active
    """

    student_query = """
        INSERT INTO students (user_id, batch_id, roll_number, full_name, phone)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (roll_number) DO NOTHING
        RETURNING id, user_id, batch_id, roll_number, full_name, phone
    """

    async with db.transaction():
        batch = await resolve_batch_by_number(db, batch_number)

        user = await db.fetchrow(user_query, email, hashed_password)
        if user is None:
            raise EmailAlreadyExistsError("Email already registered")

        student = await db.fetchrow(
            student_query,
            user["id"],
            batch["id"],
            roll_number,
            full_name,
            phone,
        )
        if student is None:
            # Raising inside db.transaction() rolls back the users INSERT above
            raise RollNumberAlreadyExistsError("Roll number already registered")

    return {
        "id": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "is_active": user["is_active"],
        "student_id": str(student["id"]),
        "full_name": student["full_name"],
        "roll_number": student["roll_number"],
        "phone": student["phone"],
        "batch_id": str(student["batch_id"]),
        "batch_name": batch["batch_name"],
    }


# Authenticate an existing user
async def authenticate_user(
    db: Connection,
    email: str,
    password: str
):
    email = email.strip().lower()

    query = """
        SELECT id, email, password_hash, role, is_active
        FROM users
        WHERE email = $1
    """

    user = await db.fetchrow(query, email)

    if user is None:
        return None

    if not user["is_active"]:
        return None

    if not verify_password(password, user["password_hash"]):
        return None

    return {
        "id": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "is_active": user["is_active"],
    }


# Get user using their ID
async def get_user_by_id(
    db: Connection,
    user_id: str
):
    query = """
        SELECT id, email, role, is_active
        FROM users
        WHERE id = $1
    """

    user = await db.fetchrow(query, user_id)

    if user is None:
        return None

    return {
        "id": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "is_active": user["is_active"],
    }
