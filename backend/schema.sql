-- QR-Based Geo-Fenced Student Attendance Management System
-- =========================================================
-- QR-BASED ATTENDANCE MANAGEMENT SYSTEM
-- =========================================================

BEGIN;


-- =========================================================
-- 1. USERS - Login credentials and account roles
-- =========================================================

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    email VARCHAR(255) NOT NULL UNIQUE
        CHECK (
            email = LOWER(TRIM(email))
            AND LENGTH(TRIM(email)) > 0
        ),

    password_hash TEXT NOT NULL
        CHECK (LENGTH(password_hash) > 0),

    role VARCHAR(20) NOT NULL
        CHECK (role IN ('ADMIN', 'STUDENT')),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- =========================================================
-- 2. BATCHES - Institution student batches
-- =========================================================

CREATE TABLE batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    batch_name VARCHAR(100) NOT NULL UNIQUE
        CHECK (LENGTH(TRIM(batch_name)) > 0),

    description TEXT,

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ===================================================================
-- 3. STUDENTS - Student profiles linked to login accounts and batches
-- ===================================================================

CREATE TABLE students (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id UUID NOT NULL UNIQUE
        REFERENCES users(id),

    batch_id UUID NOT NULL
        REFERENCES batches(id),

    roll_number VARCHAR(50) NOT NULL UNIQUE
        CHECK (LENGTH(TRIM(roll_number)) > 0),

    full_name VARCHAR(150) NOT NULL
        CHECK (LENGTH(TRIM(full_name)) > 0),

    phone VARCHAR(20),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- =============================================================================
-- 4. INSTITUTION SETTINGS - Institution location, geofence and opening time
-- Only one settings record is permitted
-- =============================================================================

CREATE TABLE institution_settings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    singleton_key BOOLEAN NOT NULL DEFAULT TRUE UNIQUE
        CHECK (singleton_key = TRUE),

    institution_name VARCHAR(200) NOT NULL
        CHECK (LENGTH(TRIM(institution_name)) > 0),

    latitude DOUBLE PRECISION NOT NULL
        CHECK (latitude BETWEEN -90 AND 90),

    longitude DOUBLE PRECISION NOT NULL
        CHECK (longitude BETWEEN -180 AND 180),

    geofence_radius INTEGER NOT NULL DEFAULT 50
        CHECK (geofence_radius > 0),

    opening_time TIME NOT NULL,

    timezone VARCHAR(50) NOT NULL
        DEFAULT 'Asia/Kolkata',

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ==========================================================================
-- 5. ATTENDANCE SESSIONS - One institution-wide session per attendance date
-- ==========================================================================

CREATE TABLE attendance_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    session_date DATE NOT NULL UNIQUE,

    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE'
        CHECK (status IN ('ACTIVE', 'CLOSED')),

    created_by UUID NOT NULL
        REFERENCES users(id),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    closed_at TIMESTAMPTZ,

    CONSTRAINT valid_session_closure CHECK (
        (status = 'ACTIVE' AND closed_at IS NULL)
        OR
        (status = 'CLOSED' AND closed_at IS NOT NULL)
    ),

    CONSTRAINT valid_closing_time CHECK (
        closed_at IS NULL OR closed_at >= created_at
    )
);


-- =========================================================
-- 6. QR TOKENS - Stores SHA-256 hashes of dynamic QR tokens
-- One token can be used by multiple students
-- =========================================================

CREATE TABLE qr_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    session_id UUID NOT NULL
        REFERENCES attendance_sessions(id),

    token_hash VARCHAR(64) NOT NULL UNIQUE
        CHECK (
            token_hash ~ '^[0-9a-f]{64}$'
        ),

    expires_at TIMESTAMPTZ NOT NULL,

    revoked_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT valid_token_expiry CHECK (
        expires_at > created_at
    ),

    CONSTRAINT valid_revocation_time CHECK (
        revoked_at IS NULL OR revoked_at >= created_at
    )
);


-- =========================================================
-- 7. ATTENDANCE - Actual student attendance records
-- One record per student per session
-- =========================================================

CREATE TABLE attendance (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    student_id UUID NOT NULL
        REFERENCES students(id),

    session_id UUID NOT NULL
        REFERENCES attendance_sessions(id),

    marked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    latitude DOUBLE PRECISION NOT NULL
        CHECK (latitude BETWEEN -90 AND 90),

    longitude DOUBLE PRECISION NOT NULL
        CHECK (longitude BETWEEN -180 AND 180),

    distance_metres DOUBLE PRECISION NOT NULL
        CHECK (
            distance_metres >= 0
            AND distance_metres < 'Infinity'::DOUBLE PRECISION
            AND distance_metres <> 'NaN'::DOUBLE PRECISION
        ),

    attendance_status VARCHAR(20) NOT NULL
        CHECK (
            attendance_status IN ('ON_TIME', 'LATE')
        ),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT unique_student_attendance
        UNIQUE (student_id, session_id)
);


-- =================================================================
-- 8. ADDITIONAL INDEXES - Improve common database lookup operations
-- =================================================================

CREATE INDEX idx_students_batch_id
    ON students(batch_id);

CREATE INDEX idx_students_active
    ON students(is_active);

CREATE INDEX idx_users_role
    ON users(role);

CREATE INDEX idx_attendance_session_id
    ON attendance(session_id);

CREATE INDEX idx_qr_tokens_active_lookup
    ON qr_tokens(session_id, expires_at)
    WHERE revoked_at IS NULL;


-- ==================================
-- DATABASE SCHEMA CREATION COMPLETE
-- ==================================

COMMIT;

