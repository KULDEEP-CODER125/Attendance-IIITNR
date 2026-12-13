-- AttendEase demo Admin capability.
--
-- This does not create a Supabase Auth user, grant service-role access, or alter
-- existing RLS policies. It exposes only two narrowly scoped operations and
-- requires a high-entropy key verified against a hash stored in a private,
-- RLS-protected schema. Configure the same key as
-- ATTENDEASE_DEMO_ADMIN_KEY in Streamlit Cloud, then provision its SHA-256 hash
-- using the instructions in SETUP.md.

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated;

CREATE TABLE IF NOT EXISTS private.attendease_demo_admin_config (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    key_sha256 TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE private.attendease_demo_admin_config ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE private.attendease_demo_admin_config FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.demo_admin_faculty_directory(p_demo_key TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, private, extensions, pg_temp
AS $$
DECLARE
    v_result JSONB;
BEGIN
    IF p_demo_key IS NULL OR NOT EXISTS (
        SELECT 1
        FROM private.attendease_demo_admin_config c
        WHERE c.singleton = TRUE
          AND c.key_sha256 = encode(digest(p_demo_key, 'sha256'), 'hex')
    ) THEN
        RAISE EXCEPTION 'Unauthorized demo Admin capability.';
    END IF;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'id', f.id,
                'auth_user_id', f.auth_user_id,
                'full_name', f.full_name,
                'employee_id', f.employee_id,
                'email', f.email,
                'phone', f.phone,
                'department', f.department,
                'approval_status', f.approval_status,
                'created_at', f.created_at,
                'assignments', COALESCE((
                    SELECT jsonb_agg(jsonb_build_object(
                        'id', fs.id,
                        'faculty_id', fs.faculty_id,
                        'subject_id', fs.subject_id,
                        'academic_class_id', fs.academic_class_id,
                        'section', fs.section,
                        'approval_status', fs.approval_status,
                        'created_at', fs.created_at,
                        'subject_code', COALESCE(s.subject_code, s.code),
                        'subject_name', COALESCE(s.subject_name, s.name),
                        'academic_year', ac.academic_year,
                        'branch', ac.branch,
                        'semester', ac.semester
                    ) ORDER BY ac.academic_year, ac.branch, ac.semester)
                    FROM public.faculty_subjects fs
                    LEFT JOIN public.subjects s ON s.id = fs.subject_id
                    LEFT JOIN public.academic_classes ac ON ac.id = fs.academic_class_id
                    WHERE fs.faculty_id = f.id
                ), '[]'::jsonb)
            ) ORDER BY f.created_at DESC
        ),
        '[]'::jsonb
    ) INTO v_result
    FROM public.faculty f;

    RETURN v_result;
END;
$$;

CREATE OR REPLACE FUNCTION public.demo_admin_set_faculty_status(
    p_demo_key TEXT,
    p_faculty_id UUID,
    p_status TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, private, extensions, pg_temp
AS $$
DECLARE
    v_id UUID;
    v_status TEXT;
BEGIN
    IF p_demo_key IS NULL OR NOT EXISTS (
        SELECT 1
        FROM private.attendease_demo_admin_config c
        WHERE c.singleton = TRUE
          AND c.key_sha256 = encode(digest(p_demo_key, 'sha256'), 'hex')
    ) THEN
        RAISE EXCEPTION 'Unauthorized demo Admin capability.';
    END IF;

    v_status := upper(trim(COALESCE(p_status, '')));
    IF v_status NOT IN ('APPROVED', 'REJECTED', 'PENDING') THEN
        RAISE EXCEPTION 'Invalid faculty approval status.';
    END IF;

    UPDATE public.faculty
    SET approval_status = v_status
    WHERE id = p_faculty_id
    RETURNING id, approval_status INTO v_id, v_status;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Faculty record not found.';
    END IF;

    RETURN jsonb_build_object('id', v_id, 'approval_status', v_status);
END;
$$;

CREATE OR REPLACE FUNCTION public.demo_admin_set_assignment_status(
    p_demo_key TEXT,
    p_assignment_id UUID,
    p_status TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public, private, extensions, pg_temp
AS $$
DECLARE
    v_id UUID;
    v_status TEXT;
BEGIN
    IF p_demo_key IS NULL OR NOT EXISTS (
        SELECT 1
        FROM private.attendease_demo_admin_config c
        WHERE c.singleton = TRUE
          AND c.key_sha256 = encode(digest(p_demo_key, 'sha256'), 'hex')
    ) THEN
        RAISE EXCEPTION 'Unauthorized demo Admin capability.';
    END IF;

    v_status := upper(trim(COALESCE(p_status, '')));
    IF v_status NOT IN ('APPROVED', 'REJECTED', 'PENDING') THEN
        RAISE EXCEPTION 'Invalid assignment approval status.';
    END IF;

    UPDATE public.faculty_subjects
    SET approval_status = v_status
    WHERE id = p_assignment_id
    RETURNING id, approval_status INTO v_id, v_status;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Teaching assignment not found.';
    END IF;

    RETURN jsonb_build_object('id', v_id, 'approval_status', v_status);
END;
$$;

REVOKE ALL ON FUNCTION public.demo_admin_faculty_directory(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.demo_admin_set_faculty_status(TEXT, UUID, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.demo_admin_set_assignment_status(TEXT, UUID, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.demo_admin_faculty_directory(TEXT) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION public.demo_admin_set_faculty_status(TEXT, UUID, TEXT) TO anon, authenticated;
GRANT EXECUTE ON FUNCTION public.demo_admin_set_assignment_status(TEXT, UUID, TEXT) TO anon, authenticated;
