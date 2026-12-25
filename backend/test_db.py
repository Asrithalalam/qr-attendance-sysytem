import asyncio
import asyncpg
from urllib.parse import urlparse
from app.core.config import DATABASE_URL


async def test_connection():

    parsed = urlparse(DATABASE_URL)

    print("\n--- CONNECTION DIAGNOSTICS ---")
    print("Scheme:", parsed.scheme)
    print("Hostname:", repr(parsed.hostname))
    print("Port:", repr(parsed.port))
    print("Database:", repr(parsed.path))
    print("Username present:", bool(parsed.username))
    print("Password present:", bool(parsed.password))

    try:
        print("\nTesting asyncpg connection...")

        conn = await asyncpg.connect(
            host=parsed.hostname,
            port=parsed.port,
            user=parsed.username,
            password=parsed.password,
            database=parsed.path.lstrip("/"),
            ssl="require",
            statement_cache_size=0
        )

        print("Database connected successfully!")

        result = await conn.fetchval("SELECT version()")
        print(result)

        await conn.close()

    except Exception as e:
        print("Connection failed!")
        print("Error type:", type(e).__name__)
        print("Error:", repr(e))


asyncio.run(test_connection())