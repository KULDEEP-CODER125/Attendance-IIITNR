-- ============================================================================
-- AttendEase: Migration 002 - Faculty Registration, Academic Classes,
-- Multi-Subject Assignments (Optional NULL Section), Admin Approval & RLS
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. ROLE SUPPORT (Ensure admin/faculty/student role lookup table)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_roles (
    auth_user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('student', 'faculty', 'admin')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Helper SQL function to check admin role securely in RLS policies
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS BOOLEAN
LANGUAGE sql
SECURITY DEFINER
STABLE
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.user_roles
        WHERE auth_user_id = auth.uid() AND role = 'admin'
    );
$$;

-- ----------------------------------------------------------------------------
-- 2. FACULTY TABLE (Add employee_id, phone, approval_status)
-- ----------------------------------------------------------------------------
ALTER TABLE public.faculty
    ADD COLUMN IF NOT EXISTS employee_id TEXT UNIQUE,
    ADD COLUMN IF NOT EXISTS phone TEXT,
    ADD COLUMN IF NOT EXISTS approval_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED'));

CREATE INDEX IF NOT EXISTS idx_faculty_status ON public.faculty(approval_status);

-- ----------------------------------------------------------------------------
-- 3. ACADEMIC CLASSES TABLE (Deduplicated Year + Branch + Semester cohorts)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.academic_classes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    academic_year TEXT NOT NULL CHECK (academic_year IN ('1st Year', '2nd Year', '3rd Year', '4th Year')),
    branch TEXT NOT NULL,
    semester TEXT NOT NULL CHECK (semester IN ('1','2','3','4','5','6','7','8')),
    section TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_academic_class UNIQUE (academic_year, branch, semester)
);

CREATE INDEX IF NOT EXISTS idx_academic_classes_lookup
    ON public.academic_classes(academic_year, branch, semester);

-- ----------------------------------------------------------------------------
-- 4. CONFIGURED SECTIONS TABLE (Admin-editable sections)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.configured_sections (
    section_name TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.configured_sections (section_name)
VALUES ('A'), ('B'), ('C')
ON CONFLICT DO NOTHING;

-- ----------------------------------------------------------------------------
-- 5. SUBJECTS TABLE (Link subjects to academic_class_id)
-- ----------------------------------------------------------------------------
ALTER TABLE public.subjects
    ADD COLUMN IF NOT EXISTS subject_code TEXT,
    ADD COLUMN IF NOT EXISTS subject_name TEXT,
    ADD COLUMN IF NOT EXISTS academic_class_id UUID REFERENCES public.academic_classes(id) ON DELETE CASCADE,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

CREATE INDEX IF NOT EXISTS idx_subjects_academic_class ON public.subjects(academic_class_id);

-- ----------------------------------------------------------------------------
-- 6. FACULTY SUBJECT ASSIGNMENTS TABLE (NULL section = All Sections)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.faculty_subjects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    faculty_id UUID NOT NULL REFERENCES public.faculty(id) ON DELETE CASCADE,
    subject_id TEXT NOT NULL REFERENCES public.subjects(id) ON DELETE CASCADE,
    academic_class_id UUID NOT NULL REFERENCES public.academic_classes(id) ON DELETE CASCADE,
    section TEXT NULL, -- NULL means ALL sections of the selected academic_class_id
    approval_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (approval_status IN ('PENDING', 'APPROVED', 'REJECTED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Prevent duplicate (faculty, subject, class, section) including NULL section
CREATE UNIQUE INDEX IF NOT EXISTS uq_faculty_subject_assignment
    ON public.faculty_subjects (faculty_id, subject_id, academic_class_id, COALESCE(section, '__ALL__'));

CREATE INDEX IF NOT EXISTS idx_faculty_subjects_faculty ON public.faculty_subjects(faculty_id, approval_status);

-- ----------------------------------------------------------------------------
-- 7. STUDENT ACADEMIC ENROLLMENTS
-- ----------------------------------------------------------------------------
ALTER TABLE public.students
    ADD COLUMN IF NOT EXISTS academic_year TEXT DEFAULT '3rd Year';

CREATE TABLE IF NOT EXISTS public.student_enrollments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES public.students(id) ON DELETE CASCADE,
    academic_class_id UUID NOT NULL REFERENCES public.academic_classes(id) ON DELETE CASCADE,
    section TEXT NOT NULL DEFAULT 'A',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_student_academic_class UNIQUE (student_id, academic_class_id)
);

CREATE INDEX IF NOT EXISTS idx_student_enrollments_class_sec
    ON public.student_enrollments(academic_class_id, section);

-- ----------------------------------------------------------------------------
-- 8. ATTENDANCE SESSIONS (Bind to academic_class_id & nullable section)
-- ----------------------------------------------------------------------------
ALTER TABLE public.attendance_sessions
    ADD COLUMN IF NOT EXISTS academic_class_id UUID REFERENCES public.academic_classes(id) ON DELETE RESTRICT,
    ADD COLUMN IF NOT EXISTS section TEXT NULL;

-- ----------------------------------------------------------------------------
-- 9. ROW LEVEL SECURITY (RLS) POLICIES
-- ----------------------------------------------------------------------------
ALTER TABLE public.user_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.academic_classes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subjects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.faculty_subjects ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.student_enrollments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.configured_sections ENABLE ROW LEVEL SECURITY;

-- Faculty profiles: faculty read own profile, cannot self-approve; admin manages all
DROP POLICY IF EXISTS "Faculty view own profile" ON public.faculty;
CREATE POLICY "Faculty view own profile"
    ON public.faculty FOR SELECT
    USING (auth.uid() = auth_user_id OR public.is_admin());

DROP POLICY IF EXISTS "Faculty register own pending profile" ON public.faculty;
CREATE POLICY "Faculty register own pending profile"
    ON public.faculty FOR INSERT
    WITH CHECK (auth.uid() = auth_user_id AND approval_status = 'PENDING');

DROP POLICY IF EXISTS "Admin manage faculty" ON public.faculty;
CREATE POLICY "Admin manage faculty"
    ON public.faculty FOR ALL
    USING (public.is_admin());

-- Academic classes, subjects, sections: authenticated read; only Admin modifies
DROP POLICY IF EXISTS "Authenticated read academic classes" ON public.academic_classes;
CREATE POLICY "Authenticated read academic classes"
    ON public.academic_classes FOR SELECT
    USING (TRUE);

DROP POLICY IF EXISTS "Admin manage academic classes" ON public.academic_classes;
CREATE POLICY "Admin manage academic classes"
    ON public.academic_classes FOR ALL
    USING (public.is_admin());

DROP POLICY IF EXISTS "Public read subjects catalog" ON public.subjects;
CREATE POLICY "Public read subjects catalog"
    ON public.subjects FOR SELECT
    USING (TRUE);

DROP POLICY IF EXISTS "Admin manage subjects" ON public.subjects;
CREATE POLICY "Admin manage subjects"
    ON public.subjects FOR ALL
    USING (public.is_admin());

DROP POLICY IF EXISTS "Public read sections" ON public.configured_sections;
CREATE POLICY "Public read sections"
    ON public.configured_sections FOR SELECT
    USING (TRUE);

DROP POLICY IF EXISTS "Admin manage sections" ON public.configured_sections;
CREATE POLICY "Admin manage sections"
    ON public.configured_sections FOR ALL
    USING (public.is_admin());

-- Faculty assignments: faculty view own & insert ONLY as PENDING; admin approves/edits/deletes
DROP POLICY IF EXISTS "Faculty view own assignments" ON public.faculty_subjects;
CREATE POLICY "Faculty view own assignments"
    ON public.faculty_subjects FOR SELECT
    USING (
        faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
        OR public.is_admin()
    );

DROP POLICY IF EXISTS "Faculty submit own pending assignments" ON public.faculty_subjects;
CREATE POLICY "Faculty submit own pending assignments"
    ON public.faculty_subjects FOR INSERT
    WITH CHECK (
        approval_status = 'PENDING'
        AND faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
    );

DROP POLICY IF EXISTS "Admin manage faculty assignments" ON public.faculty_subjects;
CREATE POLICY "Admin manage faculty assignments"
    ON public.faculty_subjects FOR ALL
    USING (public.is_admin());

-- Attendance sessions: ONLY approved faculty with approved assignment can create sessions
DROP POLICY IF EXISTS "Faculty manage own sessions" ON public.attendance_sessions;
CREATE POLICY "Approved faculty create own sessions"
    ON public.attendance_sessions FOR INSERT
    WITH CHECK (
        faculty_id IN (
            SELECT id FROM public.faculty
            WHERE auth_user_id = auth.uid() AND approval_status = 'APPROVED'
        )
        AND EXISTS (
            SELECT 1 FROM public.faculty_subjects fs
            WHERE fs.faculty_id = attendance_sessions.faculty_id
              AND fs.subject_id = attendance_sessions.subject_id
              AND fs.academic_class_id = attendance_sessions.academic_class_id
              AND fs.approval_status = 'APPROVED'
              AND COALESCE(fs.section, '') = COALESCE(attendance_sessions.section, '')
        )
    );

CREATE POLICY "Faculty view own sessions"
    ON public.attendance_sessions FOR SELECT
    USING (
        faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
        OR public.is_admin()
    );

CREATE POLICY "Faculty update own sessions"
    ON public.attendance_sessions FOR UPDATE
    USING (
        faculty_id IN (SELECT id FROM public.faculty WHERE auth_user_id = auth.uid())
        OR public.is_admin()
    );

-- Student enrollments: students read own, faculty read for approved classes, admin manages all
DROP POLICY IF EXISTS "Students read own enrollment" ON public.student_enrollments;
CREATE POLICY "Students read own enrollment"
    ON public.student_enrollments FOR SELECT
    USING (
        student_id IN (SELECT id FROM public.students WHERE auth_user_id = auth.uid())
        OR public.is_admin()
        OR EXISTS (
            SELECT 1 FROM public.faculty f
            JOIN public.faculty_subjects fs ON fs.faculty_id = f.id
            WHERE f.auth_user_id = auth.uid()
              AND f.approval_status = 'APPROVED'
              AND fs.approval_status = 'APPROVED'
              AND fs.academic_class_id = student_enrollments.academic_class_id
              AND (fs.section IS NULL OR fs.section = student_enrollments.section)
        )
    );

DROP POLICY IF EXISTS "Admin manage enrollments" ON public.student_enrollments;
CREATE POLICY "Admin manage enrollments"
    ON public.student_enrollments FOR ALL
    USING (public.is_admin());

-- Admin can view college-wide attendance records, never face_profiles embeddings
DROP POLICY IF EXISTS "Admin read attendance records" ON public.attendance_records;
CREATE POLICY "Admin read attendance records"
    ON public.attendance_records FOR SELECT
    USING (public.is_admin());
