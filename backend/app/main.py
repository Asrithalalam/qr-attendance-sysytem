from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends
from asyncpg import Connection

from app.core.database import connect_db, close_db
from app.core.dependencies import get_db
from app.api.auth import router as auth_router
from app.api.batches import router as batches_router
from app.api.settings import router as settings_router
from app.api.students import router as students_router
from app.api.sessions import router as sessions_router
from app.api.attendance import router as attendance_router
from app.api.reports import router as reports_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Connect to PostgreSQL when the application starts
    await connect_db()
    print("Application startup successful!")

    yield

    # Close the database pool when the application shuts down
    await close_db()
    print("Application shutdown successful!")


app = FastAPI(
    title="QR Attendance Management System",
    lifespan=lifespan
)

# Register routes
app.include_router(auth_router)
app.include_router(batches_router)
app.include_router(settings_router)
app.include_router(students_router)
app.include_router(sessions_router)
app.include_router(attendance_router)
app.include_router(reports_router)


@app.get("/")
async def root():
    return {
        "message": "Student Attendance Management System API is running"
    }


@app.get("/test-db")
async def test_db(db: Connection = Depends(get_db)):
    result = await db.fetchval("SELECT 1")

    return {
        "message": "Database dependency working!",
        "result": result
    }
