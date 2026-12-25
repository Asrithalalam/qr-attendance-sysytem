
import asyncpg
from urllib.parse import urlparse, unquote

from app.core.config import DATABASE_URL

db_pool = None


async def connect_db():
    global db_pool

    parsed = urlparse(DATABASE_URL)

    db_pool = await asyncpg.create_pool(
        host=parsed.hostname,
        port=parsed.port,
        user=unquote(parsed.username),
        password=unquote(parsed.password),
        database=parsed.path.lstrip("/"),
        min_size=1,
        max_size=5,
        ssl="require",
        statement_cache_size=0
    )

    print("Database connected successfully!")


async def close_db():
    global db_pool

    if db_pool:
        await db_pool.close()
        db_pool = None
        print("Database connection closed!")
