from datetime import time

from asyncpg import Connection


async def get_institution_settings(db: Connection) -> dict | None:
    query = """
        SELECT
            id,
            institution_name,
            latitude,
            longitude,
            geofence_radius,
            opening_time,
            timezone,
            updated_at
        FROM institution_settings
        WHERE singleton_key = TRUE
    """

    row = await db.fetchrow(query)
    return dict(row) if row is not None else None


async def upsert_institution_settings(
    db: Connection,
    institution_name: str,
    latitude: float,
    longitude: float,
    geofence_radius: int,
    opening_time: time,
    timezone: str,
) -> dict:
    query = """
        INSERT INTO institution_settings (
            singleton_key,
            institution_name,
            latitude,
            longitude,
            geofence_radius,
            opening_time,
            timezone,
            updated_at
        )
        VALUES (TRUE, $1, $2, $3, $4, $5, $6, NOW())
        ON CONFLICT (singleton_key) DO UPDATE SET
            institution_name = EXCLUDED.institution_name,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            geofence_radius = EXCLUDED.geofence_radius,
            opening_time = EXCLUDED.opening_time,
            timezone = EXCLUDED.timezone,
            updated_at = NOW()
        RETURNING
            id,
            institution_name,
            latitude,
            longitude,
            geofence_radius,
            opening_time,
            timezone,
            updated_at
    """

    row = await db.fetchrow(
        query,
        institution_name.strip(),
        latitude,
        longitude,
        geofence_radius,
        opening_time,
        timezone.strip(),
    )
    return dict(row)
