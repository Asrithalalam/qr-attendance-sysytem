from app.core import database


async def get_db():
    async with database.db_pool.acquire() as connection:
        yield connection