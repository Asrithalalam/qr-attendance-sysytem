from uuid import UUID

from asyncpg import Connection, UniqueViolationError


class BatchNotFoundError(Exception):
    pass


class BatchInactiveError(Exception):
    pass


class AmbiguousBatchError(Exception):
    pass


class BatchAlreadyExistsError(Exception):
    pass


_BATCH_ORDER_BY = """
    ORDER BY
        CASE WHEN TRIM(batch_name) ~ '^[0-9]{1,18}$' THEN 0 ELSE 1 END,
        CASE WHEN TRIM(batch_name) ~ '^[0-9]{1,18}$' THEN TRIM(batch_name)::BIGINT ELSE NULL END,
        batch_name ASC
"""


async def list_active_batches(db: Connection) -> list[dict]:
    query = f"""
        SELECT id, batch_name, description, is_active, created_at
        FROM batches
        WHERE is_active = TRUE
        {_BATCH_ORDER_BY}
    """

    rows = await db.fetch(query)
    return [dict(row) for row in rows]


async def list_all_batches(db: Connection) -> list[dict]:
    query = f"""
        SELECT id, batch_name, description, is_active, created_at
        FROM batches
        {_BATCH_ORDER_BY}
    """

    rows = await db.fetch(query)
    return [dict(row) for row in rows]


async def get_batch_by_id(db: Connection, batch_id: UUID) -> dict:
    query = """
        SELECT id, batch_name, description, is_active, created_at
        FROM batches
        WHERE id = $1
    """

    row = await db.fetchrow(query, batch_id)
    if row is None:
        raise BatchNotFoundError("Batch not found")
    return dict(row)


async def create_batch(
    db: Connection,
    batch_name: str,
    description: str | None = None,
    is_active: bool = True,
) -> dict:
    normalized = batch_name.strip()
    cleaned_description = description.strip() if description else None
    if cleaned_description == "":
        cleaned_description = None

    duplicate_query = """
        SELECT id
        FROM batches
        WHERE LOWER(TRIM(batch_name)) = LOWER($1)
        LIMIT 1
    """

    insert_query = """
        INSERT INTO batches (batch_name, description, is_active)
        VALUES ($1, $2, $3)
        ON CONFLICT (batch_name) DO NOTHING
        RETURNING id, batch_name, description, is_active, created_at
    """

    async with db.transaction():
        existing = await db.fetchrow(duplicate_query, normalized)
        if existing is not None:
            raise BatchAlreadyExistsError(f"Batch '{normalized}' already exists")

        row = await db.fetchrow(
            insert_query,
            normalized,
            cleaned_description,
            is_active,
        )
        if row is None:
            raise BatchAlreadyExistsError(f"Batch '{normalized}' already exists")

    return dict(row)


async def update_batch(
    db: Connection,
    batch_id: UUID,
    updates: dict,
) -> dict:
    select_query = """
        SELECT id, batch_name, description, is_active, created_at
        FROM batches
        WHERE id = $1
        FOR UPDATE
    """

    duplicate_query = """
        SELECT id
        FROM batches
        WHERE LOWER(TRIM(batch_name)) = LOWER($1)
          AND id <> $2
        LIMIT 1
    """

    update_query = """
        UPDATE batches
        SET batch_name = $2,
            description = $3,
            is_active = $4
        WHERE id = $1
        RETURNING id, batch_name, description, is_active, created_at
    """

    try:
        async with db.transaction():
            current = await db.fetchrow(select_query, batch_id)
            if current is None:
                raise BatchNotFoundError("Batch not found")

            new_name = (
                updates["batch_name"].strip()
                if "batch_name" in updates
                else current["batch_name"]
            )

            if "batch_name" in updates:
                duplicate = await db.fetchrow(duplicate_query, new_name, batch_id)
                if duplicate is not None:
                    raise BatchAlreadyExistsError(f"Batch '{new_name}' already exists")

            if "description" in updates:
                desc = updates["description"]
                new_description = desc.strip() if desc else None
                if new_description == "":
                    new_description = None
            else:
                new_description = current["description"]

            new_is_active = (
                updates["is_active"]
                if "is_active" in updates
                else current["is_active"]
            )

            row = await db.fetchrow(
                update_query,
                batch_id,
                new_name,
                new_description,
                new_is_active,
            )
    except UniqueViolationError as exc:
        raise BatchAlreadyExistsError("Batch name already exists") from exc

    return dict(row)


async def resolve_batch_by_number(db: Connection, batch_number: str) -> dict:
    """Resolve a student-entered batch number against batches.batch_name.

    Matches trimmed and case-insensitive values while preferring an exact
    trimmed match. Does not require modifying the existing batches schema.
    """
    normalized = batch_number.strip()

    query = """
        SELECT id, batch_name, is_active
        FROM batches
        WHERE LOWER(TRIM(batch_name)) = LOWER($1)
        ORDER BY (TRIM(batch_name) = $1) DESC
        LIMIT 2
    """

    rows = await db.fetch(query, normalized)

    if not rows:
        raise BatchNotFoundError(f"Batch '{normalized}' not found")

    if len(rows) > 1 and rows[0]["batch_name"].strip() != normalized:
        raise AmbiguousBatchError(
            f"Multiple batches match '{normalized}'; please enter the exact batch name"
        )

    batch = dict(rows[0])

    if not batch["is_active"]:
        raise BatchInactiveError(f"Batch '{batch['batch_name']}' is inactive")

    return batch
