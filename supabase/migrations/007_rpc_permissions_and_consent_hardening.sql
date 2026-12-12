-- ============================================================================
-- AttendEase: Migration 007 - RPC Permissions, Consent Enforcement & Security Hardening
-- STRICTLY ADDITIVE & NON-DESTRUCTIVE:
--   - Does NOT drop, truncate, or recreate any tables.
--   - Does NOT delete any columns, student accounts, faculty accounts, or attendance records.
--   - Sets explicit search_path and REVOKE/GRANT EXECUTE on all SECURITY DEFINER RPCs.
--   - Requires explicit biometric consent flag (p_consent_granted = TRUE) on face upsert.
--   - Hardens sync_student_curriculum_subjects() and registration RPCs against spoofing.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. HARDEN is_admin() WITH SAFE search_path & EXPLICIT PERMISSIONS
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS BOOLEAN
LANGUAGE sql
SECURITY DEFINER
STABLE
SET search_path = public, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.user_roles
        WHERE auth_user_id = auth.uid() AND role = 'admin'
    );
$$;

REVOKE ALL ON FUNCTION public.is_admin() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.is_admin() TO anon, authenticated;

-- ----------------------------------------------------------------------------
-- 2. HARDEN admin_approve_subject_request_new() (ADMIN + AUTHENTICATED ONLY)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.admin_approve_subject_request_new(
    p_request_id UUID,
    p_subject_code TEXT,
    p_subject_name TEXT DEFAULT NULL,
    p_subject_type TEXT DEFAULT NULL,
    p_location TEXT DEFAULT 'Room 101',
    p_reviewer TEXT DEFAULT 'admin'
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_req public.subject_requests%ROWTYPE;
    v_class_id UUID;
    v_new_sub_id TEXT;
    v_name TEXT;
    v_type TEXT;
BEGIN
    IF auth.uid() IS NULL OR NOT public.is_admin() THEN
        RAISE EXCEPTION 'Unauthorized: Admin privileges required.';
    END IF;

    SELECT * INTO v_req FROM public.subject_requests WHERE id = p_request_id FOR UPDATE;
    IF NOT FOUND OR v_req.status <> 'PENDING' THEN
        RAISE EXCEPTION 'Request not found or already reviewed.';
    END IF;

    v_name := COALESCE(NULLIF(TRIM(p_subject_name), ''), v_req.suggested_subject_name);
    v_type := COALESCE(NULLIF(TRIM(p_subject_type), ''), v_req.subject_type, 'Theory');

    INSERT INTO public.academic_classes (academic_year, branch, semester, section)
    VALUES (v_req.academic_year, v_req.branch, v_req.semester, NULL)
    ON CONFLICT (academic_year, branch, semester) DO NOTHING;

    SELECT id INTO v_class_id
    FROM public.academic_classes
    WHERE academic_year = v_req.academic_year AND branch = v_req.branch AND semester = v_req.semester;

    v_new_sub_id := 'sub_' || replace(gen_random_uuid()::TEXT, '-', '');

    INSERT INTO public.subjects (
        id, code, name, subject_code, subject_name, academic_class_id,
        branch, academic_year, semester, subject_type, location, room, is_active, faculty_name, department
    ) VALUES (
        v_new_sub_id, UPPER(TRIM(p_subject_code)), v_name, UPPER(TRIM(p_subject_code)), v_name, v_class_id,
        v_req.branch, v_req.academic_year, v_req.semester, v_type, p_location, p_location, TRUE, '', v_req.branch
    );

    INSERT INTO public.student_subjects (student_id, subject_id, academic_class_id, approval_status)
    VALUES (v_req.student_id, v_new_sub_id, v_class_id, 'APPROVED')
    ON CONFLICT (student_id, subject_id, academic_class_id) DO NOTHING;

    UPDATE public.subject_requests
    SET status = 'APPROVED',
        approved_subject_id = v_new_sub_id,
        reviewed_by = p_reviewer,
        reviewed_at = NOW()
    WHERE id = p_request_id;

    RETURN v_new_sub_id;
END;
$$;

REVOKE ALL ON FUNCTION public.admin_approve_subject_request_new(UUID, TEXT, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.admin_approve_subject_request_new(UUID, TEXT, TEXT, TEXT, TEXT, TEXT) TO authenticated;

-- ----------------------------------------------------------------------------
-- 3. HARDEN sync_student_curriculum_subjects() AGAINST UNAUTHENTICATED CALLS
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.sync_student_curriculum_subjects(p_student_id UUID)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_auth_uid UUID;
    v_branch TEXT;
    v_year TEXT;
    v_sem TEXT;
    v_version TEXT;
    v_class_id UUID;
    v_inserted INTEGER := 0;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required to synchronize curriculum subjects.';
    END IF;

    SELECT auth_user_id, branch, academic_year, semester, COALESCE(curriculum_version, 'IIITNR-BTech-v1')
    INTO v_auth_uid, v_branch, v_year, v_sem, v_version
    FROM public.students
    WHERE id = p_student_id;

    IF NOT FOUND THEN
        RETURN 0;
    END IF;

    IF v_auth_uid <> auth.uid() AND NOT public.is_admin() THEN
        RAISE EXCEPTION 'Unauthorized: Cannot sync curriculum for another student.';
    END IF;

    IF v_branch IS NULL OR v_sem IS NULL THEN
        RETURN 0;
    END IF;

    IF v_year IS NULL THEN
        v_year := CASE
            WHEN v_sem IN ('1','2') THEN '1st Year'
            WHEN v_sem IN ('3','4') THEN '2nd Year'
            WHEN v_sem IN ('5','6') THEN '3rd Year'
            ELSE '4th Year'
        END;
    END IF;

    SELECT id INTO v_class_id
    FROM public.academic_classes
    WHERE branch = v_branch AND academic_year = v_year AND semester = v_sem
    LIMIT 1;

    IF v_class_id IS NULL THEN
        INSERT INTO public.academic_classes (academic_year, branch, semester, section)
        VALUES (v_year, v_branch, v_sem, NULL)
        RETURNING id INTO v_class_id;
    END IF;

    INSERT INTO public.student_subjects (student_id, subject_id, academic_class_id, approval_status)
    SELECT p_student_id, s.id, COALESCE(s.academic_class_id, v_class_id), 'APPROVED'
    FROM public.subjects s
    WHERE s.branch = v_branch
      AND s.semester = v_sem
      AND (s.academic_year = v_year OR s.academic_year IS NULL)
      AND COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') = v_version
      AND COALESCE(s.is_active, TRUE) = TRUE
      AND COALESCE(s.is_compulsory, TRUE) = TRUE
    ON CONFLICT (student_id, subject_id, academic_class_id) DO NOTHING;

    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    RETURN v_inserted;
END;
$$;

REVOKE ALL ON FUNCTION public.sync_student_curriculum_subjects(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.sync_student_curriculum_subjects(UUID) TO authenticated;

-- ----------------------------------------------------------------------------
-- 4. HARDEN REGISTRATION RPCs (PREVENT ARBITRARY auth_user_id SPOOFING
--    WHILE PRESERVING LEGITIMATE EMAIL-CONFIRM SIGNUP WINDOW)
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
SET search_path = public, auth, pg_temp
AS $$
DECLARE
    v_email_clean TEXT := lower(trim(p_email));
    v_roll_clean TEXT := upper(trim(p_roll_number));
    v_branch_clean TEXT := upper(trim(p_branch));
    v_sec_clean TEXT := upper(COALESCE(NULLIF(trim(p_section), ''), 'A'));
    v_student_id UUID;
    v_class_id UUID;
    v_auth_row RECORD;
    v_synced INTEGER := 0;
BEGIN
    IF p_auth_user_id IS NULL THEN
        RAISE EXCEPTION 'Missing auth_user_id.';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        IF auth.uid() <> p_auth_user_id AND NOT public.is_admin() THEN
            RAISE EXCEPTION 'Unauthorized: auth_user_id mismatch.';
        END IF;
    ELSE
        -- Pre-confirmation signup path (no JWT issued yet): strictly allow ONLY newly created
        -- unprofiled student auth accounts whose email, role, and roll_number metadata match.
        SELECT id, lower(email) AS email_l, created_at, raw_user_meta_data
        INTO v_auth_row
        FROM auth.users
        WHERE id = p_auth_user_id;

        IF NOT FOUND
           OR v_auth_row.email_l <> v_email_clean
           OR v_auth_row.created_at < (NOW() - INTERVAL '15 minutes')
           OR COALESCE(v_auth_row.raw_user_meta_data->>'role', '') <> 'student'
           OR upper(COALESCE(v_auth_row.raw_user_meta_data->>'roll_number', '')) <> v_roll_clean
           OR EXISTS (SELECT 1 FROM public.user_roles WHERE auth_user_id = p_auth_user_id)
        THEN
            RAISE EXCEPTION 'Unauthorized: invalid or expired signup verification.';
        END IF;
    END IF;

    SELECT id INTO v_student_id FROM public.students WHERE auth_user_id = p_auth_user_id LIMIT 1;
    IF v_student_id IS NOT NULL THEN
        RETURN jsonb_build_object('student_id', v_student_id, 'already_exists', TRUE);
    END IF;

    IF EXISTS (SELECT 1 FROM public.students WHERE lower(email) = v_email_clean) THEN
        RAISE EXCEPTION 'A student profile with this email already exists.';
    END IF;
    IF EXISTS (SELECT 1 FROM public.students WHERE lower(roll_number) = lower(v_roll_clean)) THEN
        RAISE EXCEPTION 'Roll Number % is already registered. Roll numbers must be unique.', v_roll_clean;
    END IF;

    INSERT INTO public.academic_classes (academic_year, branch, semester, section)
    VALUES (p_academic_year, v_branch_clean, trim(p_semester), NULL)
    ON CONFLICT (academic_year, branch, semester) DO NOTHING;

    SELECT id INTO v_class_id
    FROM public.academic_classes
    WHERE academic_year = p_academic_year AND branch = v_branch_clean AND semester = trim(p_semester)
    LIMIT 1;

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

    INSERT INTO public.user_roles (auth_user_id, role)
    VALUES (p_auth_user_id, 'student')
    ON CONFLICT (auth_user_id) DO NOTHING;

    INSERT INTO public.student_enrollments (student_id, academic_class_id, section)
    VALUES (v_student_id, v_class_id, v_sec_clean)
    ON CONFLICT (student_id, academic_class_id) DO UPDATE SET section = EXCLUDED.section;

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

REVOKE ALL ON FUNCTION public.complete_student_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_student_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT, TEXT) TO anon, authenticated;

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
SET search_path = public, auth, pg_temp
AS $$
DECLARE
    v_email_clean TEXT := lower(trim(p_email));
    v_emp_clean TEXT := upper(trim(p_employee_id));
    v_faculty_id UUID;
    v_auth_row RECORD;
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
        SELECT id, lower(email) AS email_l, created_at, raw_user_meta_data
        INTO v_auth_row
        FROM auth.users
        WHERE id = p_auth_user_id;

        IF NOT FOUND
           OR v_auth_row.email_l <> v_email_clean
           OR v_auth_row.created_at < (NOW() - INTERVAL '15 minutes')
           OR COALESCE(v_auth_row.raw_user_meta_data->>'role', '') <> 'faculty'
           OR upper(COALESCE(v_auth_row.raw_user_meta_data->>'employee_id', '')) <> v_emp_clean
           OR EXISTS (SELECT 1 FROM public.user_roles WHERE auth_user_id = p_auth_user_id)
        THEN
            RAISE EXCEPTION 'Unauthorized: invalid or expired faculty signup verification.';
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

REVOKE ALL ON FUNCTION public.complete_faculty_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_faculty_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, JSONB) TO anon, authenticated;

-- ----------------------------------------------------------------------------
-- 5. HARDEN AUTH PROFILE & BIOMETRIC RPCs (EXPLICIT CONSENT + NO ANON ACCESS)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.get_my_auth_profile()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth, pg_temp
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

REVOKE ALL ON FUNCTION public.get_my_auth_profile() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_my_auth_profile() TO authenticated;

-- Enforce explicit p_consent_granted = TRUE (never default to silently granting consent)
DROP FUNCTION IF EXISTS public.upsert_own_face_profile(TEXT, TEXT, INTEGER);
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

REVOKE ALL ON FUNCTION public.upsert_own_face_profile(TEXT, TEXT, INTEGER, BOOLEAN) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.upsert_own_face_profile(TEXT, TEXT, INTEGER, BOOLEAN) TO authenticated;

CREATE OR REPLACE FUNCTION public.get_own_face_enrollment_status()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_student_id UUID;
    v_fp RECORD;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required.';
    END IF;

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

REVOKE ALL ON FUNCTION public.get_own_face_enrollment_status() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_own_face_enrollment_status() TO authenticated;

CREATE OR REPLACE FUNCTION public.delete_own_face_profile()
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_student_id UUID;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required.';
    END IF;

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

REVOKE ALL ON FUNCTION public.delete_own_face_profile() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.delete_own_face_profile() TO authenticated;

CREATE OR REPLACE FUNCTION public.get_own_encrypted_face_embedding()
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_student_id UUID;
    v_fp RECORD;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required.';
    END IF;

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

REVOKE ALL ON FUNCTION public.get_own_encrypted_face_embedding() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_own_encrypted_face_embedding() TO authenticated;
