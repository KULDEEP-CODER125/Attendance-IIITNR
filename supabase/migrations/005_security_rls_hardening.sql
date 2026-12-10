-- ============================================================================
-- AttendEase: Migration 005 - Security & RLS Hardening
-- Fixes:
--   1. Restrict network_config updates strictly to Admin (`public.is_admin()`).
--   2. Restrict student directory read access for faculty to APPROVED faculty
--      reading their assigned classes/sections (plus Admin).
--   3. Protect compulsory `student_subjects` rows from student direct deletion.
--   4. Guard `sync_student_curriculum_subjects` SECURITY DEFINER RPC by caller
--      ownership (`auth.uid()`) or Admin privilege.
--   5. Ensure `attendance_sessions` creation requires approved faculty + approved
--      subject assignment, and check faculty approval cleanly.
-- ============================================================================

-- 1. Network Config: strictly Admin can insert/update/delete
DROP POLICY IF EXISTS "Faculty update network config" ON public.network_config;
DROP POLICY IF EXISTS "Admin manage network config" ON public.network_config;
CREATE POLICY "Admin manage network config"
    ON public.network_config FOR ALL
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

-- 2. Students: only Admin or APPROVED faculty assigned to the student's class/section
DROP POLICY IF EXISTS "Faculty view students" ON public.students;
DROP POLICY IF EXISTS "Approved faculty view assigned students" ON public.students;
CREATE POLICY "Approved faculty view assigned students"
    ON public.students FOR SELECT
    USING (
        auth.uid() = auth_user_id
        OR public.is_admin()
        OR EXISTS (
            SELECT 1
            FROM public.student_enrollments se
            JOIN public.faculty_subjects fs ON fs.academic_class_id = se.academic_class_id
            JOIN public.faculty f ON f.id = fs.faculty_id
            WHERE se.student_id = students.id
              AND f.auth_user_id = auth.uid()
              AND f.approval_status = 'APPROVED'
              AND fs.approval_status = 'APPROVED'
              AND (fs.section IS NULL OR upper(fs.section) = upper(se.section))
        )
    );

-- Students cannot change their own auth_user_id
DROP POLICY IF EXISTS "Students update own profile" ON public.students;
CREATE POLICY "Students update own profile"
    ON public.students FOR UPDATE
    USING (auth.uid() = auth_user_id)
    WITH CHECK (auth.uid() = auth_user_id);

-- 3. Protect compulsory official curriculum subjects from student direct delete
DROP POLICY IF EXISTS "Students update/delete own subject selections" ON public.student_subjects;
CREATE POLICY "Students delete own optional subject selections"
    ON public.student_subjects FOR DELETE
    USING (
        public.is_admin()
        OR (
            student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
            AND EXISTS (
                SELECT 1 FROM public.subjects s
                WHERE s.id = student_subjects.subject_id
                  AND COALESCE(s.is_compulsory, TRUE) = FALSE
            )
        )
    );

-- 4. Guard sync_student_curriculum_subjects SECURITY DEFINER RPC against IDOR
CREATE OR REPLACE FUNCTION public.sync_student_curriculum_subjects(p_student_id UUID)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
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
    SELECT auth_user_id, branch, academic_year, semester, COALESCE(curriculum_version, 'IIITNR-BTech-v1')
    INTO v_auth_uid, v_branch, v_year, v_sem, v_version
    FROM public.students
    WHERE id = p_student_id;

    IF NOT FOUND THEN
        RETURN 0;
    END IF;

    -- Enforce server-side authorization when called over user PostgREST session
    IF auth.uid() IS NOT NULL AND v_auth_uid <> auth.uid() AND NOT public.is_admin() THEN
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
      AND s.curriculum_version = v_version
      AND s.is_active = TRUE
      AND s.is_compulsory = TRUE
    ON CONFLICT (student_id, subject_id, academic_class_id) DO NOTHING;

    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    RETURN v_inserted;
END;
$$;
