# Project Progress — QR-Based Geo-Fenced Student Attendance Management System

This file tracks the **original mandatory project roadmap (Tasks 7–22)**. Implementation phases are used strictly to deliver these tasks in a clean, testable sequence. A task is marked **Completed** only after implementation **and** passing tests.

## Original Roadmap Status (Tasks 7–22)

| # | Original Task | Mapped Phase | Status | Notes |
|---|---|---|---|---|
| 7 | Verify foreign keys, constraints and indexes | Phase 5 | Completed | Formal read-only `information_schema` / `pg_constraint` / `pg_indexes` audit on live Supabase confirmed 100% match with `backend/schema.sql` (7 tables, all columns, types, nullability, defaults, PKs, FKs, CHECKs, UNIQUEs, and 5 custom indexes; 0 triggers). Zero schema drift. |
| 8 | Database CRUD and functional testing | Phases 2–4 | Completed | All 7 tables (`users`, `batches`, `students`, `institution_settings`, `attendance_sessions`, `qr_tokens`, `attendance`) CRUD- and constraint-tested via rolled-back live Supabase checks. |
| 9 | Authentication and JWT implementation | Pre-existing + Phase 1 | Completed | Register (atomic `users` + `students`), login, `/api/auth/me`, HS256 JWT generation & verification. Tested via unit/ASGI tests and live rolled-back Supabase checks. |
| 10 | Password hashing and security | Pre-existing + Phase 1 | Completed | Argon2 via `pwdlib`, secrets loaded from `.env`, `.venv/` gitignored, hardcoded `'STUDENT'` role on registration, whitespace/input validation. *(QR SHA-256 token hashing tracked under Task 14.)* |
| 11 | ADMIN/STUDENT role authorization | Phase 1 | Completed | `require_role()`, `require_admin`, and `require_student` in `backend/app/core/dependencies.py`; verified `401`/`403`/`200` across routes. |
| 12 | Student and batch management APIs | Phases 2 & 3 | Completed | Public `GET /api/batches`, admin batch CRUD (`/api/batches/all`, `/{id}`, `POST`, `PATCH`), Option A `batch_number`→`batch_name` mapping, `GET /api/students/me`, and admin student list/filter/view/update + `users.is_active` sync. Passed unit/ASGI tests and live rolled-back Supabase checks. |
| 13 | Daily attendance session management | Phase 3 | Completed | `POST /api/sessions`, `GET /api/sessions/today`, `GET /api/sessions`, `GET /api/sessions/{id}`, and `POST /api/sessions/{id}/close` (with atomic QR token revocation). Passed unit/ASGI tests and live rolled-back Supabase checks. |
| 14 | Dynamic QR generation | Phase 4 | Completed | 30s lifetime (`QR_TOKEN_EXPIRE_SECONDS = 30`), CSPRNG token returned only on generation, SHA-256 hash stored in `qr_tokens` using server `NOW()`, previous active token revoked on rotation; `GET /qr/status` & `POST /qr/revoke`. Passed unit/ASGI and live Supabase checks. |
| 15 | QR token validation | Phase 4 | Completed | Hash lookup with `FOR SHARE OF s`, checks session `ACTIVE`, non-revoked, non-expired (DB server clock), and today's local date (`Asia/Kolkata`). Passed unit/ASGI and live Supabase checks. |
| 16 | Geofence validation | Phase 4 | Completed | Haversine distance (`backend/app/utils/geofence.py`) with clamping, finiteness/bounds validation, inclusive radius check against `institution_settings`. Passed unit/ASGI and live Supabase checks. |
| 17 | ON_TIME/LATE calculation | Phases 1 & 4 | Completed | Server-side PostgreSQL `NOW()` converted to `Asia/Kolkata`: before `9:00 AM` and `9:00:00–9:30:59 AM` → `ON_TIME`; `9:31:00 AM+` → `LATE`; spoofed client timestamps ignored. Passed unit/ASGI and live Supabase checks. |
| 18 | Attendance marking API | Phase 4 | Completed | `POST /api/attendance/mark` (`STUDENT` only, atomic validation + insert) and `GET /api/attendance/me` (history with date filters). Passed unit/ASGI and live Supabase checks. |
| 19 | Duplicate attendance prevention testing | Phase 4 | Completed | DB `UNIQUE (student_id, session_id)` + `ON CONFLICT DO NOTHING` → `409 Conflict`. Tested same-token, rotated-token, and concurrent `asyncio.gather` double-submit locally plus same/rotated token on live Supabase. |
| 20 | Attendance reports and absentee identification | Phase 5 | Completed | `ADMIN`-only `/api/reports/sessions/{id}/summary`, `/absentees`, `/attendance`, `/api/reports/students/{id}`, and `/api/reports/batches/{id}` with active-only absentee logic, percentage math, date-range & batch filter validation. Passed unit/E2E and live Supabase checks. |
| 21 | Backend integration testing | Phase 5 | Completed | Full end-to-end lifecycle tests (settings → batches → registration → deactivation → session → QR rotate/expire/revoke → geofence → ON_TIME/LATE → duplicate prevention → session close → reports & absentees) passed locally (`32/32 OK`) and on live Supabase with verified transaction rollback. |
| 22 | Backend deployment | Phase 6 (planned) | Pending | CORS, production config, `/health`, deployment setup, smoke tests on deployed URL. |

## Supporting Deliverables Completed Alongside Roadmap

- **Institution Settings Module (Phase 2):** `GET /api/settings`, `PUT /api/settings` (`ADMIN` only, singleton row upsert, coordinate/radius/timezone validation) — unit tested and verified on live Supabase inside a rolled-back transaction.
- **Housekeeping (Phase 1):** `.gitignore` (`.venv/`), `.env.example` placeholder, `schema.sql` line 1 comment fix, `test_db_connection.py` `db_pool` fix, config constants (`DEFAULT_TIMEZONE`, `LATE_GRACE_MINUTES = 30`, `QR_TOKEN_EXPIRE_SECONDS = 30`).

## Phase History

- **Phase 1:** Housekeeping, RBAC (Task 11), transactional student registration (Tasks 9–10), public `GET /api/batches`, attendance timing helper (Task 17 partial).
- **Phase 2:** Option A batch number mapping, Institution Settings module, Admin batch management APIs (Task 12 partial). Verified on live Supabase (rolled-back tx).
- **Phase 3:** Students module (completes Task 12) and Attendance Sessions module (completes Task 13). Passed `26/26` unit/ASGI tests and live Supabase rolled-back checks.
- **Phase 4:** Dynamic QR generation/rotation/revocation (Task 14), QR validation (Task 15), Haversine geofence validation (Task 16), server-time `ON_TIME`/`LATE` integration (Task 17), Attendance marking & history APIs (Task 18), and duplicate prevention testing (Task 19). Also completes Task 8 (all 7 tables CRUD-tested on live Supabase). Passed `31/31` unit/ASGI tests and live Supabase rolled-back checks.
- **Phase 5:** Formal read-only live Supabase metadata audit (Task 7), Attendance Reports & Absentee Identification module (Task 20), and full end-to-end integration tests locally & on live Supabase with verified rollback (Task 21). Passed `32/32` local tests and live Supabase checks. **Only Task 22 (Backend deployment) remains.**
