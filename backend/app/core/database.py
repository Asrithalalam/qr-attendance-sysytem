
import asyncpg
import os
from dotenv import load_dotenv
from urllib.parse import urlparse

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

pool = None


async def connect_db():
    global pool

    if not DATABASE_URL:
        raise ValueError("DATABASE_URL is missing in .env")

    parsed = urlparse(DATABASE_URL)

    if not parsed.hostname or not parsed.username:
        raise ValueError("Invalid DATABASE_URL configuration")

    pool = await asyncpg.create_pool(
        host=parsed.hostname,
        port=parsed.port or 5432,
        user=parsed.username,
        password=parsed.password,
        database=parsed.path.lstrip("/"),
        min_size=1,
        max_size=5,
        command_timeout=30,
        ssl="require",
        statement_cache_size=0
    )

    print("Database connection pool created successfully!")


async def close_db():
    global pool

    if pool:
        await pool.close()
        pool = None
        print("Database connection pool closed!")


async def get_db_connection():
    if pool is None:
        raise RuntimeError("Database pool is not initialized")

    async with pool.acquire() as connection:
        yield connection
