-- ============================================================================
-- AttendEase: Migration 003 - Official Subject Catalogue, Student Subject
-- Enrollment (`student_subjects`), Student Subject Suggestions (`subject_requests`),
-- Transactional Admin Review RPCs, and Strict RLS Policies
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. EXTEND EXISTING `subjects` TABLE AS OFFICIAL SUBJECT CATALOGUE
-- ----------------------------------------------------------------------------
ALTER TABLE public.subjects
    ADD COLUMN IF NOT EXISTS branch TEXT,
    ADD COLUMN IF NOT EXISTS academic_year TEXT,
    ADD COLUMN IF NOT EXISTS semester TEXT,
    ADD COLUMN IF NOT EXISTS subject_type TEXT NOT NULL DEFAULT 'Theory',
    ADD COLUMN IF NOT EXISTS location TEXT,
    ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;

UPDATE public.subjects s
SET branch = ac.branch,
    academic_year = ac.academic_year,
    semester = ac.semester,
    location = COALESCE(s.location, s.room)
FROM public.academic_classes ac
WHERE s.academic_class_id = ac.id
  AND (s.branch IS NULL OR s.academic_year IS NULL OR s.semester IS NULL);

CREATE INDEX IF NOT EXISTS idx_subjects_class_active
    ON public.subjects(academic_year, branch, semester, is_active);

CREATE UNIQUE INDEX IF NOT EXISTS uq_subjects_code_class
    ON public.subjects(lower(subject_code), academic_class_id)
    WHERE subject_code IS NOT NULL AND academic_class_id IS NOT NULL;

-- ----------------------------------------------------------------------------
-- 2. STUDENT SUBJECT ENROLLMENT TABLE (`student_subjects`)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.student_subjects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES public.students(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES public.subjects(id) ON DELETE CASCADE,
    academic_class_id UUID NOT NULL REFERENCES public.academic_classes(id) ON DELETE CASCADE,
    approval_status TEXT NOT NULL DEFAULT 'APPROVED'
        CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_subject_class UNIQUE (student_id, subject_id, academic_class_id)
);

CREATE INDEX IF NOT EXISTS idx_student_subjects_student ON public.student_subjects(student_id, approval_status);
CREATE INDEX IF NOT EXISTS idx_student_subjects_subject ON public.student_subjects(subject_id, academic_class_id);

-- ----------------------------------------------------------------------------
-- 3. STUDENT SUBJECT REQUESTS TABLE (`subject_requests`)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.subject_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES public.students(id) ON DELETE CASCADE,
    suggested_subject_name TEXT NOT NULL,
    suggested_subject_code TEXT,
    branch TEXT NOT NULL,
    academic_year TEXT NOT NULL CHECK (academic_year IN ('1st Year', '2nd Year', '3rd Year', '4th Year')),
    semester TEXT NOT NULL CHECK (semester IN ('1','2','3','4','5','6','7','8')),
    section TEXT NULL,
    subject_type TEXT NOT NULL DEFAULT 'Theory',
    additional_information TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
    approved_subject_id TEXT NULL REFERENCES public.subjects(id) ON DELETE SET NULL,
    rejection_reason TEXT NULL,
    reviewed_by TEXT NULL,
    reviewed_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_subject_requests_status ON public.subject_requests(status);
CREATE INDEX IF NOT EXISTS idx_subject_requests_student ON public.subject_requests(student_id);

-- ----------------------------------------------------------------------------
-- 4. ROW LEVEL SECURITY (RLS) POLICIES
-- ----------------------------------------------------------------------------
ALTER TABLE public.student_subjects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subject_requests ENABLE ROW LEVEL SECURITY;

-- Subjects: Students/authenticated users view ONLY active official subjects; Admin manages all
DROP POLICY IF EXISTS "Public read subjects catalog" ON public.subjects;
CREATE POLICY "Students view active official subjects"
    ON public.subjects FOR SELECT
    USING (is_active = TRUE OR public.is_admin());

DROP POLICY IF EXISTS "Admin manage subjects" ON public.subjects;
CREATE POLICY "Admin manage subjects"
    ON public.subjects FOR ALL
    USING (public.is_admin());

-- Student subjects: Students view & select active subjects for their own enrolled class only; Admin manages all
CREATE POLICY "Students view own subject enrollments"
    ON public.student_subjects FOR SELECT
    USING (
        student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
        OR public.is_admin()
        OR EXISTS (
            SELECT 1 FROM public.faculty f
            JOIN public.faculty_subjects fs ON fs.faculty_id = f.id
            WHERE f.auth_user_id = auth.uid()
              AND f.approval_status = 'APPROVED'
              AND fs.approval_status = 'APPROVED'
              AND fs.subject_id = student_subjects.subject_id
              AND fs.academic_class_id = student_subjects.academic_class_id
        )
    );

CREATE POLICY "Students enroll in own class active subjects"
    ON public.student_subjects FOR INSERT
    WITH CHECK (
        approval_status = 'APPROVED'
        AND student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
        AND EXISTS (
            SELECT 1 FROM public.student_enrollments se
            WHERE se.student_id = student_subjects.student_id
              AND se.academic_class_id = student_subjects.academic_class_id
        )
        AND EXISTS (
            SELECT 1 FROM public.subjects s
            WHERE s.id = student_subjects.subject_id
              AND s.academic_class_id = student_subjects.academic_class_id
              AND s.is_active = TRUE
        )
    );

CREATE POLICY "Students update/delete own subject selections"
    ON public.student_subjects FOR DELETE
    USING (
        student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
        OR public.is_admin()
    );

CREATE POLICY "Admin manage student subjects"
    ON public.student_subjects FOR ALL
    USING (public.is_admin());

-- Subject requests: Students create/view ONLY their own PENDING requests; only Admin approves/rejects
CREATE POLICY "Students view own subject requests"
    ON public.subject_requests FOR SELECT
    USING (
        student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
        OR public.is_admin()
    );

CREATE POLICY "Students create own pending subject requests"
    ON public.subject_requests FOR INSERT
    WITH CHECK (
        status = 'PENDING'
        AND approved_subject_id IS NULL
        AND rejection_reason IS NULL
        AND student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
    );

CREATE POLICY "Admin review subject requests"
    ON public.subject_requests FOR ALL
    USING (public.is_admin());

-- ----------------------------------------------------------------------------
-- 5. ATOMIC ADMIN REVIEW RPC (Server-Side / SECURITY DEFINER Transaction)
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
AS $$
DECLARE
    v_req public.subject_requests%ROWTYPE;
    v_class_id UUID;
    v_new_sub_id TEXT;
    v_name TEXT;
    v_type TEXT;
BEGIN
    IF NOT public.is_admin() THEN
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
