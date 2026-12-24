
import asyncio
import asyncpg
import os
from dotenv import load_dotenv
from urllib.parse import urlsplit, unquote

load_dotenv(override=True)

url = urlsplit(os.getenv("DATABASE_URL"))

async def main():
    try:
        conn = await asyncpg.connect(
            host=url.hostname,
            port=url.port,
            user=unquote(url.username),
            password=unquote(url.password),
            database=url.path.lstrip("/"),
            ssl="require",
            timeout=15,
            statement_cache_size=0
        )

        print("CONNECTION SUCCESSFUL!")
        print(await conn.fetchval("SELECT version()"))
        await conn.close()

    except Exception as e:
        print("CONNECTION FAILED!")
        print(type(e).__name__, repr(e))

asyncio.run(main())

