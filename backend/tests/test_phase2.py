import os
import sys
import unittest
from datetime import datetime, time, timezone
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
from app.utils.security import create_access_token, hash_password
from tests.test_phase1 import asgi_request


def batch_sort_key(batch: dict):
    name = batch["batch_name"].strip()
    if name.isdigit() and len(name) <= 18:
        return (0, int(name), batch["batch_name"])
    return (1, 0, batch["batch_name"])


class FakeTx:
    def __init__(self, conn: "Phase2FakeConnection"):
        self.conn = conn

    async def __aenter__(self):
        self._batches = [dict(b) for b in self.conn.batches]
        self._users = dict(self.conn.users)
        self._students = dict(self.conn.students)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.conn.batches = self._batches
            self.conn.users = self._users
            self.conn.students = self._students
        return False


class Phase2FakeConnection:
    def __init__(self):
        self.batches: list[dict] = []
        self.users: dict[str, dict] = {}
        self.students: dict[str, dict] = {}
        self.settings: dict | None = None

    def transaction(self):
        return FakeTx(self)

    def seed_user(self, email: str, password: str, role: str, is_active: bool = True):
        row = {
            "id": uuid4(),
            "email": email.strip().lower(),
            "password_hash": hash_password(password),
            "role": role,
            "is_active": is_active,
        }
        self.users[row["email"]] = row
        return row

    def seed_batch(self, batch_name: str, description: str | None = None, is_active: bool = True):
        row = {
            "id": uuid4(),
            "batch_name": batch_name,
            "description": description,
            "is_active": is_active,
            "created_at": datetime.now(timezone.utc),
        }
        self.batches.append(row)
        return row

    async def fetch(self, query: str, *args):
        if "FROM batches" in query and "WHERE is_active = TRUE" in query:
            rows = [b for b in self.batches if b["is_active"]]
            return sorted(rows, key=batch_sort_key)

        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            matches = [
                b for b in self.batches if b["batch_name"].strip().lower() == needle.lower()
            ]
            matches.sort(key=lambda b: (b["batch_name"].strip() == needle), reverse=True)
            return matches[:2]

        if "FROM batches" in query:
            return sorted(self.batches, key=batch_sort_key)

        raise NotImplementedError(f"Unexpected fetch query: {query}")

    async def fetchrow(self, query: str, *args):
        if "FROM users" in query and "WHERE id = $1" in query:
            target = str(args[0])
            for u in self.users.values():
                if str(u["id"]) == target:
                    return u
            return None

        if "FROM institution_settings" in query:
            return self.settings

        if "INSERT INTO institution_settings" in query:
            inst_name, lat, lng, radius, opening_time, tz = args
            now = datetime.now(timezone.utc)
            if self.settings is None:
                self.settings = {
                    "id": uuid4(),
                    "institution_name": inst_name,
                    "latitude": lat,
                    "longitude": lng,
                    "geofence_radius": radius,
                    "opening_time": opening_time,
                    "timezone": tz,
                    "updated_at": now,
                }
            else:
                self.settings.update(
                    {
                        "institution_name": inst_name,
                        "latitude": lat,
                        "longitude": lng,
                        "geofence_radius": radius,
                        "opening_time": opening_time,
                        "timezone": tz,
                        "updated_at": now,
                    }
                )
            return self.settings

        if "FROM batches" in query and "id <> $2" in query:
            needle, exclude_id = args
            for b in self.batches:
                if b["batch_name"].strip().lower() == needle.lower() and b["id"] != exclude_id:
                    return {"id": b["id"]}
            return None

        if "FROM batches" in query and "LOWER(TRIM(batch_name)) = LOWER($1)" in query:
            needle = args[0]
            for b in self.batches:
                if b["batch_name"].strip().lower() == needle.lower():
                    return {"id": b["id"]}
            return None

        if "FROM batches" in query and "WHERE id = $1" in query:
            target: UUID = args[0]
            for b in self.batches:
                if b["id"] == target:
                    return b
            return None

        if "INSERT INTO batches" in query:
            name, desc, is_active = args
            if any(b["batch_name"] == name for b in self.batches):
                return None
            row = {
                "id": uuid4(),
                "batch_name": name,
                "description": desc,
                "is_active": is_active,
                "created_at": datetime.now(timezone.utc),
            }
            self.batches.append(row)
            return row

        if "UPDATE batches" in query:
            batch_id, name, desc, is_active = args
            for b in self.batches:
                if b["id"] == batch_id:
                    b["batch_name"] = name
                    b["description"] = desc
                    b["is_active"] = is_active
                    return b
            return None

        if "INSERT INTO users" in query:
            email, pw_hash = args
            if email in self.users:
                return None
            row = {
                "id": uuid4(),
                "email": email,
                "password_hash": pw_hash,
                "role": "STUDENT",
                "is_active": True,
            }
            self.users[email] = row
            return row

        if "INSERT INTO students" in query:
            user_id, batch_id, roll_number, full_name, phone = args
            if any(s["roll_number"] == roll_number for s in self.students.values()):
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
            return row

        raise NotImplementedError(f"Unexpected fetchrow query: {query}")


class TestPhase2(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Phase2FakeConnection()
        self.admin = self.db.seed_user("admin@inst.edu", "AdminPass123", role="ADMIN")
        self.student = self.db.seed_user("stud@inst.edu", "StudPass123", role="STUDENT")
        self.admin_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.admin['id']), 'ADMIN')}"
        }
        self.student_headers = {
            "Authorization": f"Bearer {create_access_token(str(self.student['id']), 'STUDENT')}"
        }

        async def override_get_db():
            yield self.db

        main_app.dependency_overrides[get_db] = override_get_db

    def tearDown(self):
        main_app.dependency_overrides.clear()

    async def test_settings_rbac_and_upsert(self):
        # Unauthenticated & student blocked
        self.assertEqual((await asgi_request(main_app, "GET", "/api/settings"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/settings", headers=self.student_headers))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "PUT", "/api/settings", json_body={}, headers=self.student_headers))[0],
            403,
        )

        # Not yet configured -> 404
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/settings", headers=self.admin_headers))[0],
            404,
        )

        # Create singleton settings
        status_put1, created = await asgi_request(
            main_app,
            "PUT",
            "/api/settings",
            headers=self.admin_headers,
            json_body={
                "institution_name": "  ABC Institute  ",
                "latitude": 17.385,
                "longitude": 78.4867,
                "geofence_radius": 75,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(status_put1, 200, created)
        self.assertEqual(created["institution_name"], "ABC Institute")
        self.assertEqual(created["geofence_radius"], 75)
        self.assertEqual(created["opening_time"], "09:00:00")
        self.assertEqual(created["timezone"], "Asia/Kolkata")
        first_id = created["id"]

        # Update updates the SAME singleton row
        status_put2, updated = await asgi_request(
            main_app,
            "PUT",
            "/api/settings",
            headers=self.admin_headers,
            json_body={
                "institution_name": "ABC Institute Main Campus",
                "latitude": 17.3851,
                "longitude": 78.4868,
                "geofence_radius": 100,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(status_put2, 200, updated)
        self.assertEqual(updated["id"], first_id)
        self.assertEqual(updated["geofence_radius"], 100)

        # Read returns updated row
        status_get, fetched = await asgi_request(
            main_app, "GET", "/api/settings", headers=self.admin_headers
        )
        self.assertEqual(status_get, 200)
        self.assertEqual(fetched["institution_name"], "ABC Institute Main Campus")

    async def test_settings_validation(self):
        bad_payloads = [
            {
                "institution_name": "   ",
                "latitude": 17.0,
                "longitude": 78.0,
                "geofence_radius": 50,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
            {
                "institution_name": "Inst",
                "latitude": 95.0,
                "longitude": 78.0,
                "geofence_radius": 50,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
            {
                "institution_name": "Inst",
                "latitude": 17.0,
                "longitude": 78.0,
                "geofence_radius": 0,
                "opening_time": "09:00:00",
                "timezone": "Asia/Kolkata",
            },
            {
                "institution_name": "Inst",
                "latitude": 17.0,
                "longitude": 78.0,
                "geofence_radius": 50,
                "opening_time": "09:00:00",
                "timezone": "Invalid/Timezone",
            },
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                st, _ = await asgi_request(
                    main_app, "PUT", "/api/settings", headers=self.admin_headers, json_body=payload
                )
                self.assertEqual(st, 422)

    async def test_batch_admin_crud_and_numeric_order(self):
        # RBAC on admin endpoints
        self.assertEqual((await asgi_request(main_app, "GET", "/api/batches/all"))[0], 401)
        self.assertEqual(
            (await asgi_request(main_app, "GET", "/api/batches/all", headers=self.student_headers))[0],
            403,
        )
        self.assertEqual(
            (await asgi_request(main_app, "POST", "/api/batches", headers=self.student_headers, json_body={"batch_name": "1"}))[0],
            403,
        )

        # Create batches using int and str values ("10", 2, "1")
        st1, b10 = await asgi_request(
            main_app,
            "POST",
            "/api/batches",
            headers=self.admin_headers,
            json_body={"batch_name": "10", "description": "Oct cohort"},
        )
        st2, b2 = await asgi_request(
            main_app,
            "POST",
            "/api/batches",
            headers=self.admin_headers,
            json_body={"batch_name": 2, "description": "Feb cohort"},
        )
        st3, b1 = await asgi_request(
            main_app,
            "POST",
            "/api/batches",
            headers=self.admin_headers,
            json_body={"batch_name": " 1 ", "description": "  Jan cohort  "},
        )
        self.assertEqual((st1, st2, st3), (201, 201, 201))
        self.assertEqual(b2["batch_name"], "2")
        self.assertEqual(b1["batch_name"], "1")
        self.assertEqual(b1["description"], "Jan cohort")

        # Duplicate returns 409
        dup_st, _ = await asgi_request(
            main_app,
            "POST",
            "/api/batches",
            headers=self.admin_headers,
            json_body={"batch_name": "1"},
        )
        self.assertEqual(dup_st, 409)

        # Public GET /api/batches sorts numerically: "1", "2", "10"
        pub_st, pub_data = await asgi_request(main_app, "GET", "/api/batches")
        self.assertEqual(pub_st, 200)
        self.assertEqual([b["batch_name"] for b in pub_data], ["1", "2", "10"])

        # Empty PATCH -> 400; null batch_name -> 422
        empty_st, _ = await asgi_request(
            main_app, "PATCH", f"/api/batches/{b1['id']}", headers=self.admin_headers, json_body={}
        )
        self.assertEqual(empty_st, 400)
        null_name_st, _ = await asgi_request(
            main_app,
            "PATCH",
            f"/api/batches/{b1['id']}",
            headers=self.admin_headers,
            json_body={"batch_name": None},
        )
        self.assertEqual(null_name_st, 422)

        # Rename conflict -> 409
        conflict_st, _ = await asgi_request(
            main_app,
            "PATCH",
            f"/api/batches/{b1['id']}",
            headers=self.admin_headers,
            json_body={"batch_name": "2"},
        )
        self.assertEqual(conflict_st, 409)

        # Deactivate batch 2 and clear description of batch 1
        deact_st, deact = await asgi_request(
            main_app,
            "PATCH",
            f"/api/batches/{b2['id']}",
            headers=self.admin_headers,
            json_body={"is_active": False},
        )
        self.assertEqual(deact_st, 200)
        self.assertFalse(deact["is_active"])

        clr_st, cleared = await asgi_request(
            main_app,
            "PATCH",
            f"/api/batches/{b1['id']}",
            headers=self.admin_headers,
            json_body={"description": None},
        )
        self.assertEqual(clr_st, 200)
        self.assertIsNone(cleared["description"])

        # Public GET excludes deactivated batch 2; admin GET /all includes it
        _, pub_after = await asgi_request(main_app, "GET", "/api/batches")
        self.assertEqual([b["batch_name"] for b in pub_after], ["1", "10"])

        _, all_after = await asgi_request(
            main_app, "GET", "/api/batches/all", headers=self.admin_headers
        )
        self.assertEqual([b["batch_name"] for b in all_after], ["1", "2", "10"])

        # Get single batch & 404 on unknown
        one_st, one = await asgi_request(
            main_app, "GET", f"/api/batches/{b2['id']}", headers=self.admin_headers
        )
        self.assertEqual(one_st, 200)
        self.assertEqual(one["id"], b2["id"])

        miss_st, _ = await asgi_request(
            main_app, "GET", f"/api/batches/{uuid4()}", headers=self.admin_headers
        )
        self.assertEqual(miss_st, 404)

    async def test_register_accepts_integer_batch_number_option_a(self):
        batch = self.db.seed_batch("1", description="Joined Jan 2026", is_active=True)

        # Student sends integer 1
        st, data = await asgi_request(
            main_app,
            "POST",
            "/api/auth/register",
            json_body={
                "email": "new@inst.edu",
                "password": "StrongPassword123",
                "full_name": "New Student",
                "roll_number": "R-001",
                "batch_number": 1,
            },
        )
        self.assertEqual(st, 201, data)
        self.assertEqual(data["batch_name"], "1")
        self.assertEqual(data["batch_id"], str(batch["id"]))

        # Invalid batch numbers (0, -2, bool) rejected with 422
        for bad in (0, -2, True, False, "   "):
            with self.subTest(batch_number=bad):
                bad_st, _ = await asgi_request(
                    main_app,
                    "POST",
                    "/api/auth/register",
                    json_body={
                        "email": "bad@inst.edu",
                        "password": "StrongPassword123",
                        "full_name": "Bad",
                        "roll_number": "R-999",
                        "batch_number": bad,
                    },
                )
                self.assertEqual(bad_st, 422)


if __name__ == "__main__":
    unittest.main()
