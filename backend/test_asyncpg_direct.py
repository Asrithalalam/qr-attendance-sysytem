import asyncio
import os
import asyncpg
from dotenv import load_dotenv
from urllib.parse import urlparse

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

parsed = urlparse(DATABASE_URL)

print("Hostname:", repr(parsed.hostname))
print("Port:", parsed.port)
print("Username:", parsed.username)
print("Database:", parsed.path)

async def test_connection():
    try:
        conn = await asyncpg.connect(
            host=parsed.hostname,
            port=parsed.port,
            user=parsed.username,
            password=parsed.password,
            database=parsed.path.lstrip("/"),
            ssl="require",
            timeout=30,
            statement_cache_size=0
        )

        print("CONNECTION SUCCESSFUL!")

        print(await conn.fetchval("SELECT version()"))

        await conn.close()

    except Exception as e:
        print("CONNECTION FAILED!")
        print(repr(e))

asyncio.run(test_connection())