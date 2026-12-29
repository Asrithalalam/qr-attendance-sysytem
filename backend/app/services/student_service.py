from uuid import UUID

from asyncpg import Connection, UniqueViolationError

from app.services.batch_service import resolve_batch_by_number


class StudentNotFoundError(Exception):
    pass


class RollNumberAlreadyExistsError(Exception):
    pass


_STUDENT_SELECT = """
    SELECT
        s.id,
        s.user_id,
        u.email,
        u.role,
        s.full_name,
        s.roll_number,
        s.phone,
        s.batch_id,
        b.batch_name,
        b.description AS batch_description,
        s.is_active,
        u.is_active AS user_is_active,
        s.created_at
    FROM students s
    JOIN users u ON u.id = s.user_id
    JOIN batches b ON b.id = s.batch_id
"""


async def get_student_by_user_id(db: Connection, user_id: UUID | str) -> dict:
    uid = UUID(str(user_id))
    query = f"""
        {_STUDENT_SELECT}
        WHERE s.user_id = $1
    """
    row = await db.fetchrow(query, uid)
    if row is None:
        raise StudentNotFoundError("Student profile not found for this user")
    return dict(row)


async def get_student_by_id(db: Connection, student_id: UUID) -> dict:
    query = f"""
        {_STUDENT_SELECT}
        WHERE s.id = $1
    """
    row = await db.fetchrow(query, student_id)
    if row is None:
        raise StudentNotFoundError("Student not found")
    return dict(row)


async def list_students(
    db: Connection,
    batch_number: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    conditions: list[str] = []
    params: list = []

    if batch_number is not None:
        cleaned_batch = batch_number.strip()
        if cleaned_batch:
            params.append(cleaned_batch)
            conditions.append(f"LOWER(TRIM(b.batch_name)) = LOWER(${len(params)})")

    if is_active is not None:
        params.append(is_active)
        conditions.append(f"s.is_active = ${len(params)}")

    if search is not None:
        cleaned_search = search.strip()
        if cleaned_search:
            params.append(f"%{cleaned_search}%")
            idx = len(params)
            conditions.append(
                f"(s.full_name ILIKE ${idx} OR s.roll_number ILIKE ${idx} OR u.email ILIKE ${idx})"
            )

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    params.append(limit)
    limit_idx = len(params)
    params.append(offset)
    offset_idx = len(params)

    query = f"""
        {_STUDENT_SELECT}
        {where_clause}
        ORDER BY
            CASE WHEN TRIM(b.batch_name) ~ '^[0-9]{{1,18}}$' THEN 0 ELSE 1 END,
            CASE WHEN TRIM(b.batch_name) ~ '^[0-9]{{1,18}}$' THEN TRIM(b.batch_name)::BIGINT ELSE NULL END,
            b.batch_name ASC,
            s.roll_number ASC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
    """

    rows = await db.fetch(query, *params)
    return [dict(row) for row in rows]


async def update_student(
    db: Connection,
    student_id: UUID,
    updates: dict,
) -> dict:
    select_query = """
        SELECT id, user_id, batch_id, roll_number, full_name, phone, is_active
        FROM students
        WHERE id = $1
        FOR UPDATE
    """

    duplicate_roll_query = """
        SELECT id
        FROM students
        WHERE roll_number = $1
          AND id <> $2
        LIMIT 1
    """

    update_student_query = """
        UPDATE students
        SET batch_id = $2,
            roll_number = $3,
            full_name = $4,
            phone = $5,
            is_active = $6
        WHERE id = $1
    """

    update_user_active_query = """
        UPDATE users
        SET is_active = $2
        WHERE id = $1
    """

    try:
        async with db.transaction():
            current = await db.fetchrow(select_query, student_id)
            if current is None:
                raise StudentNotFoundError("Student not found")

            new_batch_id = current["batch_id"]
            if "batch_number" in updates:
                batch = await resolve_batch_by_number(db, updates["batch_number"])
                new_batch_id = batch["id"]

            new_roll = (
                updates["roll_number"].strip()
                if "roll_number" in updates
                else current["roll_number"]
            )
            if "roll_number" in updates:
                dup = await db.fetchrow(duplicate_roll_query, new_roll, student_id)
                if dup is not None:
                    raise RollNumberAlreadyExistsError("Roll number already registered")

            new_full_name = (
                updates["full_name"].strip()
                if "full_name" in updates
                else current["full_name"]
            )

            if "phone" in updates:
                phone = updates["phone"]
                new_phone = phone.strip() if phone else None
                if new_phone == "":
                    new_phone = None
            else:
                new_phone = current["phone"]

            new_is_active = (
                updates["is_active"]
                if "is_active" in updates
                else current["is_active"]
            )

            await db.execute(
                update_student_query,
                student_id,
                new_batch_id,
                new_roll,
                new_full_name,
                new_phone,
                new_is_active,
            )

            # Keep users.is_active synced so deactivated students lose JWT access immediately
            if "is_active" in updates:
                await db.execute(
                    update_user_active_query,
                    current["user_id"],
                    new_is_active,
                )

            refreshed = await get_student_by_id(db, student_id)
    except UniqueViolationError as exc:
        raise RollNumberAlreadyExistsError("Roll number already registered") from exc

    return refreshed
