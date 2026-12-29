import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://test:test@localhost:5432/test_db",
)
os.environ.setdefault(
    "JWT_SECRET_KEY",
    "test-only-secret-key-for-unit-tests-0123456789abcdef",
)

from app.core.dependencies import get_db
from app.main import app as main_app
from app.utils.attendance_time import get_local_date
from app.utils.security import create_access_token, hash_password
from tests.test_phase1 import asgi_request


def batch_sort_key(name: str):
    cleaned = name.strip()
    if cleaned.isdigit() and len(cleaned) <= 18:
        return (0, int(cleaned), name)
    return (1, 0, name)


class _Tx:
    def __init__(self, conn: "Phase3FakeConnection"):
        self.conn = conn

    async def __aenter__(self):
        self._users = {k: dict(v) for k, v in self.conn.users.items()}
        self._batches = {k: dict(v) for k, v in self.conn.batches.items()}
        self._students = {k: dict(v) for k, v in self.conn.students.items()}
        self._sessions = {k: dict(v) for k, v in self.conn.sessions.items()}
        self._qr_tokens = [dict(t) for t in self.conn.qr_tokens]
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.conn.users = self._users
            self.conn.batches = self._batches
            self.conn.students = self._students
            self.conn.sessions = self._sessions
            self.conn.qr_tokens = self._qr_tokens
        return False


class Phase3FakeConnection:
    def __init__(self):
        self.users: dict[UUID, dict] = {}
        self.batches: dict[UUID, dict] = {}
        self.students: dict[UUID, dict] = {}
        self.sessions: dict[UUID, dict] = {}
        self.qr_tokens: list[dict] = []
        self.settings: dict | None = None

    def transaction(self):
        return _Tx(self)

    def seed_user(self, email: str, password: str, role: str, is_active: bool = True) -> dict:
        uid = uuid4()
        row = {
            "id": uid,
            "email": email.lower(),
            "password_hash": hash_password(password),
            "role": role,
            "is_active": is_active,
        }
        self.users[uid] = row
        return row

    def seed_batch(self, batch_name: str, description: str | None = None, is_active: bool = True) -> dict:
        bid = uuid4()
        row = {
            "id": bid,
            "batch_name": batch_name,
            "description": description,
            "is_active": is_active,
            "created_at": datetime.now(timezone.utc),
        }
        self.batches[bid] = row
        return row

    def seed_student(
        self,
        user: dict,
        batch: dict,
        roll_number: str,
        full_name: str,
        phone: str | None = None,
        is_active: bool = True,
    ) -> dict:
        sid = uuid4()
        row = {
            "id": sid,
            "user_id": user["id"],
            "batch_id": batch["id"],
            "roll_number": roll_number,
            "full_name": full_name,
            "phone": phone,
            "is_active": is_active,
            "created_at": datetime.now(timezone.utc),
        }
        self.students[sid] = row
        return row

    def _joined_student(self, s: dict) -> dict:
        u = self.users[s["user_id"]]
        b = self.batches[s["batch_id"]]
        return {
            "id": s["id"],
            "user_id": s["user_id"],
            "email": u["email"],
            "role": u["role"],
            "full_name": s["full_name"],
            "roll_number": s["roll_number"],
            "phone": s["phone"],
            "batch_id": s["batch_id"],
            "batch_name": b["batch_name"],
            "batch_description": b["description"],
            "is_active": s["is_active"],
            "user_is_active": u["is_active"],
            "created_at": s["created_at"],
        }

    async def execute(self, query: str, *args):
        if "UPDATE students" in query:
            student_id, batch_id, roll_number, full_name, phone, is_active = args
            s = self.students[student_id]
            s.update(
                {
                    "batch_id": batch_id,
                    "roll_number": roll_number,
                    "full_name": full_name,
                    "phone": phone,
                    "is_active": is_active,
                }
            )
            return "UPDATE 1"

        if "UPDATE users" in query and "SET is_active" in query:
            user_id, is_active = args
            self.users[user_id]["is_active"] = is_active
            return "UPDATE 1"

        if "UPDATE qr_tokens" in query and "revoked_at" in query:
            session_id = args[0]
            now = datetime.now(timezone.utc)
            count = 0
            for tok in self.qr_tokens:
                if tok["session_id"] == session_id and tok["revoked_at"] is None:
                    tok["revoked_at"] = max(now, tok["created_at"])
                    count += 1
            return f"UPDATE {count}"

        raise NotImplementedError(f"Unexpected execute query: {query}")

    async def fetch(self, query: str, *args):
        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            matches = [
                b for b in self.batches.values() if b["batch_name"].strip().lower() == needle.lower()
            ]
            matches.sort(key=lambda b: (b["batch_name"].strip() == needle), reverse=True)
            return matches[:2]

        if "FROM students s" in query:
            rows = [self._joined_student(s) for s in self.students.values()]
            limit, offset = args[-2], args[-1]
            # Parse positional filter args matching query order
            idx = 0
            if "LOWER(TRIM(b.batch_name)) = LOWER(" in query:
                bn = args[idx].lower()
                rows = [r for r in rows if r["batch_name"].strip().lower() == bn]
                idx += 1
            if "s.is_active =" in query:
                act = args[idx]
                rows = [r for r in rows if r["is_active"] == act]
                idx += 1
            if "ILIKE" in query:
                term = args[idx].strip("%").lower()
                rows = [
                    r
                    for r in rows
                    if term in r["full_name"].lower()
                    or term in r["roll_number"].lower()
                    or term in r["email"].lower()
                ]
            rows.sort(key=lambda r: (batch_sort_key(r["batch_name"]), r["roll_number"]))
            return rows[offset : offset + limit]

        if "FROM attendance_sessions" in query:
            rows = list(self.sessions.values())
            limit, offset = args[-2], args[-1]
            idx = 0
            if "status =" in query:
                st = args[idx]
                rows = [r for r in rows if r["status"] == st]
                idx += 1
            if "session_date >=" in query:
                d_from = args[idx]
                rows = [r for r in rows if r["session_date"] >= d_from]
                idx += 1
            if "session_date <=" in query:
                d_to = args[idx]
                rows = [r for r in rows if r["session_date"] <= d_to]
            rows.sort(key=lambda r: r["session_date"], reverse=True)
            return rows[offset : offset + limit]

        raise NotImplementedError(f"Unexpected fetch query: {query}")

    async def fetchrow(self, query: str, *args):
        if "FROM users" in query and "WHERE id = $1" in query:
            uid = UUID(str(args[0]))
            return self.users.get(uid)

        if "FROM institution_settings" in query:
            return self.settings

        if "FROM students s" in query and "WHERE s.user_id = $1" in query:
            uid = args[0]
            for s in self.students.values():
                if s["user_id"] == uid:
                    return self._joined_student(s)
            return None

        if "FROM students s" in query and "WHERE s.id = $1" in query:
            s = self.students.get(args[0])
            return self._joined_student(s) if s else None

        if "FROM students" in query and "FOR UPDATE" in query:
            return self.students.get(args[0])

        if "FROM students" in query and "roll_number = $1" in query:
            roll, exclude_id = args
            for s in self.students.values():
                if s["roll_number"] == roll and s["id"] != exclude_id:
                    return {"id": s["id"]}
            return None

        if "INSERT INTO attendance_sessions" in query:
            session_date, created_by = args
            if any(s["session_date"] == session_date for s in self.sessions.values()):
                return None
            sid = uuid4()
            row = {
                "id": sid,
                "session_date": session_date,
                "status": "ACTIVE",
                "created_by": created_by,
                "created_at": datetime.now(timezone.utc),
                "closed_at": None,
            }
            self.sessions[sid] = row
            return row

        if "FROM attendance_sessions" in query and "WHERE session_date = $1" in query:
            for s in self.sessions.values():
                if s["session_date"] == args[0]:
                    return s
            return None

        if "FROM attendance_sessions" in query and "WHERE id = $1" in query:
            return self.sessions.get(args[0])

        if "UPDATE attendance_sessions" in query:
            sid = args[0]
            s = self.sessions[sid]
            now = datetime.now(timezone.utc)
            s["status"] = "CLOSED"
            s["closed_at"] = max(now, s["created_at"])
            return s

        raise NotImplementedError(f"Unexpected fetchrow query: {query}")


class TestPhase3(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Phase3FakeConnection()
        self.admin = self.db.seed_user("admin@inst.edu", "AdminPass123", role="ADMIN")
        self.u1 = self.db.seed_user("alice@inst.edu", "StudPass123", role="STUDENT")
        self.u2 = self.db.seed_user("bob@inst.edu", "StudPass123", role="STUDENT")
        self.u_no_profile = self.db.seed_user("orphan@inst.edu", "StudPass123", role="STUDENT")

        self.b1 = self.db.seed_batch("1", description="Morning", is_active=True)
        self.b2 = self.db.seed_batch("2", description="Afternoon", is_active=True)
        self.b_inactive = self.db.seed_batch("3", description="Archived", is_active=False)

        self.s1 = self.db.seed_student(self.u1, self.b1, "R-01", "Alice Kumar", "9991112222")
        self.s2 = self.db.seed_student(self.u2, self.b2, "R-02", "Bob Verma", None)

        self.admin_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.admin['id']), 'ADMIN')}"
        }
        self.s1_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.u1['id']), 'STUDENT')}"
        }
        self.orphan_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.u_no_profile['id']), 'STUDENT')}"
        }

        async def override_get_db():
            yield self.db

        main_app.dependency_overrides[get_db] = override_get_db

    def tearDown(self):
        main_app.dependency_overrides.clear()

    async def test_student_me_rbac_and_profile(self):
        self.assertEqual((await asgi_request(main_app, "GET", "/api/students/me"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/students/me", headers=self.admin_headers))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/students/me", headers=self.orphan_headers))[0],
            404,
        )

        st, data = await asgi_request(
            main_app, "GET", "/api/students/me", headers=self.s1_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(data["email"], "alice@inst.edu")
        self.assertEqual(data["roll_number"], "R-01")
        self.assertEqual(data["batch_name"], "1")
        self.assertEqual(data["batch_description"], "Morning")

    async def test_admin_student_list_filters_and_get_by_id(self):
        self.assertEqual((await asgi_request(main_app, "GET", "/api/students"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/students", headers=self.s1_headers))[0],
            403,
        )

        st, all_students = await asgi_request(
            main_app, "GET", "/api/students", headers=self.admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual([s["roll_number"] for s in all_students], ["R-01", "R-02"])

        _, batch1 = await asgi_request(
            main_app,
            "GET",
            "/api/students",
            headers=self.admin_headers,
            query_params={"batch_number": "1"},
        )
        self.assertEqual([s["roll_number"] for s in batch1], ["R-01"])

        _, searched = await asgi_request(
            main_app,
            "GET",
            "/api/students",
            headers=self.admin_headers,
            query_params={"search": "verma"},
        )
        self.assertEqual([s["roll_number"] for s in searched], ["R-02"])

        st_one, one = await asgi_request(
            main_app, "GET", f"/api/students/{self.s1['id']}", headers=self.admin_headers
        )
        self.assertEqual(st_one, 200)
        self.assertEqual(one["id"], str(self.s1["id"]))

        self.assertEqual(
            (await asgi_request(main_app, "GET", f"/api/students/{uuid4()}", headers=self.admin_headers))[0],
            404,
        )

    async def test_admin_update_student_and_sync_user_active(self):
        # Empty update -> 400; null required field -> 422
        self.assertEqual(
            (await asgi_request(main_app, "PATCH", f"/api/students/{self.s1['id']}", headers=self.admin_headers, json_body={}))[0],
            400,
        )
        self.assertEqual(
            (await asgi_request(main_app, "PATCH", f"/api/students/{self.s1['id']}", headers=self.admin_headers, json_body={"full_name": None}))[0],
            422,
        )

        # Duplicate roll number -> 409
        self.assertEqual(
            (await asgi_request(main_app, "PATCH", f"/api/students/{self.s1['id']}", headers=self.admin_headers, json_body={"roll_number": "R-02"}))[0],
            409,
        )

        # Transfer to inactive / missing batch -> 400 / 404
        self.assertEqual(
            (await asgi_request(main_app, "PATCH", f"/api/students/{self.s1['id']}", headers=self.admin_headers, json_body={"batch_number": "3"}))[0],
            400,
        )
        self.assertEqual(
            (await asgi_request(main_app, "PATCH", f"/api/students/{self.s1['id']}", headers=self.admin_headers, json_body={"batch_number": "99"}))[0],
            404,
        )

        # Valid update: transfer batch using int 2, clear phone, update name
        st_upd, upd = await asgi_request(
            main_app,
            "PATCH",
            f"/api/students/{self.s1['id']}",
            headers=self.admin_headers,
            json_body={"batch_number": 2, "phone": None, "full_name": "  Alice K.  "},
        )
        self.assertEqual(st_upd, 200, upd)
        self.assertEqual(upd["batch_name"], "2")
        self.assertIsNone(upd["phone"])
        self.assertEqual(upd["full_name"], "Alice K.")

        # Deactivating student syncs users.is_active -> immediately blocks student JWT
        st_deact, deact = await asgi_request(
            main_app,
            "PATCH",
            f"/api/students/{self.s1['id']}",
            headers=self.admin_headers,
            json_body={"is_active": False},
        )
        self.assertEqual(st_deact, 200)
        self.assertFalse(deact["is_active"])
        self.assertFalse(deact["user_is_active"])
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/students/me", headers=self.s1_headers))[0],
            401,
        )

        # Reactivating restores access
        st_react, react = await asgi_request(
            main_app,
            "PATCH",
            f"/api/students/{self.s1['id']}",
            headers=self.admin_headers,
            json_body={"is_active": True},
        )
        self.assertEqual(st_react, 200)
        self.assertTrue(react["user_is_active"])
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/students/me", headers=self.s1_headers))[0],
            200,
        )

    async def test_session_lifecycle_rbac_and_token_revocation(self):
        # RBAC checks
        self.assertEqual((await asgi_request(main_app, "POST", "/api/sessions"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/sessions", headers=self.s1_headers))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/sessions/today", headers=self.admin_headers))[0],
            404,
        )

        # Open today's session (date in Asia/Kolkata)
        st_open, session = await asgi_request(
            main_app, "POST", "/api/sessions", headers=self.admin_headers
        )
        self.assertEqual(st_open, 201, session)
        expected_date = get_local_date(tz_name="Asia/Kolkata").isoformat()
        self.assertEqual(session["session_date"], expected_date)
        self.assertEqual(session["status"], "ACTIVE")
        self.assertIsNone(session["closed_at"])
        self.assertEqual(session["created_by"], str(self.admin["id"]))

        # Opening again for same date -> 409
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/sessions", headers=self.admin_headers))[0],
            409,
        )

        # Today & by-id endpoints
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/sessions/today", headers=self.admin_headers))[0],
            200,
        )
        self.assertEqual(
            (await asgi_request(main_app, "GET", f"/api/sessions/{session['id']}", headers=self.admin_headers))[0],
            200,
        )
        self.assertEqual(
            (await asgi_request(main_app, "GET", f"/api/sessions/{uuid4()}", headers=self.admin_headers))[0],
            404,
        )

        # Invalid date range -> 400
        self.assertEqual(
            (
                await asgi_request(
                    main_app,
                    "GET",
                    "/api/sessions",
                    headers=self.admin_headers,
                    query_params={"date_from": "2026-12-30", "date_to": "2026-12-01"},
                )
            )[0],
            400,
        )

        # Seed an unrevoked QR token for this session
        sid = UUID(session["id"])
        self.db.qr_tokens.append(
            {
                "session_id": sid,
                "token_hash": "a" * 64,
                "created_at": datetime.now(timezone.utc) - timedelta(seconds=5),
                "revoked_at": None,
            }
        )

        # Close session -> status CLOSED, closed_at set, active QR token revoked
        st_close, closed = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/close", headers=self.admin_headers
        )
        self.assertEqual(st_close, 200, closed)
        self.assertEqual(closed["status"], "CLOSED")
        self.assertIsNotNone(closed["closed_at"])
        self.assertIsNotNone(self.db.qr_tokens[0]["revoked_at"])

        # Closing again -> 409
        self.assertEqual(
            (await asgi_request(main_app, "POST", f"/api/sessions/{sid}/close", headers=self.admin_headers))[0],
            409,
        )

        # Filter list by status=CLOSED
        st_list, items = await asgi_request(
            main_app,
            "GET",
            "/api/sessions",
            headers=self.admin_headers,
            query_params={"status": "CLOSED"},
        )
        self.assertEqual(st_list, 200)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], str(sid))


if __name__ == "__main__":
    unittest.main()
