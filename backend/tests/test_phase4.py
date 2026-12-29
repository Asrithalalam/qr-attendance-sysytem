import asyncio
import os
import re
import sys
import unittest
from datetime import datetime, time, timedelta, timezone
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
from app.utils.geofence import calculate_haversine_distance_metres, is_within_geofence
from app.utils.qr_tokens import generate_raw_qr_token, hash_qr_token
from app.utils.security import create_access_token, hash_password
from tests.test_phase1 import asgi_request


IST = ZoneInfo("Asia/Kolkata")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class _Tx:
    def __init__(self, conn: "Phase4FakeConnection"):
        self.conn = conn

    async def __aenter__(self):
        self._qr_tokens = [dict(t) for t in self.conn.qr_tokens]
        self._attendance = [dict(a) for a in self.conn.attendance]
        self._sessions = {k: dict(v) for k, v in self.conn.sessions.items()}
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.conn.qr_tokens = self._qr_tokens
            self.conn.attendance = self._attendance
            self.conn.sessions = self._sessions
        return False


class Phase4FakeConnection:
    def __init__(self):
        self.server_now = datetime(2026, 12, 27, 9, 15, 0, tzinfo=IST).astimezone(timezone.utc)
        self.users: dict[UUID, dict] = {}
        self.students: dict[UUID, dict] = {}
        self.sessions: dict[UUID, dict] = {}
        self.qr_tokens: list[dict] = []
        self.attendance: list[dict] = []
        self.settings: dict | None = {
            "id": uuid4(),
            "institution_name": "ABC Institute",
            "latitude": 17.385044,
            "longitude": 78.486671,
            "geofence_radius": 50,
            "opening_time": time(9, 0),
            "timezone": "Asia/Kolkata",
            "updated_at": self.server_now,
        }

    def transaction(self):
        return _Tx(self)

    def seed_user(self, email: str, role: str, is_active: bool = True) -> dict:
        uid = uuid4()
        row = {
            "id": uid,
            "email": email,
            "password_hash": hash_password("StrongPass123"),
            "role": role,
            "is_active": is_active,
        }
        self.users[uid] = row
        return row

    def seed_student(self, user: dict, is_active: bool = True) -> dict:
        sid = uuid4()
        row = {
            "id": sid,
            "user_id": user["id"],
            "is_active": is_active,
        }
        self.students[sid] = row
        return row

    def seed_session(self, session_date=None, status: str = "ACTIVE", created_by: UUID | None = None) -> dict:
        sid = uuid4()
        if session_date is None:
            session_date = self.server_now.astimezone(IST).date()
        row = {
            "id": sid,
            "session_date": session_date,
            "status": status,
            "created_by": created_by or uuid4(),
            "created_at": self.server_now - timedelta(minutes=30),
            "closed_at": self.server_now if status == "CLOSED" else None,
        }
        self.sessions[sid] = row
        return row

    async def fetchval(self, query: str, *args):
        if "SELECT NOW()" in query:
            return self.server_now
        raise NotImplementedError(f"Unexpected fetchval query: {query}")

    async def execute(self, query: str, *args):
        if "UPDATE qr_tokens" in query and "revoked_at" in query:
            session_id = args[0]
            count = 0
            for tok in self.qr_tokens:
                if tok["session_id"] == session_id and tok["revoked_at"] is None:
                    tok["revoked_at"] = max(self.server_now, tok["created_at"])
                    count += 1
            return f"UPDATE {count}"
        raise NotImplementedError(f"Unexpected execute query: {query}")

    async def fetch(self, query: str, *args):
        if "FROM attendance a" in query:
            student_id = args[0]
            limit, offset = args[-2], args[-1]
            rows = []
            for a in self.attendance:
                if a["student_id"] != student_id:
                    continue
                s = self.sessions[a["session_id"]]
                rec = dict(a)
                rec["session_date"] = s["session_date"]
                rows.append(rec)
            idx = 1
            if "s.session_date >=" in query:
                d_from = args[idx]
                rows = [r for r in rows if r["session_date"] >= d_from]
                idx += 1
            if "s.session_date <=" in query:
                d_to = args[idx]
                rows = [r for r in rows if r["session_date"] <= d_to]
            rows.sort(key=lambda r: (r["session_date"], r["marked_at"]), reverse=True)
            return rows[offset : offset + limit]
        raise NotImplementedError(f"Unexpected fetch query: {query}")

    async def fetchrow(self, query: str, *args):
        if "FROM users" in query and "WHERE id = $1" in query:
            return self.users.get(UUID(str(args[0])))

        if "FROM students" in query and "WHERE user_id = $1" in query:
            uid = args[0]
            for s in self.students.values():
                if s["user_id"] == uid:
                    return s
            return None

        if "FROM institution_settings" in query:
            return self.settings

        if "FROM attendance_sessions" in query and "WHERE id = $1" in query:
            return self.sessions.get(args[0])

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

        if "FROM qr_tokens" in query and "expires_at > NOW()" in query:
            session_id = args[0]
            active = [
                t
                for t in self.qr_tokens
                if t["session_id"] == session_id
                and t["revoked_at"] is None
                and t["expires_at"] > self.server_now
            ]
            active.sort(key=lambda t: t["created_at"], reverse=True)
            return active[0] if active else None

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
            for a in self.attendance:
                if a["student_id"] == student_id and a["session_id"] == session_id:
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

        raise NotImplementedError(f"Unexpected fetchrow query: {query}")


class TestPhase4Utilities(unittest.TestCase):
    def test_qr_token_generation_and_hash_format(self):
        t1 = generate_raw_qr_token()
        t2 = generate_raw_qr_token()
        self.assertNotEqual(t1, t2)
        self.assertGreaterEqual(len(t1), 32)
        h1 = hash_qr_token(t1)
        self.assertRegex(h1, SHA256_HEX_RE)
        self.assertEqual(h1, hash_qr_token(t1))
        self.assertNotEqual(h1, t1)

    def test_haversine_distance_and_geofence(self):
        lat, lng = 17.385044, 78.486671
        self.assertAlmostEqual(calculate_haversine_distance_metres(lat, lng, lat, lng), 0.0, places=6)
        # ~0.0004 degrees latitude is ~44.5m (inside 50m)
        near = calculate_haversine_distance_metres(lat, lng, lat + 0.0004, lng)
        self.assertTrue(40.0 < near < 50.0)
        self.assertTrue(is_within_geofence(near, 50))
        self.assertTrue(is_within_geofence(50.0, 50))  # boundary inclusive
        self.assertFalse(is_within_geofence(50.01, 50))
        # ~0.001 degrees latitude is ~111m (outside 50m)
        far = calculate_haversine_distance_metres(lat, lng, lat + 0.001, lng)
        self.assertTrue(105.0 < far < 120.0)
        self.assertFalse(is_within_geofence(far, 50))

        with self.assertRaises(ValueError):
            calculate_haversine_distance_metres(float("nan"), lng, lat, lng)
        with self.assertRaises(ValueError):
            calculate_haversine_distance_metres(95.0, lng, lat, lng)
        with self.assertRaises(ValueError):
            is_within_geofence(-1.0, 50)


class TestPhase4Endpoints(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Phase4FakeConnection()
        self.admin = self.db.seed_user("admin@inst.edu", role="ADMIN")
        self.u1 = self.db.seed_user("s1@inst.edu", role="STUDENT")
        self.u2 = self.db.seed_user("s2@inst.edu", role="STUDENT")
        self.u_orphan = self.db.seed_user("orphan@inst.edu", role="STUDENT")

        self.s1 = self.db.seed_student(self.u1, is_active=True)
        self.s2 = self.db.seed_student(self.u2, is_active=False)

        self.session = self.db.seed_session(created_by=self.admin["id"])

        self.admin_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.admin['id']), 'ADMIN')}"
        }
        self.s1_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.u1['id']), 'STUDENT')}"
        }
        self.s2_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.u2['id']), 'STUDENT')}"
        }
        self.orphan_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.u_orphan['id']), 'STUDENT')}"
        }

        async def override_get_db():
            yield self.db

        main_app.dependency_overrides[get_db] = override_get_db

    def tearDown(self):
        main_app.dependency_overrides.clear()

    async def test_qr_generation_rotation_status_and_revoke(self):
        sid = self.session["id"]

        # RBAC
        self.assertEqual((await asgi_request(main_app, "POST", f"/api/sessions/{sid}/qr"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.s1_headers))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", f"/api/sessions/{uuid4()}/qr", headers=self.admin_headers))[0],
            404,
        )

        # Generate first QR (30s lifetime, only hash stored in DB)
        st1, qr1 = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        self.assertEqual(st1, 201, qr1)
        self.assertEqual(qr1["expires_in_seconds"], 30)
        self.assertEqual(len(self.db.qr_tokens), 1)
        self.assertEqual(self.db.qr_tokens[0]["token_hash"], hash_qr_token(qr1["token"]))
        self.assertNotEqual(self.db.qr_tokens[0]["token_hash"], qr1["token"])

        # Status never exposes raw token or hash
        st_status, status_data = await asgi_request(
            main_app, "GET", f"/api/sessions/{sid}/qr/status", headers=self.admin_headers
        )
        self.assertEqual(st_status, 200)
        self.assertTrue(status_data["has_active_token"])
        self.assertNotIn("token", status_data)
        self.assertNotIn("token_hash", status_data)

        # Generate second QR -> first token is atomically revoked
        st2, qr2 = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        self.assertEqual(st2, 201)
        self.assertNotEqual(qr1["token"], qr2["token"])
        self.assertIsNotNone(self.db.qr_tokens[0]["revoked_at"])
        self.assertIsNone(self.db.qr_tokens[1]["revoked_at"])

        # Revoke active QR explicitly
        st_rev, rev = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr/revoke", headers=self.admin_headers
        )
        self.assertEqual(st_rev, 200)
        self.assertEqual(rev["revoked_count"], 1)

        _, status_after = await asgi_request(
            main_app, "GET", f"/api/sessions/{sid}/qr/status", headers=self.admin_headers
        )
        self.assertFalse(status_after["has_active_token"])

        # Cannot generate QR for closed session
        closed_s = self.db.seed_session(status="CLOSED")
        st_closed, _ = await asgi_request(
            main_app, "POST", f"/api/sessions/{closed_s['id']}/qr", headers=self.admin_headers
        )
        self.assertEqual(st_closed, 409)

    async def test_mark_attendance_validations_and_geofence(self):
        sid = self.session["id"]
        _, qr = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        raw_token = qr["token"]
        lat = self.db.settings["latitude"]
        lng = self.db.settings["longitude"]

        # RBAC & student profile checks
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng}))[0],
            401,
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.admin_headers, json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng}))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.orphan_headers, json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng}))[0],
            404,
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.s2_headers, json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng}))[0],
            403,
        )

        # Invalid QR token -> 400
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.s1_headers, json_body={"qr_token": "not-a-real-token", "latitude": lat, "longitude": lng}))[0],
            400,
        )

        # Outside geofence -> 403 (~111m away, max 50m)
        st_far, far_data = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": raw_token, "latitude": lat + 0.001, "longitude": lng},
        )
        self.assertEqual(st_far, 403)
        self.assertIn("outside the allowed geofence", far_data["detail"])

        # Expired token -> 400
        self.db.server_now = self.db.server_now + timedelta(seconds=31)
        st_exp, exp_data = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st_exp, 400)
        self.assertIn("expired", exp_data["detail"].lower())

        # Rotate QR -> old token revoked (400)
        _, qr_new = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        st_rev, rev_data = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": raw_token, "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st_rev, 400)
        self.assertIn("revoked", rev_data["detail"].lower())

        # Yesterday's active session token -> date mismatch (400)
        old_session = self.db.seed_session(
            session_date=self.db.server_now.astimezone(IST).date() - timedelta(days=1),
            status="ACTIVE",
        )
        _, old_qr = await asgi_request(
            main_app, "POST", f"/api/sessions/{old_session['id']}/qr", headers=self.admin_headers
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.s1_headers, json_body={"qr_token": old_qr["token"], "latitude": lat, "longitude": lng}))[0],
            400,
        )

        # Settings missing -> 503
        saved_settings = self.db.settings
        self.db.settings = None
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/attendance/mark", headers=self.s1_headers, json_body={"qr_token": qr_new["token"], "latitude": lat, "longitude": lng}))[0],
            503,
        )
        self.db.settings = saved_settings

    async def test_timing_rules_server_clock_and_duplicate_prevention(self):
        sid = self.session["id"]
        lat = self.db.settings["latitude"]
        lng = self.db.settings["longitude"]

        # Test before 9:00 AM, 9:00:00, 9:30:59 -> ON_TIME; 9:31:00 -> LATE
        timing_cases = [
            (datetime(2026, 12, 27, 8, 50, 0, tzinfo=IST), "ON_TIME"),
            (datetime(2026, 12, 27, 9, 0, 0, tzinfo=IST), "ON_TIME"),
            (datetime(2026, 12, 27, 9, 30, 59, tzinfo=IST), "ON_TIME"),
            (datetime(2026, 12, 27, 9, 31, 0, tzinfo=IST), "LATE"),
        ]
        for ist_dt, expected in timing_cases:
            with self.subTest(ist_dt=ist_dt.isoformat()):
                self.db.attendance.clear()
                self.db.server_now = ist_dt.astimezone(timezone.utc)
                _, qr = await asgi_request(
                    main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
                )
                # Include spoofed client timestamp/status to verify they are ignored
                st, data = await asgi_request(
                    main_app,
                    "POST",
                    "/api/attendance/mark",
                    headers=self.s1_headers,
                    json_body={
                        "qr_token": qr["token"],
                        "latitude": lat,
                        "longitude": lng,
                        "marked_at": "2026-12-27T08:00:00+05:30",
                        "attendance_status": "ON_TIME",
                    },
                )
                self.assertEqual(st, 201, data)
                self.assertEqual(data["attendance_status"], expected)

        # Duplicate prevention with SAME valid token -> 409
        self.db.attendance.clear()
        self.db.server_now = datetime(2026, 12, 27, 9, 10, 0, tzinfo=IST).astimezone(timezone.utc)
        _, qr1 = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        st_first, first = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": qr1["token"], "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st_first, 201, first)

        st_dup_same, _ = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": qr1["token"], "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st_dup_same, 409)

        # Duplicate prevention with ROTATED valid token -> 409
        _, qr2 = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        st_dup_rotated, _ = await asgi_request(
            main_app,
            "POST",
            "/api/attendance/mark",
            headers=self.s1_headers,
            json_body={"qr_token": qr2["token"], "latitude": lat, "longitude": lng},
        )
        self.assertEqual(st_dup_rotated, 409)

        # GET /api/attendance/me returns the single attendance record
        st_me, hist = await asgi_request(
            main_app, "GET", "/api/attendance/me", headers=self.s1_headers
        )
        self.assertEqual(st_me, 200)
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["id"], first["id"])

        # Concurrent double-submit -> strictly one 201, one 409
        self.db.attendance.clear()
        _, qr3 = await asgi_request(
            main_app, "POST", f"/api/sessions/{sid}/qr", headers=self.admin_headers
        )
        r1, r2 = await asyncio.gather(
            asgi_request(
                main_app,
                "POST",
                "/api/attendance/mark",
                headers=self.s1_headers,
                json_body={"qr_token": qr3["token"], "latitude": lat, "longitude": lng},
            ),
            asgi_request(
                main_app,
                "POST",
                "/api/attendance/mark",
                headers=self.s1_headers,
                json_body={"qr_token": qr3["token"], "latitude": lat, "longitude": lng},
            ),
        )
        self.assertEqual(sorted([r1[0], r2[0]]), [201, 409])
        self.assertEqual(len(self.db.attendance), 1)


if __name__ == "__main__":
    unittest.main()
