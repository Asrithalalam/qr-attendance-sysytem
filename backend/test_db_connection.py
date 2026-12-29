
import asyncio
import traceback
from app.core.database import connect_db, close_db


async def test_connection():
    try:
        await connect_db()

        from app.core import database

        async with database.db_pool.acquire() as connection:
            result = await connection.fetchval("SELECT version()")

            print("\nDATABASE CONNECTION SUCCESSFUL!")
            print(result)

    except Exception:
        print("\nDATABASE CONNECTION FAILED!")
        traceback.print_exc()

    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(test_connection())
