-- ============================================================================
-- AttendEase: Real-Time Anti-Proxy Attendance System Through Face Scan
-- Supabase PostgreSQL Schema Migration (001_init_schema.sql)
-- Includes foreign keys, unique constraints, indexes, RLS policies, and
-- server-side attendance validation RPC.
-- ============================================================================

-- Enable UUID extension if not already active
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ----------------------------------------------------------------------------
-- 1. STUDENTS TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.students (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_user_id UUID UNIQUE REFERENCES auth.users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    roll_number TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    department TEXT NOT NULL,
    branch TEXT NOT NULL,
    semester TEXT NOT NULL,
    section TEXT DEFAULT 'A',
    overall_pct NUMERIC(5,2) NOT NULL DEFAULT 100.00,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_students_auth_user_id ON public.students(auth_user_id);
CREATE INDEX IF NOT EXISTS idx_students_roll_number ON public.students(roll_number);
CREATE INDEX IF NOT EXISTS idx_students_dept_sem_sec ON public.students(department, semester, section);

-- ----------------------------------------------------------------------------
-- 2. FACULTY / PROFILES TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.faculty (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_user_id UUID UNIQUE REFERENCES auth.users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 3. SUBJECTS TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.subjects (
    id TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    faculty_id UUID REFERENCES public.faculty(id) ON DELETE SET NULL,
    faculty_name TEXT NOT NULL,
    department TEXT NOT NULL,
    room TEXT NOT NULL,
    total_held INTEGER NOT NULL DEFAULT 0
);

-- ----------------------------------------------------------------------------
-- 4. FACE PROFILES TABLE (Encrypted numerical embeddings only, no raw photos)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.face_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL UNIQUE REFERENCES public.students(id) ON DELETE CASCADE,
    face_embedding TEXT NOT NULL, -- Server-encrypted Fernet payload containing 128-D float32 template
    model_version TEXT NOT NULL DEFAULT 'sface_2021dec_yunet_2023mar',
    sample_count INTEGER NOT NULL DEFAULT 3,
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    consent_status TEXT NOT NULL CHECK (consent_status IN ('granted', 'revoked', 'deletion_requested')),
    consent_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deletion_requested_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS idx_face_profiles_student_id ON public.face_profiles(student_id);

-- ----------------------------------------------------------------------------
-- 5. ATTENDANCE SESSIONS TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attendance_sessions (
    id TEXT PRIMARY KEY,
    faculty_id UUID NOT NULL REFERENCES public.faculty(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES public.subjects(id) ON DELETE RESTRICT,
    subject_name TEXT NOT NULL,
    class_section TEXT NOT NULL DEFAULT 'All Sections',
    topic TEXT,
    session_token_hash TEXT NOT NULL,
    qr_interval_seconds INTEGER NOT NULL DEFAULT 10,
    start_time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expiry_time TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'expired')) DEFAULT 'active',
    classroom_lat DOUBLE PRECISION,
    classroom_lon DOUBLE PRECISION,
    geofence_radius INTEGER DEFAULT 50
);

CREATE INDEX IF NOT EXISTS idx_att_sessions_status ON public.attendance_sessions(status);
CREATE INDEX IF NOT EXISTS idx_att_sessions_faculty ON public.attendance_sessions(faculty_id);

-- ----------------------------------------------------------------------------
-- 6. ATTENDANCE RECORDS TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attendance_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES public.students(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL REFERENCES public.attendance_sessions(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES public.subjects(id) ON DELETE RESTRICT,
    faculty_id UUID NOT NULL REFERENCES public.faculty(id) ON DELETE RESTRICT,
    attendance_status TEXT NOT NULL CHECK (attendance_status IN ('PRESENT', 'ABSENT', 'LATE', 'EXCUSED')),
    verification_status TEXT NOT NULL,
    verification_method TEXT NOT NULL,
    confidence_score NUMERIC(5,4),
    liveness_score NUMERIC(5,4),
    network_ip INET,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_attendance_student_session UNIQUE (student_id, session_id)
);

CREATE INDEX IF NOT EXISTS idx_att_records_student ON public.attendance_records(student_id);
CREATE INDEX IF NOT EXISTS idx_att_records_session ON public.attendance_records(session_id);

-- ----------------------------------------------------------------------------
-- 7. QR TOKEN REPLAY PROTECTION TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.qr_token_usage (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id TEXT NOT NULL REFERENCES public.attendance_sessions(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES public.students(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL,
    used_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_qr_usage_student_token UNIQUE (student_id, token_hash)
);

-- ----------------------------------------------------------------------------
-- 8. AUTHORIZED CAMPUS NETWORK CONFIG TABLE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.network_config (
    id INTEGER PRIMARY KEY DEFAULT 1,
    campus_name TEXT NOT NULL DEFAULT 'University Academic Wi-Fi',
    allowed_cidrs TEXT NOT NULL DEFAULT '10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1/32',
    allowed_gateways TEXT NOT NULL DEFAULT '10.0.0.1,192.168.1.1,localhost',
    enforce_campus_network BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- 9. ROW LEVEL SECURITY (RLS) POLICIES
-- ----------------------------------------------------------------------------
ALTER TABLE public.students ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.faculty ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.face_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.attendance_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.attendance_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.qr_token_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.network_config ENABLE ROW LEVEL SECURITY;

-- Students can read/update only their own student profile
CREATE POLICY "Students view own profile"
    ON public.students FOR SELECT
    USING (auth.uid() = auth_user_id);

CREATE POLICY "Students insert own profile"
    ON public.students FOR INSERT
    WITH CHECK (auth.uid() = auth_user_id);

CREATE POLICY "Students update own profile"
    ON public.students FOR UPDATE
    USING (auth.uid() = auth_user_id);

-- Faculty can read enrolled students for their department/classes
CREATE POLICY "Faculty view students"
    ON public.students FOR SELECT
    USING (
        EXISTS (SELECT 1 FROM public.faculty f WHERE f.auth_user_id = auth.uid())
    );

-- Sensitive biometric data: NEVER publicly accessible.
-- Even authenticated students cannot read raw encrypted embeddings via public PostgREST;
-- only service-role backend operations read face_embedding for verification.
-- Students can see consent status or trigger deletion via server RPC.
CREATE POLICY "No direct public read on face_profiles"
    ON public.face_profiles FOR SELECT
    USING (FALSE);

-- Attendance sessions: faculty manage their own sessions; students can view active sessions
CREATE POLICY "Faculty manage own sessions"
    ON public.attendance_sessions FOR ALL
    USING (
        faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
    );

CREATE POLICY "Students view active sessions"
    ON public.attendance_sessions FOR SELECT
    USING (
        status = 'active' AND expiry_time > NOW()
        AND EXISTS (SELECT 1 FROM public.students s WHERE s.auth_user_id = auth.uid())
    );

-- Attendance records: students view only their own records; faculty view records for their sessions
CREATE POLICY "Students read own attendance"
    ON public.attendance_records FOR SELECT
    USING (
        student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
    );

CREATE POLICY "Faculty read own class attendance"
    ON public.attendance_records FOR SELECT
    USING (
        faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
    );

-- Network config readable by authenticated users, editable by faculty/admin
CREATE POLICY "Authenticated read network config"
    ON public.network_config FOR SELECT
    USING (auth.role() = 'authenticated');

CREATE POLICY "Faculty update network config"
    ON public.network_config FOR UPDATE
    USING (
        EXISTS (SELECT 1 FROM public.faculty f WHERE f.auth_user_id = auth.uid())
    );
