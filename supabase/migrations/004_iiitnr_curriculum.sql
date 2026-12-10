-- ============================================================================
-- AttendEase: Migration 004 - IIIT Naya Raipur B.Tech Curriculum Architecture,
-- Branches, Curriculum Versions, Multidisciplinary Minor Streams, Automatic
-- Student Curriculum Sync, and Role-Based RLS Policies
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. BRANCHES & CURRICULUM VERSIONS TABLES
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.branches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.branches (code, name, is_active) VALUES
    ('CSE', 'Computer Science and Engineering', TRUE),
    ('DSAI', 'Data Science and Artificial Intelligence', TRUE),
    ('ECE', 'Electronics and Communication Engineering', TRUE)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.curriculum_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    version_code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    effective_from TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.curriculum_versions (version_code, name, effective_from, is_active) VALUES
    ('IIITNR-BTech-v1', 'IIIT Naya Raipur B.Tech Curriculum (2024+)', '2024', TRUE)
ON CONFLICT (version_code) DO NOTHING;

-- ----------------------------------------------------------------------------
-- 2. MULTIDISCIPLINARY MINOR STREAMS CATALOGUE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.minor_streams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stream_name TEXT UNIQUE NOT NULL,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.minor_streams (stream_name, description, is_active) VALUES
    ('Digital Forensics', 'Cyber, file system, network, cloud, mobile/IoT forensics and malware reporting', TRUE),
    ('Business Informatics', 'ERP systems, business analytics, process management and IT strategy', TRUE),
    ('Digital Humanities', 'Corpus linguistics, digital archives, cultural analytics and research methods', TRUE),
    ('Electrical Vehicle Technology', 'EV fundamentals, electric drives, BMS, power electronics and integration', TRUE),
    ('Quantum Technologies', 'Quantum computing, materials, photonics, information theory and networks', TRUE),
    ('Innovation, Entrepreneurial and Venture Development (IEV)', 'Innovation fundamentals, validation, prototyping, venture finance and launch', TRUE)
ON CONFLICT (stream_name) DO NOTHING;

-- ----------------------------------------------------------------------------
-- 3. EXTEND `subjects` & `students` FOR CURRICULUM METADATA
-- ----------------------------------------------------------------------------
ALTER TABLE public.subjects
    ADD COLUMN IF NOT EXISTS credits NUMERIC(4,1) NULL,
    ADD COLUMN IF NOT EXISTS subject_category TEXT NOT NULL DEFAULT 'Compulsory',
    ADD COLUMN IF NOT EXISTS is_compulsory BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS minor_stream TEXT NULL,
    ADD COLUMN IF NOT EXISTS curriculum_version TEXT NOT NULL DEFAULT 'IIITNR-BTech-v1',
    ADD COLUMN IF NOT EXISTS needs_admin_verification BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.students
    ADD COLUMN IF NOT EXISTS curriculum_version TEXT NOT NULL DEFAULT 'IIITNR-BTech-v1',
    ADD COLUMN IF NOT EXISTS selected_minor_stream TEXT NULL;

CREATE INDEX IF NOT EXISTS idx_subjects_curriculum_lookup
    ON public.subjects(branch, academic_year, semester, curriculum_version, is_compulsory, is_active);

CREATE INDEX IF NOT EXISTS idx_subjects_minor_stream
    ON public.subjects(minor_stream, semester, is_active)
    WHERE minor_stream IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_subjects_curriculum_entry
    ON public.subjects(
        lower(subject_name),
        COALESCE(branch, ''),
        COALESCE(academic_year, ''),
        COALESCE(semester, ''),
        COALESCE(minor_stream, ''),
        curriculum_version
    );

-- ----------------------------------------------------------------------------
-- 4. AUTOMATIC CURRICULUM MATCH & ENROLLMENT FUNCTION (SAFE & IDEMPOTENT)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.sync_student_curriculum_subjects(p_student_id UUID)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_branch TEXT;
    v_year TEXT;
    v_sem TEXT;
    v_version TEXT;
    v_class_id UUID;
    v_inserted INTEGER := 0;
BEGIN
    SELECT branch, academic_year, semester, COALESCE(curriculum_version, 'IIITNR-BTech-v1')
    INTO v_branch, v_year, v_sem, v_version
    FROM public.students
    WHERE id = p_student_id;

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

-- ----------------------------------------------------------------------------
-- 5. ROW LEVEL SECURITY POLICIES FOR NEW CURRICULUM TABLES
-- ----------------------------------------------------------------------------
ALTER TABLE public.branches ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.curriculum_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.minor_streams ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Read active branches" ON public.branches;
CREATE POLICY "Read active branches"
    ON public.branches FOR SELECT
    USING (is_active = TRUE OR public.is_admin());

DROP POLICY IF EXISTS "Admin manage branches" ON public.branches;
CREATE POLICY "Admin manage branches"
    ON public.branches FOR ALL
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

DROP POLICY IF EXISTS "Read curriculum versions" ON public.curriculum_versions;
CREATE POLICY "Read curriculum versions"
    ON public.curriculum_versions FOR SELECT
    USING (is_active = TRUE OR public.is_admin());

DROP POLICY IF EXISTS "Admin manage curriculum versions" ON public.curriculum_versions;
CREATE POLICY "Admin manage curriculum versions"
    ON public.curriculum_versions FOR ALL
    USING (public.is_admin())
    WITH CHECK (public.is_admin());

DROP POLICY IF EXISTS "Read minor streams" ON public.minor_streams;
CREATE POLICY "Read minor streams"
    ON public.minor_streams FOR SELECT
    USING (is_active = TRUE OR public.is_admin());

DROP POLICY IF EXISTS "Admin manage minor streams" ON public.minor_streams;
CREATE POLICY "Admin manage minor streams"
    ON public.minor_streams FOR ALL
    USING (public.is_admin())
    WITH CHECK (public.is_admin());
