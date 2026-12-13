-- AttendEase Phase 2: enforce unique pending subject suggestions and
-- return RLS-safe historical attendance aggregates to the owning student.
--
-- This migration does not update or delete existing application rows.
-- It aborts before creating the unique index if conflicting pending requests
-- already exist, so those rows can be reviewed separately.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.subject_requests
        WHERE status = 'PENDING'
        GROUP BY
            student_id,
            lower(trim(suggested_subject_name)),
            upper(trim(branch)),
            academic_year,
            semester
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
            'Duplicate pending subject requests exist. Review and resolve them before applying this migration.';
    END IF;
END;
$$;

-- The indexed fields are NOT NULL in migration 003. The partial index applies
-- only to pending requests, allowing a later request after review is complete.
CREATE UNIQUE INDEX IF NOT EXISTS uq_subject_requests_pending_student_class_name
    ON public.subject_requests (
        student_id,
        lower(trim(suggested_subject_name)),
        upper(trim(branch)),
        academic_year,
        semester
    )
    WHERE status = 'PENDING';

-- Return counts only for the authenticated student's approved subject
-- enrollments. Include inactive subjects so deactivation does not erase
-- historical attendance totals.
CREATE OR REPLACE FUNCTION public.get_my_subject_attendance_totals(
    p_student_id UUID
)
RETURNS TABLE (
    subject_id TEXT,
    total_held BIGINT,
    attended BIGINT
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_student_id UUID;
BEGIN
    IF auth.uid() IS NULL THEN
        RAISE EXCEPTION 'Authentication required.';
    END IF;

    SELECT s.id
    INTO v_student_id
    FROM public.students AS s
    WHERE s.id = p_student_id
      AND s.auth_user_id = auth.uid();

    IF v_student_id IS NULL THEN
        RAISE EXCEPTION
            'Unauthorized: attendance totals are available only to the owning student.';
    END IF;

    RETURN QUERY
    SELECT
        ss.subject_id,
        count(DISTINCT ats.id)::BIGINT AS total_held,
        count(DISTINCT ats.id) FILTER (
            WHERE ar.attendance_status IN ('PRESENT', 'LATE')
        )::BIGINT AS attended
    FROM public.student_subjects AS ss
    JOIN public.subjects AS sub
      ON sub.id = ss.subject_id
     AND sub.academic_class_id = ss.academic_class_id
    LEFT JOIN public.student_enrollments AS se
      ON se.student_id = ss.student_id
     AND se.academic_class_id = ss.academic_class_id
    LEFT JOIN public.students AS stu
      ON stu.id = ss.student_id
    LEFT JOIN public.attendance_sessions AS ats
      ON ats.subject_id = ss.subject_id
     AND (
          ats.academic_class_id = ss.academic_class_id
          OR ats.academic_class_id IS NULL
     )
     AND ats.status IN ('active', 'completed', 'expired')
     AND (
          ats.section IS NULL
          OR trim(ats.section) = ''
          OR upper(trim(ats.section)) IN ('ALL', 'ALL SECTIONS')
          OR upper(trim(ats.section)) =
             upper(coalesce(se.section, stu.section, 'A'))
     )
    LEFT JOIN public.attendance_records AS ar
      ON ar.session_id = ats.id
     AND ar.student_id = ss.student_id
     AND ar.subject_id = ss.subject_id
    WHERE ss.student_id = v_student_id
      AND ss.approval_status = 'APPROVED'
    GROUP BY ss.subject_id;
END;
$function$;

-- SECURITY DEFINER ownership and grants:
-- Use the Supabase database owner so the function can aggregate historical
-- sessions despite the student's direct-session RLS restriction. Its explicit
-- auth.uid() ownership check limits the returned aggregates to that student.
ALTER FUNCTION public.get_my_subject_attendance_totals(UUID)
    OWNER TO postgres;

REVOKE ALL
    ON FUNCTION public.get_my_subject_attendance_totals(UUID)
    FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
    ON FUNCTION public.get_my_subject_attendance_totals(UUID)
    TO authenticated;
