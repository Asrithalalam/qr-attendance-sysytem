import json
import os
import sys
import unittest
from datetime import date, datetime, time, timezone
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

# Ensure backend/ is importable when running unittest from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Safe test-only defaults (never overwrite real environment variables)
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://test:test@localhost:5432/test_db",
)
os.environ.setdefault(
    "JWT_SECRET_KEY",
    "test-only-secret-key-for-unit-tests-0123456789abcdef",
)

from fastapi import Depends, FastAPI, HTTPException

from app.core import config, database
from app.core.dependencies import (
    get_current_user,
    get_db,
    require_admin,
    require_student,
)
from app.main import app as main_app
from app.services.batch_service import (
    AmbiguousBatchError,
    BatchInactiveError,
    BatchNotFoundError,
    resolve_batch_by_number,
)
from app.utils.attendance_time import calculate_attendance_status, get_local_date
from app.utils.security import create_access_token, hash_password


async def asgi_request(
    app: FastAPI,
    method: str,
    path: str,
    json_body: dict | None = None,
    headers: dict[str, str] | None = None,
    query_params: dict[str, str] | None = None,
) -> tuple[int, dict | list | str]:
    """Minimal stdlib ASGI caller so tests run without httpx/pytest."""
    body_bytes = b""
    req_headers: list[tuple[bytes, bytes]] = []
    if json_body is not None:
        body_bytes = json.dumps(json_body).encode("utf-8")
        req_headers.append((b"content-type", b"application/json"))
    if headers:
        for k, v in headers.items():
            req_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    req_headers.append((b"content-length", str(len(body_bytes)).encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": urlencode(query_params or {}).encode("ascii"),
        "headers": req_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    sent = False
    status_code = 0
    resp_body = bytearray()

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body_bytes, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        elif message["type"] == "http.response.body":
            resp_body.extend(message.get("body", b""))

    await app(scope, receive, send)

    raw_text = resp_body.decode("utf-8")
    try:
        return status_code, json.loads(raw_text)
    except json.JSONDecodeError:
        return status_code, raw_text


class FakeTransaction:
    def __init__(self, conn: "FakeConnection"):
        self.conn = conn

    async def __aenter__(self):
        self.conn.tx_entered += 1
        self._users_snapshot = dict(self.conn.users)
        self._students_snapshot = dict(self.conn.students)
        self._students_by_roll_snapshot = dict(self.conn.students_by_roll)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.conn.tx_rolled_back += 1
            self.conn.users = self._users_snapshot
            self.conn.students = self._students_snapshot
            self.conn.students_by_roll = self._students_by_roll_snapshot
        else:
            self.conn.tx_committed += 1
        return False


class FakeConnection:
    """In-memory asyncpg-compatible fake verifying SQL behavior & transactions."""

    def __init__(self, batches: list[dict] | None = None):
        self.batches: list[dict] = batches or []
        self.users: dict[str, dict] = {}
        self.students: dict[str, dict] = {}
        self.students_by_roll: dict[str, dict] = {}
        self.tx_entered = 0
        self.tx_committed = 0
        self.tx_rolled_back = 0

    def transaction(self):
        return FakeTransaction(self)

    def seed_user(self, email: str, password: str, role: str = "STUDENT", is_active: bool = True):
        uid = uuid4()
        row = {
            "id": uid,
            "email": email.strip().lower(),
            "password_hash": hash_password(password),
            "role": role,
            "is_active": is_active,
        }
        self.users[row["email"]] = row
        return row

    async def fetch(self, query: str, *args):
        if "FROM batches" in query and "WHERE is_active = TRUE" in query:
            active = [b for b in self.batches if b["is_active"]]
            return sorted(active, key=lambda b: b["batch_name"])

        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            matches = [
                b for b in self.batches if b["batch_name"].strip().lower() == needle.lower()
            ]
            matches.sort(key=lambda b: (b["batch_name"].strip() == needle), reverse=True)
            return matches[:2]

        raise NotImplementedError(f"Unexpected fetch query: {query}")

    async def fetchrow(self, query: str, *args):
        if "INSERT INTO users" in query:
            email, password_hash = args
            if email in self.users:
                return None
            row = {
                "id": uuid4(),
                "email": email,
                "password_hash": password_hash,
                "role": "STUDENT",
                "is_active": True,
            }
            self.users[email] = row
            return row

        if "INSERT INTO students" in query:
            user_id, batch_id, roll_number, full_name, phone = args
            if roll_number in self.students_by_roll:
                return None
            row = {
                "id": uuid4(),
                "user_id": user_id,
                "batch_id": batch_id,
                "roll_number": roll_number,
                "full_name": full_name,
                "phone": phone,
            }
            self.students[str(row["id"])] = row
            self.students_by_roll[roll_number] = row
            return row

        if "FROM users" in query and "WHERE email = $1" in query:
            return self.users.get(args[0])

        if "FROM users" in query and "WHERE id = $1" in query:
            target_id = str(args[0])
            for user in self.users.values():
                if str(user["id"]) == target_id:
                    return user
            return None

        raise NotImplementedError(f"Unexpected fetchrow query: {query}")


def make_batch(name: str, is_active: bool = True, description: str | None = None) -> dict:
    return {
        "id": uuid4(),
        "batch_name": name,
        "description": description,
        "is_active": is_active,
        "created_at": datetime.now(timezone.utc),
    }


class TestConfigConstants(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(config.DEFAULT_TIMEZONE, "Asia/Kolkata")
        self.assertEqual(config.LATE_GRACE_MINUTES, 30)
        self.assertEqual(config.QR_TOKEN_EXPIRE_SECONDS, 30)
        self.assertEqual(config.JWT_ALGORITHM, "HS256")
        self.assertEqual(config.ACCESS_TOKEN_EXPIRE_MINUTES, 30)


class TestAttendanceTiming(unittest.TestCase):
    def setUp(self):
        self.ist = ZoneInfo("Asia/Kolkata")
        self.opening = time(9, 0)

    def test_on_time_window_inclusive(self):
        cases = [
            datetime(2026, 12, 27, 8, 45, 0, tzinfo=self.ist),
            datetime(2026, 12, 27, 9, 0, 0, tzinfo=self.ist),
            datetime(2026, 12, 27, 9, 15, 30, tzinfo=self.ist),
            datetime(2026, 12, 27, 9, 30, 0, tzinfo=self.ist),
            datetime(2026, 12, 27, 9, 30, 59, 999999, tzinfo=self.ist),
        ]
        for ts in cases:
            with self.subTest(ts=ts.isoformat()):
                self.assertEqual(calculate_attendance_status(ts, self.opening), "ON_TIME")

    def test_late_from_931_onwards(self):
        cases = [
            datetime(2026, 12, 27, 9, 31, 0, tzinfo=self.ist),
            datetime(2026, 12, 27, 9, 31, 1, tzinfo=self.ist),
            datetime(2026, 12, 27, 10, 0, 0, tzinfo=self.ist),
            datetime(2026, 12, 27, 17, 0, 0, tzinfo=self.ist),
        ]
        for ts in cases:
            with self.subTest(ts=ts.isoformat()):
                self.assertEqual(calculate_attendance_status(ts, self.opening), "LATE")

    def test_utc_converted_to_asia_kolkata(self):
        # IST is UTC+05:30 -> 03:30 UTC == 09:00 IST, 04:00:59 UTC == 09:30:59 IST, 04:01 UTC == 09:31 IST
        self.assertEqual(
            calculate_attendance_status(
                datetime(2026, 12, 27, 3, 30, 0, tzinfo=timezone.utc),
                self.opening,
            ),
            "ON_TIME",
        )
        self.assertEqual(
            calculate_attendance_status(
                datetime(2026, 12, 27, 4, 0, 59, tzinfo=timezone.utc),
                self.opening,
            ),
            "ON_TIME",
        )
        self.assertEqual(
            calculate_attendance_status(
                datetime(2026, 12, 27, 4, 1, 0, tzinfo=timezone.utc),
                self.opening,
            ),
            "LATE",
        )

    def test_local_date_rollover_in_ist(self):
        # 19:00 UTC on Dec 27 == 00:30 IST on Dec 28
        utc_dt = datetime(2026, 12, 27, 19, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(get_local_date(utc_dt), date(2026, 12, 28))

    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            calculate_attendance_status(datetime(2026, 12, 27, 9, 0, 0), self.opening)
        with self.assertRaises(ValueError):
            get_local_date(datetime(2026, 12, 27, 9, 0, 0))


class TestBatchResolution(unittest.IsolatedAsyncioTestCase):
    async def test_exact_and_case_insensitive_matching(self):
        b1 = make_batch("Batch-1")
        b2 = make_batch("batch-1")
        conn = FakeConnection(batches=[b2, b1])

        resolved = await resolve_batch_by_number(conn, "  Batch-1  ")
        self.assertEqual(resolved["id"], b1["id"])

        with self.assertRaises(AmbiguousBatchError):
            await resolve_batch_by_number(conn, "BATCH-1")

    async def test_missing_and_inactive_batches(self):
        inactive = make_batch("Batch-2", is_active=False)
        conn = FakeConnection(batches=[inactive])

        with self.assertRaises(BatchNotFoundError):
            await resolve_batch_by_number(conn, "Batch-99")

        with self.assertRaises(BatchInactiveError):
            await resolve_batch_by_number(conn, "batch-2")


class TestPhase1Endpoints(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.batch_active = make_batch("B1", is_active=True, description="Morning batch")
        self.batch_inactive = make_batch("B2", is_active=False, description="Archived")
        self.fake_db = FakeConnection(batches=[self.batch_active, self.batch_inactive])

        async def override_get_db():
            yield self.fake_db

        main_app.dependency_overrides[get_db] = override_get_db

    def tearDown(self):
        main_app.dependency_overrides.clear()

    async def test_get_active_batches_public_and_read_only(self):
        status_code, data = await asgi_request(main_app, "GET", "/api/batches")
        self.assertEqual(status_code, 200)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["batch_name"], "B1")
        self.assertEqual(data[0]["id"], str(self.batch_active["id"]))

        # POST /api/batches is now ADMIN-only, so unauthenticated requests get 401
        post_status, _ = await asgi_request(main_app, "POST", "/api/batches", json_body={})
        self.assertEqual(post_status, 401)

    async def test_register_creates_user_and_student_atomically(self):
        status_code, data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "  Alice@Example.COM ",
                "password": "StrongPassword123",
                "full_name": "  Alice Kumar  ",
                "roll_number": "  CS-101  ",
                "phone": "  9876543210  ",
                "batch_number": "  b1  ",
                "role": "ADMIN",  # must be ignored
            },
        )
        self.assertEqual(status_code, 201, data)
        self.assertEqual(data["email"], "alice@example.com")
        self.assertEqual(data["role"], "STUDENT")
        self.assertEqual(data["full_name"], "Alice Kumar")
        self.assertEqual(data["roll_number"], "CS-101")
        self.assertEqual(data["phone"], "9876543210")
        self.assertEqual(data["batch_id"], str(self.batch_active["id"]))
        self.assertEqual(data["batch_name"], "B1")
        self.assertEqual(len(self.fake_db.users), 1)
        self.assertEqual(len(self.fake_db.students), 1)
        self.assertEqual(self.fake_db.tx_entered, 1)
        self.assertEqual(self.fake_db.tx_committed, 1)
        self.assertEqual(self.fake_db.tx_rolled_back, 0)

    async def test_register_blank_phone_becomes_none(self):
        status_code, data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "bob@example.com",
                "password": "StrongPassword123",
                "full_name": "Bob",
                "roll_number": "CS-102",
                "phone": "   ",
                "batch_number": "B1",
            },
        )
        self.assertEqual(status_code, 201, data)
        self.assertIsNone(data["phone"])

    async def test_register_whitespace_only_rejected_with_422(self):
        status_code, _ = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "charlie@example.com",
                "password": "StrongPassword123",
                "full_name": "   ",
                "roll_number": "CS-103",
                "batch_number": "B1",
            },
        )
        self.assertEqual(status_code, 422)

    async def test_register_invalid_and_inactive_batch(self):
        status_404, _ = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "no-batch@example.com",
                "password": "StrongPassword123",
                "full_name": "Test User",
                "roll_number": "CS-104",
                "batch_number": "DOES-NOT-EXIST",
            },
        )
        self.assertEqual(status_404, 404)
        self.assertEqual(len(self.fake_db.users), 0)
        self.assertEqual(len(self.fake_db.students), 0)

        status_400, _ = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "inactive-batch@example.com",
                "password": "StrongPassword123",
                "full_name": "Test User",
                "roll_number": "CS-105",
                "batch_number": "B2",
            },
        )
        self.assertEqual(status_400, 400)
        self.assertEqual(len(self.fake_db.users), 0)
        self.assertEqual(len(self.fake_db.students), 0)

    async def test_register_duplicate_email_returns_409(self):
        self.fake_db.seed_user("dup@example.com", "StrongPassword123")
        status_code, data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "DUP@example.com",
                "password": "StrongPassword123",
                "full_name": "Dup User",
                "roll_number": "CS-200",
                "batch_number": "B1",
            },
        )
        self.assertEqual(status_code, 409)
        self.assertEqual(data["detail"], "Email already registered")
        self.assertEqual(len(self.fake_db.students), 0)
        self.assertEqual(self.fake_db.tx_rolled_back, 1)

    async def test_register_duplicate_roll_number_returns_409_and_rolls_back_user(self):
        first_status, _ = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "first@example.com",
                "password": "StrongPassword123",
                "full_name": "First Student",
                "roll_number": "CS-300",
                "batch_number": "B1",
            },
        )
        self.assertEqual(first_status, 201)

        second_status, data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "second@example.com",
                "password": "StrongPassword123",
                "full_name": "Second Student",
                "roll_number": "CS-300",
                "batch_number": "B1",
            },
        )
        self.assertEqual(second_status, 409)
        self.assertEqual(data["detail"], "Roll number already registered")
        # Crucial check: users row for second@example.com MUST be rolled back!
        self.assertNotIn("second@example.com", self.fake_db.users)
        self.assertEqual(len(self.fake_db.users), 1)
        self.assertEqual(len(self.fake_db.students), 1)
        self.assertEqual(self.fake_db.tx_rolled_back, 1)

    async def test_login_and_me_still_work(self):
        self.fake_db.seed_user("admin@example.com", "AdminPass123", role="ADMIN")

        bad_status, _ = await asgi_request(
            main_app,
            "POST",
            "/api/auth/login",
            json_body={"email": "admin@example.com", "password": "wrong"},
        )
        self.assertEqual(bad_status, 401)

        login_status, login_data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/login",
            json_body={"email": "admin@example.com", "password": "AdminPass123"},
        )
        self.assertEqual(login_status, 200)
        self.assertEqual(login_data["token_type"], "bearer")
        token = login_data["access_token"]

        me_status, me_data = await asgi_request(
            main_app,
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(me_status, 200)
        self.assertEqual(me_data["email"], "admin@example.com")
        self.assertEqual(me_data["role"], "ADMIN")
        self.assertNotIn("password_hash", me_data)

    async def test_rbac_dependencies(self):
        admin = self.fake_db.seed_user("admin@example.com", "AdminPass123", role="ADMIN")
        student = self.fake_db.seed_user("student@example.com", "StudPass123", role="STUDENT")
        inactive = self.fake_db.seed_user(
            "inactive@example.com", "StudPass123", role="STUDENT", is_active=False
        )

        admin_token = create_access_token(str(admin["id"]), admin["role"])
        student_token = create_access_token(str(student["id"]), student["role"])
        inactive_token = create_access_token(str(inactive["id"]), inactive["role"])

        rbac_app = FastAPI()

        async def override_get_db():
            yield self.fake_db

        rbac_app.dependency_overrides[get_db] = override_get_db

        @rbac_app.get("/admin-only")
        async def admin_only(user: dict = Depends(require_admin)):
            return {"ok": True, "role": user["role"]}

        @rbac_app.get("/student-only")
        async def student_only(user: dict = Depends(require_student)):
            return {"ok": True, "role": user["role"]}

        @rbac_app.get("/any-user")
        async def any_user(user: dict = Depends(get_current_user)):
            return {"ok": True, "role": user["role"]}

        # Missing / invalid / inactive tokens -> 401
        self.assertEqual((await asgi_request(rbac_app, "GET", "/admin-only"))[0], 401)
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/admin-only", headers={"Authorization": "Bearer bad"}))[0],
            401,
        )
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/any-user", headers={"Authorization": f"Bearer {inactive_token}"}))[0],
            401,
        )

        # Correct role -> 200; wrong role -> 403
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/admin-only", headers={"Authorization": f"Bearer {admin_token}"}))[0],
            200,
        )
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/admin-only", headers={"Authorization": f"Bearer {student_token}"}))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/student-only", headers={"Authorization": f"Bearer {student_token}"}))[0],
            200,
        )
        self.assertEqual(
            (await asgi_request(rbac_app, "GET", "/student-only", headers={"Authorization": f"Bearer {admin_token}"}))[0],
            403,
        )

    async def test_get_db_raises_503_when_pool_uninitialized(self):
        original_pool = database.db_pool
        database.db_pool = None
        try:
            gen = get_db()
            with self.assertRaises(HTTPException) as ctx:
                await anext(gen)
            self.assertEqual(ctx.exception.status_code, 503)
        finally:
            database.db_pool = original_pool


if __name__ == "__main__":
    unittest.main()
