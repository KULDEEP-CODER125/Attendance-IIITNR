-- Faculty subject assignments are approved at registration time. The faculty
-- account itself remains PENDING and still requires administrator approval.
-- Keep faculty creation and all selected assignment inserts in this existing
-- SECURITY DEFINER RPC so the pre-email-confirmation signup path remains atomic.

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
SET search_path = pg_catalog, public, auth, pg_temp
AS $$
DECLARE
    v_email_clean TEXT := lower(trim(p_email));
    v_emp_clean TEXT := upper(trim(p_employee_id));
    v_faculty_id UUID;
    v_auth_row RECORD;
    v_item JSONB;
    v_class_id UUID;
    v_subject_id TEXT;
    v_section TEXT;
    v_inserted_assignments INTEGER := 0;
BEGIN
    IF p_auth_user_id IS NULL THEN
        RAISE EXCEPTION 'Missing auth_user_id.';
    END IF;

    IF jsonb_typeof(COALESCE(p_assignments, '[]'::jsonb)) <> 'array'
       OR jsonb_array_length(COALESCE(p_assignments, '[]'::jsonb)) = 0 THEN
        RAISE EXCEPTION 'At least one teaching subject assignment is required.';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        IF auth.uid() <> p_auth_user_id AND NOT public.is_admin() THEN
            RAISE EXCEPTION 'Unauthorized: auth_user_id mismatch.';
        END IF;
    ELSE
        -- Supabase Auth may not issue a JWT until email confirmation. In that
        -- case only accept the matching, recent faculty signup created by Auth.
        SELECT u.id, lower(u.email) AS email_l, u.created_at, u.raw_user_meta_data
        INTO v_auth_row
        FROM auth.users AS u
        WHERE u.id = p_auth_user_id;

        IF NOT FOUND
           OR v_auth_row.email_l <> v_email_clean
           OR v_auth_row.created_at < (NOW() - INTERVAL '15 minutes')
           OR COALESCE(v_auth_row.raw_user_meta_data->>'role', '') <> 'faculty'
           OR upper(COALESCE(v_auth_row.raw_user_meta_data->>'employee_id', '')) <> v_emp_clean
           OR EXISTS (
               SELECT 1 FROM public.user_roles AS ur
               WHERE ur.auth_user_id = p_auth_user_id
           ) THEN
            RAISE EXCEPTION 'Unauthorized: invalid or expired faculty signup verification.';
        END IF;
    END IF;

    IF EXISTS (SELECT 1 FROM public.faculty AS f WHERE f.auth_user_id = p_auth_user_id) THEN
        RAISE EXCEPTION 'Faculty profile already exists for this Auth user.';
    END IF;
    IF EXISTS (SELECT 1 FROM public.faculty AS f WHERE lower(f.email) = v_email_clean) THEN
        RAISE EXCEPTION 'A faculty profile with this Email already exists.';
    END IF;
    IF EXISTS (SELECT 1 FROM public.faculty AS f WHERE lower(f.employee_id) = lower(v_emp_clean)) THEN
        RAISE EXCEPTION 'Employee ID % is already registered.', v_emp_clean;
    END IF;

    INSERT INTO public.faculty (
        auth_user_id, full_name, employee_id, email, phone, department, approval_status
    ) VALUES (
        p_auth_user_id, trim(p_full_name), v_emp_clean, v_email_clean,
        trim(p_phone), trim(p_department), 'PENDING'
    )
    RETURNING id INTO v_faculty_id;

    INSERT INTO public.user_roles (auth_user_id, role)
    VALUES (p_auth_user_id, 'faculty')
    ON CONFLICT (auth_user_id) DO NOTHING;

    FOR v_item IN
        SELECT value FROM jsonb_array_elements(COALESCE(p_assignments, '[]'::jsonb)) AS requested(value)
    LOOP
        IF NULLIF(trim(v_item->>'academic_year'), '') IS NULL
           OR NULLIF(trim(v_item->>'branch'), '') IS NULL
           OR NULLIF(trim(v_item->>'semester'), '') IS NULL THEN
            RAISE EXCEPTION 'A selected subject is missing its academic class.';
        END IF;

        INSERT INTO public.academic_classes (academic_year, branch, semester, section)
        VALUES (
            trim(v_item->>'academic_year'),
            upper(trim(v_item->>'branch')),
            trim(v_item->>'semester'),
            NULL
        )
        ON CONFLICT (academic_year, branch, semester) DO NOTHING;

        SELECT ac.id INTO v_class_id
        FROM public.academic_classes AS ac
        WHERE ac.academic_year = trim(v_item->>'academic_year')
          AND ac.branch = upper(trim(v_item->>'branch'))
          AND ac.semester = trim(v_item->>'semester')
        LIMIT 1;

        v_subject_id := NULLIF(trim(v_item->>'subject_id'), '');
        IF v_class_id IS NULL OR v_subject_id IS NULL OR NOT EXISTS (
            SELECT 1
            FROM public.subjects AS s
            WHERE s.id = v_subject_id
              AND s.academic_class_id = v_class_id
              AND s.is_active IS TRUE
        ) THEN
            RAISE EXCEPTION 'Selected subject % is not active in the requested academic class.',
                COALESCE(v_subject_id, '(missing)');
        END IF;

        v_section := NULLIF(upper(trim(COALESCE(v_item->>'section', ''))), '');
        INSERT INTO public.faculty_subjects (
            faculty_id, subject_id, academic_class_id, section, approval_status
        ) VALUES (
            v_faculty_id, v_subject_id, v_class_id, v_section, 'APPROVED'
        );
        v_inserted_assignments := v_inserted_assignments + 1;
    END LOOP;

    RETURN jsonb_build_object(
        'faculty_id', v_faculty_id,
        'approval_status', 'PENDING',
        'assignments_count', v_inserted_assignments,
        'assignments_approval_status', 'APPROVED',
        'already_exists', FALSE
    );
END;
$$;

REVOKE ALL ON FUNCTION public.complete_faculty_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.complete_faculty_registration(UUID, TEXT, TEXT, TEXT, TEXT, TEXT, JSONB) TO anon, authenticated;
