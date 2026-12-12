-- ============================================================================
-- AttendEase: Migration 006 - Persistent Authentication, Profile Completion RPCs,
-- Seeded Academic Classes, and Complete RLS Policies
-- Safe & non-destructive: uses IF NOT EXISTS / CREATE OR REPLACE / ON CONFLICT.
-- Does NOT delete existing students, faculty, or attendance records.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. SEED CANONICAL ACADEMIC CLASSES (1st..4th Year x CSE/ECE/DSAI x Sems 1..8)
-- ----------------------------------------------------------------------------
INSERT INTO public.academic_classes (academic_year, branch, semester, section)
VALUES
    ('1st Year', 'CSE', '1', NULL), ('1st Year', 'CSE', '2', NULL),
    ('2nd Year', 'CSE', '3', NULL), ('2nd Year', 'CSE', '4', NULL),
    ('3rd Year', 'CSE', '5', NULL), ('3rd Year', 'CSE', '6', NULL),
    ('4th Year', 'CSE', '7', NULL), ('4th Year', 'CSE', '8', NULL),
    ('1st Year', 'DSAI', '1', NULL), ('1st Year', 'DSAI', '2', NULL),
    ('2nd Year', 'DSAI', '3', NULL), ('2nd Year', 'DSAI', '4', NULL),
    ('3rd Year', 'DSAI', '5', NULL), ('3rd Year', 'DSAI', '6', NULL),
    ('4th Year', 'DSAI', '7', NULL), ('4th Year', 'DSAI', '8', NULL),
    ('1st Year', 'ECE', '1', NULL), ('1st Year', 'ECE', '2', NULL),
    ('2nd Year', 'ECE', '3', NULL), ('2nd Year', 'ECE', '4', NULL),
    ('3rd Year', 'ECE', '5', NULL), ('3rd Year', 'ECE', '6', NULL),
    ('4th Year', 'ECE', '7', NULL), ('4th Year', 'ECE', '8', NULL)
ON CONFLICT (academic_year, branch, semester) DO NOTHING;

-- ----------------------------------------------------------------------------
-- 2. COMPLETE MISSING RLS POLICIES (WITHOUT WEAKENING SECURITY)
-- ----------------------------------------------------------------------------

-- user_roles: previously RLS was enabled with zero policies, blocking reads/inserts
DROP POLICY IF EXISTS "Users view own role" ON public.user_roles;
CREATE POLICY "Users view own role"
    ON public.user_roles FOR SELECT
    USING (auth.uid() = auth_user_id OR public.is_admin());

DROP POLICY IF EXISTS "Admin manage user roles" ON public.user_roles;
CREATE POLICY "Admin manage user roles"
    ON public.user_roles FOR ALL
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

-- student_enrollments: allow authenticated students to insert/update ONLY their own enrollment row
DROP POLICY IF EXISTS "Students insert own enrollment" ON public.student_enrollments;
CREATE POLICY "Students insert own enrollment"
    ON public.student_enrollments FOR INSERT
    WITH CHECK (
        public.is_admin()
        OR student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
    );

DROP POLICY IF EXISTS "Students update own enrollment" ON public.student_enrollments;
CREATE POLICY "Students update own enrollment"
    ON public.student_enrollments FOR UPDATE
    USING (
        public.is_admin()
        OR student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
    )
    WITH CHECK (
        public.is_admin()
        OR student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
    );

-- ----------------------------------------------------------------------------
-- 3. SERVER-SIDE PROFILE COMPLETION & HYDRATION RPCs (SECURITY DEFINER)
-- Handle both active session (auth.uid()) AND initial email-confirm signup
-- (where sign_up returns auth_user_id before email verification grants a JWT)
-- safely without granting direct anon write access or self-admin escalation.
-- ----------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.complete_student_registration(
    p_auth_user_id UUID,
    p_full_name TEXT,
    p_roll_number TEXT,
    p_email TEXT,
    p_phone TEXT,
    p_department TEXT,
    p_branch TEXT,
    p_academic_year TEXT,
    p_semester TEXT,
    p_section TEXT DEFAULT 'A',
    p_curriculum_version TEXT DEFAULT 'IIITNR-BTech-v1',
    p_selected_minor_stream TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth
AS $$
DECLARE
    v_email_clean TEXT := lower(trim(p_email));
    v_roll_clean TEXT := upper(trim(p_roll_number));
    v_branch_clean TEXT := upper(trim(p_branch));
    v_sec_clean TEXT := upper(COALESCE(NULLIF(trim(p_section), ''), 'A'));
    v_student_id UUID;
    v_class_id UUID;
    v_auth_email TEXT;
    v_synced INTEGER := 0;
BEGIN
    IF p_auth_user_id IS NULL THEN
        RAISE EXCEPTION 'Missing auth_user_id.';
    END IF;

    -- Verify either active JWT matches p_auth_user_id OR auth.users has matching user+email (fresh signup with confirm-email enabled)
    IF auth.uid() IS NOT NULL THEN
        IF auth.uid() <> p_auth_user_id AND NOT public.is_admin() THEN
            RAISE EXCEPTION 'Unauthorized: auth_user_id mismatch.';
        END IF;
    ELSE
        SELECT lower(email) INTO v_auth_email FROM auth.users WHERE id = p_auth_user_id;
        IF v_auth_email IS NULL OR v_auth_email <> v_email_clean THEN
            RAISE EXCEPTION 'Unauthorized: invalid signup verification.';
        END IF;
    END IF;

    -- Idempotent check: if this auth_user_id already has a student profile, return it
    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = p_auth_user_id LIMIT 1;
    IF v_student_id IS NOT NULL THEN
        RETURN jsonb_build_object('student_id', v_student_id, 'already_exists', TRUE);
    END IF;

    -- Uniqueness guards
    IF EXISTS (SELECT 1 FROM public.students WHERE lower(email) = v_email_clean) THEN
        RAISE EXCEPTION 'A student profile with this email already exists.';
    END IF;
    IF EXISTS (SELECT 1 FROM public.students WHERE lower(roll_number) = lower(v_roll_clean)) THEN
        RAISE EXCEPTION 'Roll Number % is already registered. Roll numbers must be unique.', v_roll_clean;
    END IF;

    -- Resolve or create academic_class_id
    INSERT INTO public.academic_classes (academic_year, branch, semester, section)
    VALUES (p_academic_year, v_branch_clean, trim(p_semester), NULL)
    ON CONFLICT (academic_year, branch, semester) DO NOTHING;

    SELECT id INTO v_class_id
    FROM public.academic_classes
    WHERE academic_year = p_academic_year AND branch = v_branch_clean AND semester = trim(p_semester)
    LIMIT 1;

    -- Create permanent student profile
    INSERT INTO public.students (
        auth_user_id, full_name, roll_number, email, phone, department,
        branch, academic_year, semester, section, overall_pct,
        curriculum_version, selected_minor_stream
    ) VALUES (
        p_auth_user_id, trim(p_full_name), v_roll_clean, v_email_clean, trim(p_phone),
        trim(p_department), v_branch_clean, p_academic_year, trim(p_semester), v_sec_clean, 0.00,
        COALESCE(NULLIF(trim(p_curriculum_version), ''), 'IIITNR-BTech-v1'),
        NULLIF(trim(COALESCE(p_selected_minor_stream, '')), '')
    )
    RETURNING id INTO v_student_id;

    -- Assign strict student role (never admin)
    INSERT INTO public.user_roles (auth_user_id, role)
    VALUES (p_auth_user_id, 'student')
    ON CONFLICT (auth_user_id) DO NOTHING;

    -- Create enrollment row
    INSERT INTO public.student_enrollments (student_id, academic_class_id, section)
    VALUES (v_student_id, v_class_id, v_sec_clean)
    ON CONFLICT (student_id, academic_class_id) DO UPDATE SET section = EXCLUDED.section;

    -- Auto-sync compulsory curriculum subjects when present in Supabase subjects table
    INSERT INTO public.student_subjects (student_id, subject_id, academic_class_id, approval_status)
    SELECT v_student_id, s.id, COALESCE(s.academic_class_id, v_class_id), 'APPROVED'
    FROM public.subjects s
    WHERE s.branch = v_branch_clean
      AND s.semester = trim(p_semester)
      AND (s.academic_year = p_academic_year OR s.academic_year IS NULL)
      AND COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') = COALESCE(NULLIF(trim(p_curriculum_version), ''), 'IIITNR-BTech-v1')
      AND COALESCE(s.is_active, TRUE) = TRUE
      AND COALESCE(s.is_compulsory, TRUE) = TRUE
    ON CONFLICT (student_id, subject_id, academic_class_id) DO NOTHING;

    GET DIAGNOSTICS v_synced = ROW_COUNT;

    RETURN jsonb_build_object(
        'student_id', v_student_id,
        'academic_class_id', v_class_id,
        'synced_subjects_count', v_synced,
        'already_exists', FALSE
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_faculty_registration(
    p_auth_user_id UUID,
    p_full_name TEXT,
    p_employee_id TEXT,
    p_email TEXT,
    p_phone TEXT,
    p_department TEXT,
    p_assignments JSONB DEFAULT '[]'::jsonb
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth
AS $$
DECLARE
    v_email_clean TEXT := lower(trim(p_email));
    v_emp_clean TEXT := upper(trim(p_employee_id));
    v_faculty_id UUID;
    v_auth_email TEXT;
    v_item JSONB;
    v_class_id UUID;
    v_sub_id TEXT;
    v_sec TEXT;
    v_inserted_assigns INTEGER := 0;
BEGIN
    IF p_auth_user_id IS NULL THEN
        RAISE EXCEPTION 'Missing auth_user_id.';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        IF auth.uid() <> p_auth_user_id AND NOT public.is_admin() THEN
            RAISE EXCEPTION 'Unauthorized: auth_user_id mismatch.';
        END IF;
    ELSE
        SELECT lower(email) INTO v_auth_email FROM auth.users WHERE id = p_auth_user_id;
        IF v_auth_email IS NULL OR v_auth_email <> v_email_clean THEN
            RAISE EXCEPTION 'Unauthorized: invalid signup verification.';
        END IF;
    END IF;

    SELECT id INTO v_faculty_id FROM public.faculty WHERE auth_user_id = p_auth_user_id LIMIT 1;
    IF v_faculty_id IS NOT NULL THEN
        RETURN jsonb_build_object('faculty_id', v_faculty_id, 'already_exists', TRUE, 'approval_status', 'PENDING');
    END IF;

    IF EXISTS (SELECT 1 FROM public.faculty WHERE lower(email) = v_email_clean) THEN
        RAISE EXCEPTION 'A faculty profile with this Email already exists.';
    END IF;
    IF EXISTS (SELECT 1 FROM public.faculty WHERE lower(employee_id) = lower(v_emp_clean)) THEN
        RAISE EXCEPTION 'Employee ID % is already registered.', v_emp_clean;
    END IF;

    INSERT INTO public.faculty (
        auth_user_id, full_name, employee_id, email, phone, department, approval_status
    ) VALUES (
        p_auth_user_id, trim(p_full_name), v_emp_clean, v_email_clean, trim(p_phone), trim(p_department), 'PENDING'
    )
    RETURNING id INTO v_faculty_id;

    INSERT INTO public.user_roles (auth_user_id, role)
    VALUES (p_auth_user_id, 'faculty')
    ON CONFLICT (auth_user_id) DO NOTHING;

    FOR v_item IN SELECT * FROM jsonb_array_elements(COALESCE(p_assignments, '[]'::jsonb))
    LOOP
        v_sub_id := NULLIF(trim(v_item->>'subject_id'), '');
        v_sec := NULLIF(upper(trim(COALESCE(v_item->>'section', ''))), '');

        INSERT INTO public.academic_classes (academic_year, branch, semester, section)
        VALUES (v_item->>'academic_year', upper(trim(v_item->>'branch')), trim(v_item->>'semester'), NULL)
        ON CONFLICT (academic_year, branch, semester) DO NOTHING;

        SELECT id INTO v_class_id
        FROM public.academic_classes
        WHERE academic_year = v_item->>'academic_year'
          AND branch = upper(trim(v_item->>'branch'))
          AND semester = trim(v_item->>'semester')
        LIMIT 1;

        IF v_sub_id IS NOT NULL AND v_class_id IS NOT NULL AND EXISTS (SELECT 1 FROM public.subjects WHERE id = v_sub_id) THEN
            INSERT INTO public.faculty_subjects (faculty_id, subject_id, academic_class_id, section, approval_status)
            VALUES (v_faculty_id, v_sub_id, v_class_id, v_sec, 'PENDING')
            ON CONFLICT DO NOTHING;
            v_inserted_assigns := v_inserted_assigns + 1;
        END IF;
    END LOOP;

    RETURN jsonb_build_object(
        'faculty_id', v_faculty_id,
        'approval_status', 'PENDING',
        'assignments_count', v_inserted_assigns,
        'already_exists', FALSE
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.get_my_auth_profile()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth
AS $$
DECLARE
    v_uid UUID := auth.uid();
    v_role TEXT;
    v_stu RECORD;
    v_fac RECORD;
    v_class_id UUID;
    v_face_enrolled BOOLEAN := FALSE;
    v_assigns JSONB := '[]'::jsonb;
BEGIN
    IF v_uid IS NULL THEN
        RETURN jsonb_build_object('found', FALSE, 'error', 'Not authenticated.');
    END IF;

    SELECT role INTO v_role FROM public.user_roles WHERE auth_user_id = v_uid LIMIT 1;

    SELECT * INTO v_stu FROM public.students WHERE auth_user_id = v_uid LIMIT 1;
    IF FOUND THEN
        SELECT academic_class_id INTO v_class_id
        FROM public.student_enrollments
        WHERE student_id = v_stu.id
        LIMIT 1;

        SELECT EXISTS (
            SELECT 1 FROM public.face_profiles
            WHERE student_id = v_stu.id AND consent_status = 'granted'
        ) INTO v_face_enrolled;

        RETURN jsonb_build_object(
            'found', TRUE,
            'role', 'student',
            'id', v_stu.id,
            'auth_user_id', v_uid,
            'name', v_stu.full_name,
            'full_name', v_stu.full_name,
            'email', v_stu.email,
            'roll_no', v_stu.roll_number,
            'roll_number', v_stu.roll_number,
            'phone', v_stu.phone,
            'department', v_stu.department,
            'branch', v_stu.branch,
            'academic_year', v_stu.academic_year,
            'semester', v_stu.semester,
            'section', v_stu.section,
            'academic_class_id', v_class_id,
            'curriculum_version', COALESCE(v_stu.curriculum_version, 'IIITNR-BTech-v1'),
            'selected_minor_stream', v_stu.selected_minor_stream,
            'face_enrolled', v_face_enrolled
        );
    END IF;

    SELECT * INTO v_fac FROM public.faculty WHERE auth_user_id = v_uid LIMIT 1;
    IF FOUND THEN
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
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
        )), '[]'::jsonb) INTO v_assigns
        FROM public.faculty_subjects fs
        LEFT JOIN public.subjects s ON s.id = fs.subject_id
        LEFT JOIN public.academic_classes ac ON ac.id = fs.academic_class_id
        WHERE fs.faculty_id = v_fac.id;

        RETURN jsonb_build_object(
            'found', TRUE,
            'role', 'faculty',
            'id', v_fac.id,
            'auth_user_id', v_uid,
            'name', v_fac.full_name,
            'full_name', v_fac.full_name,
            'email', v_fac.email,
            'employee_id', v_fac.employee_id,
            'phone', v_fac.phone,
            'department', v_fac.department,
            'approval_status', v_fac.approval_status,
            'assignments', v_assigns
        );
    END IF;

    IF v_role = 'admin' THEN
        RETURN jsonb_build_object(
            'found', TRUE,
            'role', 'admin',
            'id', v_uid,
            'auth_user_id', v_uid,
            'name', 'University Administrator',
            'email', (SELECT email FROM auth.users WHERE id = v_uid)
        );
    END IF;

    RETURN jsonb_build_object('found', FALSE, 'error', 'Profile not found for authenticated user.');
END;
$$;

-- Secure biometric RPCs: keep face_profiles RLS SELECT USING (FALSE) while
-- allowing authenticated students to store/check/revoke ONLY their own face profile.
CREATE OR REPLACE FUNCTION public.upsert_own_face_profile(
    p_face_embedding TEXT,
    p_model_version TEXT DEFAULT 'sface_2021dec_yunet_2023mar',
    p_sample_count INTEGER DEFAULT 3,
    p_consent_granted BOOLEAN DEFAULT FALSE
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_student_id UUID;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required to enroll face biometrics.';
    END IF;
    IF p_consent_granted IS NOT TRUE THEN
        RAISE EXCEPTION 'Explicit biometric consent is required before saving facial templates.';
    END IF;
    IF COALESCE(trim(p_face_embedding), '') = '' THEN
        RAISE EXCEPTION 'Encrypted face template payload cannot be empty.';
    END IF;

    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = auth.uid() LIMIT 1;
    IF v_student_id IS NULL THEN
        RAISE EXCEPTION 'Authenticated student profile not found.';
    END IF;

    INSERT INTO public.face_profiles (
        student_id, face_embedding, model_version, sample_count,
        enrolled_at, consent_status, consent_timestamp, deletion_requested_at
    ) VALUES (
        v_student_id, p_face_embedding, p_model_version, p_sample_count,
        NOW(), 'granted', NOW(), NULL
    )
    ON CONFLICT (student_id) DO UPDATE SET
        face_embedding = EXCLUDED.face_embedding,
        model_version = EXCLUDED.model_version,
        sample_count = EXCLUDED.sample_count,
        enrolled_at = NOW(),
        consent_status = 'granted',
        consent_timestamp = NOW(),
        deletion_requested_at = NULL;

    RETURN TRUE;
END;
$$;

CREATE OR REPLACE FUNCTION public.get_own_face_enrollment_status()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_student_id UUID;
    v_fp RECORD;
BEGIN
    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = auth.uid() LIMIT 1;
    IF v_student_id IS NULL THEN
        RETURN jsonb_build_object('enrolled', FALSE, 'consent_status', 'not_enrolled');
    END IF;

    SELECT model_version, sample_count, enrolled_at, consent_status, consent_timestamp, deletion_requested_at
    INTO v_fp
    FROM public.face_profiles
    WHERE student_id = v_student_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('enrolled', FALSE, 'consent_status', 'not_enrolled');
    END IF;

    RETURN jsonb_build_object(
        'enrolled', (v_fp.consent_status = 'granted'),
        'consent_status', v_fp.consent_status,
        'model_version', v_fp.model_version,
        'sample_count', v_fp.sample_count,
        'enrolled_at', v_fp.enrolled_at,
        'consent_timestamp', v_fp.consent_timestamp,
        'deletion_requested_at', v_fp.deletion_requested_at
    );
END;
$$;

CREATE OR REPLACE FUNCTION public.delete_own_face_profile()
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_student_id UUID;
BEGIN
    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = auth.uid() LIMIT 1;
    IF v_student_id IS NULL THEN
        RETURN FALSE;
    END IF;

    UPDATE public.face_profiles
    SET face_embedding = '',
        consent_status = 'deletion_requested',
        deletion_requested_at = NOW()
    WHERE student_id = v_student_id;

    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION public.get_own_encrypted_face_embedding()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_student_id UUID;
    v_fp RECORD;
BEGIN
    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = auth.uid() LIMIT 1;
    IF v_student_id IS NULL THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    SELECT face_embedding, consent_status, model_version
    INTO v_fp
    FROM public.face_profiles
    WHERE student_id = v_student_id;

    IF NOT FOUND OR v_fp.consent_status <> 'granted' OR COALESCE(v_fp.face_embedding, '') = '' THEN
        RETURN jsonb_build_object('found', FALSE);
    END IF;

    RETURN jsonb_build_object(
        'found', TRUE,
        'face_embedding', v_fp.face_embedding,
        'consent_status', v_fp.consent_status,
        'model_version', v_fp.model_version
    );
END;
$$;
