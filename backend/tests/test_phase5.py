import os
import sys
import unittest
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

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
from app.utils.security import hash_password
from tests.test_phase1 import asgi_request


IST = ZoneInfo("Asia/Kolkata")


def batch_sort_key(name: str):
    cleaned = name.strip()
    if cleaned.isdigit() and len(cleaned) <= 18:
        return (0, int(cleaned), name)
    return (1, 0, name)


class _Tx:
    def __init__(self, conn: "FullLifecycleFakeDB"):
        self.conn = conn

    async def __aenter__(self):
        self._users = {k: dict(v) for k, v in self.conn.users.items()}
        self._batches = {k: dict(v) for k, v in self.conn.batches.items()}
        self._students = {k: dict(v) for k, v in self.conn.students.items()}
        self._sessions = {k: dict(v) for k, v in self.conn.sessions.items()}
        self._qr_tokens = [dict(t) for t in self.conn.qr_tokens]
        self._attendance = [dict(a) for a in self.conn.attendance]
        self._settings = dict(self.conn.settings) if self.conn.settings else None
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.conn.users = self._users
            self.conn.batches = self._batches
            self.conn.students = self._students
            self.conn.sessions = self._sessions
            self.conn.qr_tokens = self._qr_tokens
            self.conn.attendance = self._attendance
            self.conn.settings = self._settings
        return False


class FullLifecycleFakeDB:
    """In-memory DB supporting the entire Phase 1-5 lifecycle for E2E tests."""

    def __init__(self):
        self.server_now = datetime(2026, 12, 27, 9, 10, 0, tzinfo=IST).astimezone(timezone.utc)
        self.users: dict[UUID, dict] = {}
        self.batches: dict[UUID, dict] = {}
        self.students: dict[UUID, dict] = {}
        self.sessions: dict[UUID, dict] = {}
        self.qr_tokens: list[dict] = []
        self.attendance: list[dict] = []
        self.settings: dict | None = None

    def transaction(self):
        return _Tx(self)

    def seed_admin(self, email: str, password: str) -> dict:
        uid = uuid4()
        row = {
            "id": uid,
            "email": email.lower(),
            "password_hash": hash_password(password),
            "role": "ADMIN",
            "is_active": True,
        }
        self.users[uid] = row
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

    def _filtered_sessions(self, query: str, args) -> list[dict]:
        rows = list(self.sessions.values())
        idx = 0
        if "session_date >=" in query:
            rows = [r for r in rows if r["session_date"] >= args[idx]]
            idx += 1
        if "session_date <=" in query:
            rows = [r for r in rows if r["session_date"] <= args[idx]]
        return rows

    async def execute(self, query: str, *args):
        if "UPDATE students" in query:
            student_id, batch_id, roll_number, full_name, phone, is_active = args
            self.students[student_id].update(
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
            uid, is_active = args
            self.users[uid]["is_active"] = is_active
            return "UPDATE 1"
        if "UPDATE qr_tokens" in query and "revoked_at" in query:
            sid = args[0]
            count = 0
            for t in self.qr_tokens:
                if t["session_id"] == sid and t["revoked_at"] is None:
                    t["revoked_at"] = max(self.server_now, t["created_at"])
                    count += 1
            return f"UPDATE {count}"
        raise NotImplementedError(f"Unexpected execute: {query}")

    async def fetchval(self, query: str, *args):
        if "SELECT NOW()" in query:
            return self.server_now
        if "SELECT COUNT(*)" in query and "FROM students s" in query:
            batch_id = args[0] if args else None
            return sum(
                1
                for s in self.students.values()
                if s["is_active"]
                and self.users[s["user_id"]]["is_active"]
                and (batch_id is None or s["batch_id"] == batch_id)
            )
        if "SELECT COUNT(*) FROM attendance_sessions" in query:
            return len(self._filtered_sessions(query, args))
        raise NotImplementedError(f"Unexpected fetchval: {query}")

    async def fetch(self, query: str, *args):
        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            matches = [
                b for b in self.batches.values() if b["batch_name"].strip().lower() == needle.lower()
            ]
            matches.sort(key=lambda b: (b["batch_name"].strip() == needle), reverse=True)
            return matches[:2]

        if "FROM batches" in query and "WHERE is_active = TRUE" in query:
            return sorted(
                [b for b in self.batches.values() if b["is_active"]],
                key=lambda b: batch_sort_key(b["batch_name"]),
            )

        if "LEFT JOIN attendance a" in query and "a.id IS NULL" in query:
            session_id = args[0]
            limit, offset = args[-2], args[-1]
            batch_id = args[1] if "s.batch_id =" in query else None
            present_sids = {a["student_id"] for a in self.attendance if a["session_id"] == session_id}
            rows = []
            for s in self.students.values():
                u = self.users[s["user_id"]]
                b = self.batches[s["batch_id"]]
                if not (s["is_active"] and u["is_active"]):
                    continue
                if batch_id is not None and s["batch_id"] != batch_id:
                    continue
                if s["id"] in present_sids:
                    continue
                rows.append(
                    {
                        "student_id": s["id"],
                        "user_id": s["user_id"],
                        "full_name": s["full_name"],
                        "roll_number": s["roll_number"],
                        "email": u["email"],
                        "phone": s["phone"],
                        "batch_id": s["batch_id"],
                        "batch_name": b["batch_name"],
                    }
                )
            rows.sort(key=lambda r: (batch_sort_key(r["batch_name"]), r["roll_number"]))
            return rows[offset : offset + limit]

        if "a.id AS attendance_id" in query and "JOIN batches b" in query:
            session_id = args[0]
            limit, offset = args[-2], args[-1]
            idx = 1
            batch_id = None
            status_filter = None
            if "s.batch_id =" in query:
                batch_id = args[idx]
                idx += 1
            if "a.attendance_status =" in query:
                status_filter = args[idx]
            rows = []
            for a in self.attendance:
                if a["session_id"] != session_id:
                    continue
                s = self.students[a["student_id"]]
                u = self.users[s["user_id"]]
                b = self.batches[s["batch_id"]]
                if batch_id is not None and s["batch_id"] != batch_id:
                    continue
                if status_filter is not None and a["attendance_status"] != status_filter:
                    continue
                rows.append(
                    {
                        "attendance_id": a["id"],
                        "student_id": s["id"],
                        "full_name": s["full_name"],
                        "roll_number": s["roll_number"],
                        "email": u["email"],
                        "batch_id": s["batch_id"],
                        "batch_name": b["batch_name"],
                        "marked_at": a["marked_at"],
                        "distance_metres": a["distance_metres"],
                        "attendance_status": a["attendance_status"],
                    }
                )
            rows.sort(key=lambda r: (r["marked_at"], r["roll_number"]))
            return rows[offset : offset + limit]

        if "a.id AS attendance_id" in query and "a.student_id = $1" in query:
            student_id = args[0]
            limit, offset = args[-2], args[-1]
            idx = 1
            d_from = args[idx] if "s.session_date >=" in query else None
            if d_from is not None:
                idx += 1
            d_to = args[idx] if "s.session_date <=" in query else None
            rows = []
            for a in self.attendance:
                if a["student_id"] != student_id:
                    continue
                ses = self.sessions[a["session_id"]]
                if d_from and ses["session_date"] < d_from:
                    continue
                if d_to and ses["session_date"] > d_to:
                    continue
                rows.append(
                    {
                        "attendance_id": a["id"],
                        "session_id": ses["id"],
                        "session_date": ses["session_date"],
                        "marked_at": a["marked_at"],
                        "distance_metres": a["distance_metres"],
                        "attendance_status": a["attendance_status"],
                    }
                )
            rows.sort(key=lambda r: (r["session_date"], r["marked_at"]), reverse=True)
            return rows[offset : offset + limit]

        if "GROUP BY s.id" in query and "WHERE s.batch_id = $1" in query:
            batch_id = args[0]
            idx = 1
            d_from = args[idx] if "ses.session_date >=" in query else None
            if d_from is not None:
                idx += 1
            d_to = args[idx] if "ses.session_date <=" in query else None
            rows = []
            for s in self.students.values():
                u = self.users[s["user_id"]]
                if s["batch_id"] != batch_id or not (s["is_active"] and u["is_active"]):
                    continue
                matching = []
                for a in self.attendance:
                    if a["student_id"] != s["id"]:
                        continue
                    ses = self.sessions[a["session_id"]]
                    if d_from and ses["session_date"] < d_from:
                        continue
                    if d_to and ses["session_date"] > d_to:
                        continue
                    matching.append(a)
                rows.append(
                    {
                        "student_id": s["id"],
                        "full_name": s["full_name"],
                        "roll_number": s["roll_number"],
                        "email": u["email"],
                        "is_active": True,
                        "present_count": len(matching),
                        "on_time_count": sum(1 for m in matching if m["attendance_status"] == "ON_TIME"),
                        "late_count": sum(1 for m in matching if m["attendance_status"] == "LATE"),
                    }
                )
            rows.sort(key=lambda r: r["roll_number"])
            return rows

        raise NotImplementedError(f"Unexpected fetch: {query}")

    async def fetchrow(self, query: str, *args):
        if "FROM users" in query and "WHERE email = $1" in query:
            for u in self.users.values():
                if u["email"] == args[0]:
                    return u
            return None

        if "FROM users" in query and "WHERE id = $1" in query:
            return self.users.get(UUID(str(args[0])))

        if "FROM institution_settings" in query:
            return self.settings

        if "INSERT INTO institution_settings" in query:
            inst_name, lat, lng, radius, opening_time, tz = args
            if self.settings is None:
                self.settings = {"id": uuid4()}
            self.settings.update(
                {
                    "institution_name": inst_name,
                    "latitude": lat,
                    "longitude": lng,
                    "geofence_radius": radius,
                    "opening_time": opening_time,
                    "timezone": tz,
                    "updated_at": self.server_now,
                }
            )
            return self.settings

        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            for b in self.batches.values():
                if b["batch_name"].strip().lower() == needle.lower():
                    return {"id": b["id"]}
            return None

        if "FROM batches" in query and "WHERE id = $1" in query:
            return self.batches.get(args[0])

        if "INSERT INTO batches" in query:
            name, desc, is_active = args
            if any(b["batch_name"] == name for b in self.batches.values()):
                return None
            bid = uuid4()
            row = {
                "id": bid,
                "batch_name": name,
                "description": desc,
                "is_active": is_active,
                "created_at": self.server_now,
            }
            self.batches[bid] = row
            return row

        if "INSERT INTO users" in query:
            email, pw_hash = args
            if any(u["email"] == email for u in self.users.values()):
                return None
            uid = uuid4()
            row = {
                "id": uid,
                "email": email,
                "password_hash": pw_hash,
                "role": "STUDENT",
                "is_active": True,
            }
            self.users[uid] = row
            return row

        if "INSERT INTO students" in query:
            user_id, batch_id, roll_number, full_name, phone = args
            if any(s["roll_number"] == roll_number for s in self.students.values()):
                return None
            sid = uuid4()
            row = {
                "id": sid,
                "user_id": user_id,
                "batch_id": batch_id,
                "roll_number": roll_number,
                "full_name": full_name,
                "phone": phone,
                "is_active": True,
                "created_at": self.server_now,
            }
            self.students[sid] = row
            return row

        if "FROM students s" in query and "WHERE s.id = $1" in query:
            s = self.students.get(args[0])
            return self._joined_student(s) if s else None

        if "FROM students" in query and "WHERE user_id = $1" in query:
            for s in self.students.values():
                if s["user_id"] == args[0]:
                    return s
            return None

        if "FROM students" in query and "FOR UPDATE" in query:
            return self.students.get(args[0])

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
                "created_at": self.server_now,
                "closed_at": None,
            }
            self.sessions[sid] = row
            return row

        if "FROM attendance_sessions" in query and "WHERE id = $1" in query:
            return self.sessions.get(args[0])

        if "UPDATE attendance_sessions" in query:
            sid = args[0]
            s = self.sessions[sid]
            s["status"] = "CLOSED"
            s["closed_at"] = max(self.server_now, s["created_at"])
            return s

        if "INSERT INTO qr_tokens" in query:
            session_id, token_hash, expire_seconds = args
            row = {
                "id": uuid4(),
                "session_id": session_id,
                "token_hash": token_hash,
                "created_at": self.server_now,
                "expires_at": self.server_now + timedelta(seconds=expire_seconds),
                "revoked_at": None,
            }
            self.qr_tokens.append(row)
            return row

        if "FROM qr_tokens qt" in query and "token_hash = $1" in query:
            token_hash = args[0]
            for t in self.qr_tokens:
                if t["token_hash"] == token_hash:
                    s = self.sessions[t["session_id"]]
                    return {
                        "token_id": t["id"],
                        "session_id": t["session_id"],
                        "expires_at": t["expires_at"],
                        "revoked_at": t["revoked_at"],
                        "created_at": t["created_at"],
                        "session_date": s["session_date"],
                        "session_status": s["status"],
                    }
            return None

        if "INSERT INTO attendance" in query:
            student_id, session_id, marked_at, lat, lng, dist, status = args
            if any(a["student_id"] == student_id and a["session_id"] == session_id for a in self.attendance):
                return None
            row = {
                "id": uuid4(),
                "student_id": student_id,
                "session_id": session_id,
                "marked_at": marked_at,
                "latitude": lat,
                "longitude": lng,
                "distance_metres": dist,
                "attendance_status": status,
                "created_at": marked_at,
            }
            self.attendance.append(row)
            return row

        if "active_present_count" in query:
            session_id = args[0]
            batch_id = args[1] if len(args) > 1 else None
            matching = [
                a
                for a in self.attendance
                if a["session_id"] == session_id
                and (batch_id is None or self.students[a["student_id"]]["batch_id"] == batch_id)
            ]
            return {
                "present_count": len(matching),
                "on_time_count": sum(1 for m in matching if m["attendance_status"] == "ON_TIME"),
                "late_count": sum(1 for m in matching if m["attendance_status"] == "LATE"),
                "active_present_count": sum(
                    1
                    for m in matching
                    if self.students[m["student_id"]]["is_active"]
                    and self.users[self.students[m["student_id"]]["user_id"]]["is_active"]
                ),
            }

        if "COUNT(a.id) AS present_count" in query and "a.student_id = $1" in query:
            student_id = args[0]
            idx = 1
            d_from = args[idx] if "s.session_date >=" in query else None
            if d_from is not None:
                idx += 1
            d_to = args[idx] if "s.session_date <=" in query else None
            matching = []
            for a in self.attendance:
                if a["student_id"] != student_id:
                    continue
                ses = self.sessions[a["session_id"]]
                if d_from and ses["session_date"] < d_from:
                    continue
                if d_to and ses["session_date"] > d_to:
                    continue
                matching.append(a)
            return {
                "present_count": len(matching),
                "on_time_count": sum(1 for m in matching if m["attendance_status"] == "ON_TIME"),
                "late_count": sum(1 for m in matching if m["attendance_status"] == "LATE"),
            }

        raise NotImplementedError(f"Unexpected fetchrow: {query}")


class TestPhase5FullLifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = FullLifecycleFakeDB()
        self.admin = self.db.seed_admin("admin@inst.edu", "AdminPass123")

        async def override_get_db():
            yield self.db

        main_app.dependency_overrides[get_db] = override_get_db

    def tearDown(self):
        main_app.dependency_overrides.clear()

    async def test_complete_end_to_end_lifecycle_and_reports(self):
        # 1. Admin logs in
        st, login = await asgi_request(
            main_app,
            "POST",
            "/api/auth/login",
            json_body={"email": "admin@inst.edu", "password": "AdminPass123"},
        )
        self.assertEqual(st, 200)
        admin_headers = {"Authorization": f"Bearer {login['access_token']}"}

        # 2. Admin configures institution settings (09:00 opening, 50m radius, Asia/Kolkata)
        lat, lng = 17.385044, 78.486671
        st, _ = await asgi_request(
            main_app,
            "PUT",
            "/api/settings",
            headers=admin_headers,
            json_body={
                "institution_name": "Main Campus",
                "latitude": lat,
                "longitude": lng,
                "geofence_radius": 50,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(st, 200)

        # 3. Admin creates batches "1" and "2"
        _, b1 = await asgi_request(
            main_app, "POST", "/api/batches", headers=admin_headers, json_body={"batch_name": 1, "description": "Jan"}
        )
        _, b2 = await asgi_request(
            main_app, "POST", "/api/batches", headers=admin_headers, json_body={"batch_name": "2", "description": "Feb"}
        )

        # Public batch list returns both active batches in order
        st, pub_batches = await asgi_request(main_app, "GET", "/api/batches")
        self.assertEqual(st, 200)
        self.assertEqual([b["batch_name"] for b in pub_batches], ["1", "2"])

        # 4. Students self-register (2 in batch 1, 1 in batch 2, plus 1 deactivated student in batch 1)
        async def signup_and_login(email, name, roll, batch_num):
            r_st, reg = await asgi_request(
                main_app,
                "POST",
                "/api/auth/register",
                json_body={
                    "email": email,
                    "password": "StrongPassword123",
                    "full_name": name,
                    "roll_number": roll,
                    "batch_number": batch_num,
                },
            )
            self.assertEqual(r_st, 201, reg)
            l_st, lg = await asgi_request(
                main_app, "POST", "/api/auth/login", json_body={"email": email, "password": "StrongPassword123"}
            )
            self.assertEqual(l_st, 200)
            return reg, {"Authorization": f"Bearer {lg['access_token']}"}

        s1, h1 = await signup_and_login("s1@inst.edu", "Alice", "R-01", 1)
        s2, h2 = await signup_and_login("s2@inst.edu", "Bob", "R-02", "1")
        s3, _ = await signup_and_login("s3@inst.edu", "Cara", "R-03", "2")
        s4, _ = await signup_and_login("s4@inst.edu", "Dan", "R-04", "1")

        # Deactivate Dan (should NOT appear as absentee or inflate denominator!)
        st, _ = await asgi_request(
            main_app,
            "PATCH",
            f"/api/students/{s4['student_id']}",
            headers=admin_headers,
            json_body={"is_active": False},
        )
        self.assertEqual(st, 200)

        # 5. Admin opens today's session (09:10 IST)
        st, session = await asgi_request(main_app, "POST", "/api/sessions", headers=admin_headers)
        self.assertEqual(st, 201)
        sid = session["id"]

        # 6. Admin generates QR #1 -> Alice marks ON_TIME at 09:10 IST
        _, qr1 = await asgi_request(main_app, "POST", f"/api/sessions/{sid}/qr", headers=admin_headers)
        st, m1 = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=h1,
            json_body={"qr_token": qr1["token"], "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st, 201)
        self.assertEqual(m1["attendance_status"], "ON_TIME")

        # Duplicate blocked -> 409
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=h1, json_body={"qr_token": qr1["token"], "latitude": lat, "longitude": lng}))[0],
            409,
        )

        # 7. Outside geofence rejected -> 403
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=h2, json_body={"qr_token": qr1["token"], "latitude": lat + 0.002, "longitude": lng}))[0],
            403,
        )

        # 8. Advance server time to 09:35 IST (qr1 expired, LATE window) -> rotate to qr2
        self.db.server_now = datetime(2026, 12, 27, 9, 35, 0, tzinfo=IST).astimezone(timezone.utc)
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=h2, json_body={"qr_token": qr1["token"], "latitude": lat, "longitude": lng}))[0],
            400,
        )
        _, qr2 = await asgi_request(main_app, "POST", f"/api/sessions/{sid}/qr", headers=admin_headers)

        # Bob marks LATE at 09:35 IST
        st, m2 = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=h2,
            json_body={"qr_token": qr2["token"], "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st, 201)
        self.assertEqual(m2["attendance_status"], "LATE")

        # 9. Admin closes session (revokes qr2)
        st, closed = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/close", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(closed["status"], "CLOSED")

        # 10. RBAC: Student CANNOT access any admin reports (403)
        for path in (
            f"/api/reports/sessions/{sid}/summary",
            f"/api/reports/sessions/{sid}/absentees",
            f"/api/reports/sessions/{sid}/attendance",
            f"/api/reports/students/{s1['student_id']}",
            f"/api/reports/batches/{b1['id']}",
        ):
            self.assertEqual((await asgi_request(main_app, "GET", path, headers=h1))[0], 403)
            self.assertEqual((await asgi_request(main_app, "GET", path))[0], 401)

        # 11. Verify session summary (3 active students: Alice ON_TIME, Bob LATE, Cara ABSENT; Dan excluded)
        st, summary = await asgi_request(
            main_app, "GET", f"/api/reports/sessions/{sid}/summary", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(summary["total_active_students"], 3)
        self.assertEqual(summary["present_count"], 2)
        self.assertEqual(summary["on_time_count"], 1)
        self.assertEqual(summary["late_count"], 1)
        self.assertEqual(summary["absent_count"], 1)
        self.assertEqual(summary["attendance_percentage"], 66.67)

        # Batch 1 summary: 2 active (Dan excluded), 2 present -> 100.0%
        st, b1_sum = await asgi_request(
            main_app,
            "GET",
            f"/api/reports/sessions/{sid}/summary",
            headers=admin_headers,
            query_params={"batch_number": "1"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(b1_sum["total_active_students"], 2)
        self.assertEqual(b1_sum["absent_count"], 0)
        self.assertEqual(b1_sum["attendance_percentage"], 100.0)

        # Absentee list: ONLY Cara (Dan is inactive!)
        st, absentees = await asgi_request(
            main_app, "GET", f"/api/reports/sessions/{sid}/absentees", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual([a["roll_number"] for a in absentees], ["R-03"])

        # Present list filtered by status=LATE -> ONLY Bob
        st, late_list = await asgi_request(
            main_app,
            "GET",
            f"/api/reports/sessions/{sid}/attendance",
            headers=admin_headers,
            query_params={"status": "LATE"},
        )
        self.assertEqual(st, 200)
        self.assertEqual([x["roll_number"] for x in late_list], ["R-02"])

        # Student report for Alice & Cara
        st, alice_rep = await asgi_request(
            main_app, "GET", f"/api/reports/students/{s1['student_id']}", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(alice_rep["attendance_percentage"], 100.0)
        self.assertEqual(alice_rep["on_time_count"], 1)

        st, cara_rep = await asgi_request(
            main_app, "GET", f"/api/reports/students/{s3['student_id']}", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(cara_rep["absent_count"], 1)
        self.assertEqual(cara_rep["attendance_percentage"], 0.0)

        # Batch report for Batch 1 (Dan excluded)
        st, b1_rep = await asgi_request(
            main_app, "GET", f"/api/reports/batches/{b1['id']}", headers=admin_headers
        )
        self.assertEqual(st, 200)
        self.assertEqual(b1_rep["total_active_students"], 2)
        self.assertEqual(b1_rep["attendance_percentage"], 100.0)
        self.assertEqual([x["roll_number"] for x in b1_rep["students"]], ["R-01", "R-02"])

        # Validation errors: invalid date range (400), blank batch_number (400), missing batch (404)
        self.assertEqual(
            (
                await asgi_request(
                    main_app,
                    "GET",
                    f"/api/reports/students/{s1['student_id']}",
                    headers=admin_headers,
                    query_params={"date_from": "2026-12-31", "date_to": "2026-12-01"},
                )
            )[0],
            400,
        )
        self.assertEqual(
            (
                await asgi_request(
                    main_app,
                    "GET",
                    f"/api/reports/sessions/{sid}/absentees",
                    headers=admin_headers,
                    query_params={"batch_number": "   "},
                )
            )[0],
            400,
        )
        self.assertEqual(
            (
                await asgi_request(
                    main_app,
                    "GET",
                    f"/api/reports/sessions/{sid}/absentees",
                    headers=admin_headers,
                    query_params={"batch_number": "999"},
                )
            )[0],
            404,
        )


if __name__ == "__main__":
    unittest.main()
