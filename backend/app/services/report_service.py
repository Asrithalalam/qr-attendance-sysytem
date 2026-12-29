from datetime import date
from uuid import UUID

from asyncpg import Connection

from app.services.batch_service import (
    AmbiguousBatchError,
    BatchNotFoundError,
    get_batch_by_id,
)
from app.services.session_service import get_session_by_id
from app.services.student_service import get_student_by_id


def _calculate_percentage(present: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((present / total) * 100.0, 2)


async def _find_batch_for_report(db: Connection, batch_number: str) -> dict:
    """Resolve batch by number for reports (allows inactive batches for history)."""
    normalized = batch_number.strip()
    if not normalized:
        raise BatchNotFoundError("Batch number cannot be empty")

    rows = await db.fetch(
        """
        SELECT id, batch_name, description, is_active
        FROM batches
        WHERE LOWER(TRIM(batch_name)) = LOWER($1)
        ORDER BY (TRIM(batch_name) = $1) DESC
        LIMIT 2
        """,
        normalized,
    )
    if not rows:
        raise BatchNotFoundError(f"Batch '{normalized}' not found")
    if len(rows) > 1 and rows[0]["batch_name"].strip() != normalized:
        raise AmbiguousBatchError(
            f"Multiple batches match '{normalized}'; please enter the exact batch name"
        )
    return dict(rows[0])


async def get_session_summary_report(
    db: Connection,
    session_id: UUID,
    batch_number: str | None = None,
) -> dict:
    session = await get_session_by_id(db, session_id)
    batch = None
    if batch_number is not None:
        batch = await _find_batch_for_report(db, batch_number)

    if batch is not None:
        total_active = await db.fetchval(
            """
            SELECT COUNT(*)
            FROM students s
            JOIN users u ON u.id = s.user_id
            WHERE s.batch_id = $1
              AND s.is_active = TRUE
              AND u.is_active = TRUE
            """,
            batch["id"],
        )
        counts = await db.fetchrow(
            """
            SELECT
                COUNT(a.id) AS present_count,
                COUNT(a.id) FILTER (WHERE a.attendance_status = 'ON_TIME') AS on_time_count,
                COUNT(a.id) FILTER (WHERE a.attendance_status = 'LATE') AS late_count,
                COUNT(a.id) FILTER (WHERE s.is_active = TRUE AND u.is_active = TRUE) AS active_present_count
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            JOIN users u ON u.id = s.user_id
            WHERE a.session_id = $1
              AND s.batch_id = $2
            """,
            session_id,
            batch["id"],
        )
    else:
        total_active = await db.fetchval(
            """
            SELECT COUNT(*)
            FROM students s
            JOIN users u ON u.id = s.user_id
            WHERE s.is_active = TRUE
              AND u.is_active = TRUE
            """
        )
        counts = await db.fetchrow(
            """
            SELECT
                COUNT(a.id) AS present_count,
                COUNT(a.id) FILTER (WHERE a.attendance_status = 'ON_TIME') AS on_time_count,
                COUNT(a.id) FILTER (WHERE a.attendance_status = 'LATE') AS late_count,
                COUNT(a.id) FILTER (WHERE s.is_active = TRUE AND u.is_active = TRUE) AS active_present_count
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            JOIN users u ON u.id = s.user_id
            WHERE a.session_id = $1
            """,
            session_id,
        )

    total_active_students = int(total_active or 0)
    present_count = int(counts["present_count"] or 0)
    on_time_count = int(counts["on_time_count"] or 0)
    late_count = int(counts["late_count"] or 0)
    active_present_count = int(counts["active_present_count"] or 0)
    absent_count = max(0, total_active_students - active_present_count)

    return {
        "session_id": session["id"],
        "session_date": session["session_date"],
        "session_status": session["status"],
        "batch_id": batch["id"] if batch else None,
        "batch_name": batch["batch_name"] if batch else None,
        "total_active_students": total_active_students,
        "present_count": present_count,
        "on_time_count": on_time_count,
        "late_count": late_count,
        "absent_count": absent_count,
        "attendance_percentage": _calculate_percentage(
            active_present_count, total_active_students
        ),
    }


async def get_session_absentees(
    db: Connection,
    session_id: UUID,
    batch_number: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    await get_session_by_id(db, session_id)
    conditions = [
        "s.is_active = TRUE",
        "u.is_active = TRUE",
        "a.id IS NULL",
    ]
    params: list = [session_id]

    if batch_number is not None:
        batch = await _find_batch_for_report(db, batch_number)
        params.append(batch["id"])
        conditions.append(f"s.batch_id = ${len(params)}")

    where_clause = " AND ".join(conditions)
    params.append(limit)
    limit_idx = len(params)
    params.append(offset)
    offset_idx = len(params)

    query = f"""
        SELECT
            s.id AS student_id,
            s.user_id,
            s.full_name,
            s.roll_number,
            u.email,
            s.phone,
            s.batch_id,
            b.batch_name
        FROM students s
        JOIN users u ON u.id = s.user_id
        JOIN batches b ON b.id = s.batch_id
        LEFT JOIN attendance a
            ON a.student_id = s.id
           AND a.session_id = $1
        WHERE {where_clause}
        ORDER BY
            CASE WHEN TRIM(b.batch_name) ~ '^[0-9]{{1,18}}$' THEN 0 ELSE 1 END,
            CASE WHEN TRIM(b.batch_name) ~ '^[0-9]{{1,18}}$' THEN TRIM(b.batch_name)::BIGINT ELSE NULL END,
            b.batch_name ASC,
            s.roll_number ASC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
    """

    rows = await db.fetch(query, *params)
    return [dict(row) for row in rows]


async def get_session_attendance_list(
    db: Connection,
    session_id: UUID,
    batch_number: str | None = None,
    attendance_status: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    await get_session_by_id(db, session_id)
    conditions = ["a.session_id = $1"]
    params: list = [session_id]

    if batch_number is not None:
        batch = await _find_batch_for_report(db, batch_number)
        params.append(batch["id"])
        conditions.append(f"s.batch_id = ${len(params)}")

    if attendance_status is not None:
        params.append(attendance_status)
        conditions.append(f"a.attendance_status = ${len(params)}")

    where_clause = " AND ".join(conditions)
    params.append(limit)
    limit_idx = len(params)
    params.append(offset)
    offset_idx = len(params)

    query = f"""
        SELECT
            a.id AS attendance_id,
            s.id AS student_id,
            s.full_name,
            s.roll_number,
            u.email,
            s.batch_id,
            b.batch_name,
            a.marked_at,
            a.distance_metres,
            a.attendance_status
        FROM attendance a
        JOIN students s ON s.id = a.student_id
        JOIN users u ON u.id = s.user_id
        JOIN batches b ON b.id = s.batch_id
        WHERE {where_clause}
        ORDER BY a.marked_at ASC, s.roll_number ASC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
    """

    rows = await db.fetch(query, *params)
    return [dict(row) for row in rows]


def _build_session_date_conditions(
    date_from: date | None,
    date_to: date | None,
    params: list,
    column_prefix: str = "session_date",
) -> list[str]:
    conditions: list[str] = []
    if date_from is not None:
        params.append(date_from)
        conditions.append(f"{column_prefix} >= ${len(params)}")
    if date_to is not None:
        params.append(date_to)
        conditions.append(f"{column_prefix} <= ${len(params)}")
    return conditions


async def get_student_attendance_report(
    db: Connection,
    student_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    student = await get_student_by_id(db, student_id)

    session_params: list = []
    session_conds = _build_session_date_conditions(date_from, date_to, session_params, "session_date")
    session_where = f"WHERE {' AND '.join(session_conds)}" if session_conds else ""
    total_sessions = int(
        (await db.fetchval(f"SELECT COUNT(*) FROM attendance_sessions {session_where}", *session_params)) or 0
    )

    agg_params: list = [student_id]
    agg_conds = ["a.student_id = $1"]
    agg_conds.extend(
        _build_session_date_conditions(date_from, date_to, agg_params, "s.session_date")
    )
    agg_where = " AND ".join(agg_conds)
    counts = await db.fetchrow(
        f"""
        SELECT
            COUNT(a.id) AS present_count,
            COUNT(a.id) FILTER (WHERE a.attendance_status = 'ON_TIME') AS on_time_count,
            COUNT(a.id) FILTER (WHERE a.attendance_status = 'LATE') AS late_count
        FROM attendance a
        JOIN attendance_sessions s ON s.id = a.session_id
        WHERE {agg_where}
        """,
        *agg_params,
    )

    hist_params = list(agg_params)
    hist_params.append(limit)
    limit_idx = len(hist_params)
    hist_params.append(offset)
    offset_idx = len(hist_params)
    records = await db.fetch(
        f"""
        SELECT
            a.id AS attendance_id,
            a.session_id,
            s.session_date,
            a.marked_at,
            a.distance_metres,
            a.attendance_status
        FROM attendance a
        JOIN attendance_sessions s ON s.id = a.session_id
        WHERE {agg_where}
        ORDER BY s.session_date DESC, a.marked_at DESC
        LIMIT ${limit_idx} OFFSET ${offset_idx}
        """,
        *hist_params,
    )

    present_count = int(counts["present_count"] or 0)
    on_time_count = int(counts["on_time_count"] or 0)
    late_count = int(counts["late_count"] or 0)
    absent_count = max(0, total_sessions - present_count)

    return {
        "student_id": student["id"],
        "user_id": student["user_id"],
        "full_name": student["full_name"],
        "roll_number": student["roll_number"],
        "email": student["email"],
        "batch_id": student["batch_id"],
        "batch_name": student["batch_name"],
        "is_active": student["is_active"],
        "date_from": date_from,
        "date_to": date_to,
        "total_sessions": total_sessions,
        "present_count": present_count,
        "on_time_count": on_time_count,
        "late_count": late_count,
        "absent_count": absent_count,
        "attendance_percentage": _calculate_percentage(present_count, total_sessions),
        "records": [dict(r) for r in records],
    }


async def get_batch_attendance_report(
    db: Connection,
    batch_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    batch = await get_batch_by_id(db, batch_id)

    session_params: list = []
    session_conds = _build_session_date_conditions(date_from, date_to, session_params, "session_date")
    session_where = f"WHERE {' AND '.join(session_conds)}" if session_conds else ""
    total_sessions = int(
        (await db.fetchval(f"SELECT COUNT(*) FROM attendance_sessions {session_where}", *session_params)) or 0
    )

    att_params: list = [batch_id]
    att_date_conds = _build_session_date_conditions(date_from, date_to, att_params, "ses.session_date")
    att_extra_filter = f"AND {' AND '.join(att_date_conds)}" if att_date_conds else ""

    rows = await db.fetch(
        f"""
        SELECT
            s.id AS student_id,
            s.full_name,
            s.roll_number,
            u.email,
            (s.is_active AND u.is_active) AS is_active,
            COUNT(a.id) AS present_count,
            COUNT(a.id) FILTER (WHERE a.attendance_status = 'ON_TIME') AS on_time_count,
            COUNT(a.id) FILTER (WHERE a.attendance_status = 'LATE') AS late_count
        FROM students s
        JOIN users u ON u.id = s.user_id
        LEFT JOIN (
            SELECT a.id, a.student_id, a.attendance_status
            FROM attendance a
            JOIN attendance_sessions ses ON ses.id = a.session_id
            WHERE TRUE {att_extra_filter}
        ) a ON a.student_id = s.id
        WHERE s.batch_id = $1
          AND s.is_active = TRUE
          AND u.is_active = TRUE
        GROUP BY s.id, s.full_name, s.roll_number, u.email, s.is_active, u.is_active
        ORDER BY s.roll_number ASC
        """,
        *att_params,
    )

    student_items: list[dict] = []
    total_present = 0
    total_on_time = 0
    total_late = 0

    for row in rows:
        p = int(row["present_count"] or 0)
        ot = int(row["on_time_count"] or 0)
        lt = int(row["late_count"] or 0)
        ab = max(0, total_sessions - p)
        total_present += p
        total_on_time += ot
        total_late += lt
        student_items.append(
            {
                "student_id": row["student_id"],
                "full_name": row["full_name"],
                "roll_number": row["roll_number"],
                "email": row["email"],
                "is_active": row["is_active"],
                "present_count": p,
                "on_time_count": ot,
                "late_count": lt,
                "absent_count": ab,
                "attendance_percentage": _calculate_percentage(p, total_sessions),
            }
        )

    total_active_students = len(student_items)
    total_possible = total_active_students * total_sessions
    total_absent = max(0, total_possible - total_present)

    return {
        "batch_id": batch["id"],
        "batch_name": batch["batch_name"],
        "description": batch["description"],
        "is_active": batch["is_active"],
        "date_from": date_from,
        "date_to": date_to,
        "total_sessions": total_sessions,
        "total_active_students": total_active_students,
        "total_possible_marks": total_possible,
        "present_count": total_present,
        "on_time_count": total_on_time,
        "late_count": total_late,
        "absent_count": total_absent,
        "attendance_percentage": _calculate_percentage(total_present, total_possible),
        "students": student_items,
    }
