from contextlib import asynccontextmanager
from fastapi import FastAPI


from app.core.database import connect_db, close_db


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


@app.get("/")
async def root():
    return {
        "message": "Student Attendance Management System API is running"
    }




