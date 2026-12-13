"""
Comprehensive End-to-End Test Suite for IIIT Naya Raipur B.Tech Curriculum,
Automatic Subject Fetching, Multidisciplinary Minors, Profile Changes,
Dashboard Real Stats (Zero Fake 100%), and Faculty QR + Face Attendance Integration.
"""

import os
import shutil
import time
import unittest
import uuid
import cv2
import numpy as np
from sklearn.datasets import fetch_olivetti_faces

import backend
import services.face_service as face_service
import services.qr_service as qr_service


def _olivetti_bgr(img_2d: np.ndarray, shift_x: int = 0, shift_y: int = 0) -> np.ndarray:
    gray = np.clip(img_2d * 255.0, 0, 255).astype(np.uint8)
    face_bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    face_bgr = cv2.resize(face_bgr, (240, 240), interpolation=cv2.INTER_CUBIC)
    canvas = np.zeros((480, 640, 3), dtype=np.uint8)
    grad = np.linspace(90, 145, 640, dtype=np.uint8)
    canvas[:] = grad[None, :, None]
    y0 = max(0, 120 + shift_y)
    x0 = max(0, 200 + shift_x)
    canvas[y0:y0 + 240, x0:x0 + 240] = face_bgr
    return canvas


class IIITNRCurriculumAndAttendanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_disable_sb = os.environ.get("ATTENDEASE_DISABLE_SUPABASE")
        os.environ["ATTENDEASE_DISABLE_SUPABASE"] = "1"
        cls._backup_db = backend.DB_PATH + ".bak_iiitnr"
        if os.path.exists(backend.DB_PATH):
            shutil.copy2(backend.DB_PATH, cls._backup_db)

        data = fetch_olivetti_faces(shuffle=False)
        cls.person_a = [
            _olivetti_bgr(data.images[0], shift_x=0, shift_y=0),
            _olivetti_bgr(data.images[1], shift_x=8, shift_y=-4),
            _olivetti_bgr(data.images[2], shift_x=-6, shift_y=4),
            _olivetti_bgr(data.images[3], shift_x=4, shift_y=2),
            _olivetti_bgr(data.images[4], shift_x=-4, shift_y=-2),
        ]

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls._backup_db):
            shutil.move(cls._backup_db, backend.DB_PATH)
        if cls._orig_disable_sb is None:
            os.environ.pop("ATTENDEASE_DISABLE_SUPABASE", None)
        else:
            os.environ["ATTENDEASE_DISABLE_SUPABASE"] = cls._orig_disable_sb

    def _register_stu(self, br: str, yr: str, sem: str, sec: str = "A"):
        tag = uuid.uuid4().hex[:6]
        return backend.register_student(
            full_name=f"Student {br}{sem} {tag}",
            roll_number=f"26{br}{sem}{tag.upper()}",
            email=f"stu_{br.lower()}_{sem}_{tag}@iiitnr.edu.in",
            phone="9876543210",
            department=br,
            branch=br,
            semester=sem,
            section=sec,
            password="Password123",
            confirm_password="Password123",
            academic_year=yr,
        )

    def test_01_registration_validations_and_branches(self):
        # 1. Valid CSE, DSAI, ECE registrations
        for br, yr, sem in [("CSE", "3rd Year", "5"), ("DSAI", "3rd Year", "5"), ("ECE", "3rd Year", "5")]:
            ok, stu, msg = self._register_stu(br, yr, sem)
            self.assertTrue(ok, msg)
            self.assertEqual(stu["branch"], br)

        # 2. Invalid semester out of range
        ok_bad_sem, _, _ = backend.register_student(
            "Invalid Sem", "26CS999X", "badsem@iiitnr.edu.in", "9876543210",
            "CSE", "CSE", "9", "A", "Password123", "Password123",
        )
        self.assertFalse(ok_bad_sem)

        # 3. Mismatched Academic Year & Semester (2nd Year with Sem 1)
        ok_mismatch, _, _ = backend.register_student(
            "Year Sem Mismatch", "26CS998X", "mismatch@iiitnr.edu.in", "9876543210",
            "CSE", "CSE", "1", "A", "Password123", "Password123",
            academic_year="2nd Year",
        )
        self.assertFalse(ok_mismatch)

        # 4. Missing required field (blank full_name)
        ok_missing, _, _ = backend.register_student(
            "", "26CS997X", "missing@iiitnr.edu.in", "9876543210",
            "CSE", "CSE", "5", "A", "Password123", "Password123",
        )
        self.assertFalse(ok_missing)

        # 5. Duplicate student registration (duplicate roll number & duplicate email)
        tag = uuid.uuid4().hex[:6]
        roll = f"26DUP{tag.upper()}"
        email = f"dup_{tag}@iiitnr.edu.in"
        ok1, _, _ = backend.register_student("First User", roll, email, "9876543210", "CSE", "CSE", "5", "A", "Password123", "Password123")
        self.assertTrue(ok1)
        ok_dup_roll, _, _ = backend.register_student("Second User", roll, f"other_{tag}@iiitnr.edu.in", "9876543210", "CSE", "CSE", "5", "A", "Password123", "Password123")
        self.assertFalse(ok_dup_roll)
        ok_dup_email, _, _ = backend.register_student("Second User", f"26OTHER{tag.upper()}", email, "9876543210", "CSE", "CSE", "5", "A", "Password123", "Password123")
        self.assertFalse(ok_dup_email)

    def test_02_automatic_curriculum_matching_across_branches_and_semesters(self):
        expected_sets = {
            ("CSE", "3rd Year", "5"): {
                "Cloud Computing",
                "Cryptography",
                "Deep Learning",
                "Robotics",
                "Contemporary Practices in Software Engineering",
                "Project - I (Research Methodology)",
                "Multidisciplinary Minor - III",
                "Introduction to Finance",
            },
            ("DSAI", "3rd Year", "5"): {
                "Computer Vision",
                "Natural Language Processing",
                "Deep Learning",
                "Robotics",
                "Reinforcement Learning",
                "Project - I (Research Methodology)",
                "Multidisciplinary Minor - III",
                "Introduction to Finance",
            },
            ("ECE", "3rd Year", "5"): {
                "Microelectronics",
                "Digital Communication-II",
                "Control Systems",
                "VLSI Design and IC Technology",
                "Introduction to Robotics and UAV",
                "Project - I (Research Methodology)",
                "Multidisciplinary Minor - III",
                "Introduction to Finance",
            },
            ("CSE", "2nd Year", "3"): {
                "Discrete Mathematics",
                "Design and Analysis of Algorithms",
                "Database Management Systems",
                "Operating Systems",
                "Object Oriented Programming",
                "Optimization Methods",
                "Communication Systems",
                "Multidisciplinary Minor - I",
                "Course on Indian Knowledge Systems",
            },
            ("DSAI", "2nd Year", "4"): {
                "Graph Theory",
                "AI Foundations",
                "Applied Machine Learning",
                "Pattern Recognition",
                "Statistical Data Analysis",
                "Data Visualization",
                "Data Mining",
                "Multidisciplinary Minor - II",
                "Experimental Learning through Mini Project",
                "Community Services",
                "NSS / ISR Activities",
            },
            ("ECE", "2nd Year", "4"): {
                "Machine Learning Algorithms",
                "Digital Signal Processing",
                "Digital Communication",
                "Applied Communication Engineering",
                "Electronic Circuit-II",
                "Network Analysis-2",
                "FPGA-based System Design",
                "Multidisciplinary Minor - II",
                "Experiential Learning through Mini Project",
                "Community Services",
                "NSS / ISR Activities",
            },
        }

        for (br, yr, sem), expected_names in expected_sets.items():
            ok, stu, msg = self._register_stu(br, yr, sem)
            self.assertTrue(ok, msg)
            stats = backend.get_student_enrolled_subjects_with_stats(stu["id"])
            names = [s["subject_name"] for s in stats]
            # No duplicates
            self.assertEqual(len(names), len(set(names)), f"Duplicate subjects found for {br} Sem {sem}")
            self.assertEqual(set(names), expected_names, f"Curriculum mismatch for {br} Sem {sem}")
            # Dashboard empty attendance check: 0 classes held -> percentage is None ("No Records"), NEVER 100%!
            for row in stats:
                self.assertEqual(row["total_held"], 0)
                self.assertIsNone(row["percentage"])
                self.assertEqual(row["attendance_status"], "No Records")
                # Minor stream courses must NOT leak into compulsory student list
                self.assertIsNone(row.get("minor_stream"))

    def test_03_minor_streams_separation_and_optional_semesters(self):
        streams = backend.get_minor_streams(active_only=True)
        self.assertEqual(len(streams), 6)

        ok, stu, msg = self._register_stu("CSE", "3rd Year", "5")
        self.assertTrue(ok, msg)
        ok_m, m_msg = backend.set_student_minor_stream(stu["id"], "Quantum Technologies")
        self.assertTrue(ok_m, m_msg)

        stats = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        names = {s["subject_name"] for s in stats}
        self.assertIn("Fundamentals of Photonics", names)
        self.assertNotIn("Multidisciplinary Minor - III", names)

        # Sem 6 electives must NOT be auto-forced as compulsory
        ok6, stu6, _ = self._register_stu("CSE", "3rd Year", "6")
        self.assertTrue(ok6)
        names6 = {s["subject_name"] for s in backend.get_student_enrolled_subjects_with_stats(stu6["id"])}
        self.assertIn("Co-Curricular and Extracurricular Activities", names6)
        self.assertNotIn("Program Elective - I", names6)
        self.assertNotIn("Open Elective - I", names6)

    def test_04_existing_account_backfill_class_change_and_empty_curriculum(self):
        # 1. Existing student login triggers curriculum sync & preserves attendance history
        ok_auth, stu_alex, msg_auth = backend.authenticate_user("alex.rivera@university.edu", "alex123")
        self.assertTrue(ok_auth, msg_auth)
        alex_subs = backend.get_student_enrolled_subjects_with_stats("stu_01")
        alex_names = {s["subject_name"] for s in alex_subs}
        self.assertIn("Cloud Computing", alex_names)
        alex_hist_before = backend.get_student_attendance("stu_01")

        # 2. Student changes semester: CSE Sem 3 -> Sem 5 (record kept, new curriculum synced)
        ok_new, stu, _ = self._register_stu("CSE", "2nd Year", "3", sec="A")
        self.assertTrue(ok_new)
        sem3_stats = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        os_sub = next(s for s in sem3_stats if s["subject_name"] == "Operating Systems")

        # Log real attendance in Sem 3
        sess_sem3 = backend.create_faculty_session("fac_01", "Dr. Marcus Vance", os_sub["id"], "Sem 3 OS", 15, ["QR"], "Section A")
        backend.mark_student_attendance(stu["id"], stu["full_name"], sess_sem3["id"], "Live Face")
        hist_before_change = backend.get_student_attendance(stu["id"])
        self.assertEqual(len(hist_before_change), 1)

        # Switch Semester 3 -> Semester 5
        ok_up, _ = backend.update_student_academic_class(stu["id"], "CSE", "5", "A")
        self.assertTrue(ok_up)
        sem5_names = {s["subject_name"] for s in backend.get_student_enrolled_subjects_with_stats(stu["id"])}
        self.assertIn("Cloud Computing", sem5_names)
        self.assertNotIn("Discrete Mathematics", sem5_names)
        # Historical attendance preserved!
        hist_after_sem_change = backend.get_student_attendance(stu["id"])
        self.assertEqual(len(hist_after_sem_change), 1)

        # Switch Branch CSE Sem 4 -> ECE Sem 4
        ok_cse4, _ = backend.update_student_academic_class(stu["id"], "CSE", "4", "A")
        self.assertTrue(ok_cse4)
        self.assertIn("Computer Networks", {s["subject_name"] for s in backend.get_student_enrolled_subjects_with_stats(stu["id"])})
        ok_ece4, _ = backend.update_student_academic_class(stu["id"], "ECE", "4", "A")
        self.assertTrue(ok_ece4)
        ece4_names = {s["subject_name"] for s in backend.get_student_enrolled_subjects_with_stats(stu["id"])}
        self.assertIn("Digital Signal Processing", ece4_names)
        self.assertNotIn("Computer Networks", ece4_names)
        self.assertEqual(len(backend.get_student_attendance(stu["id"])), 1)

        # 3. No matching curriculum (new branch with 0 curriculum subjects yet -> clean empty state)
        ok_br, _ = backend.admin_add_branch("admin", "CIVIL", "Civil Engineering")
        self.assertTrue(ok_br)
        ok_cv, stu_cv, _ = self._register_stu("CIVIL", "1st Year", "1")
        self.assertTrue(ok_cv)
        self.assertEqual(backend.get_student_enrolled_subjects_with_stats(stu_cv["id"]), [])
        sync_empty = backend.sync_student_curriculum_subjects(stu_cv["id"])
        self.assertFalse(sync_empty["has_curriculum"])

        # Confirm Alex's prior records remained intact throughout
        self.assertEqual(len(backend.get_student_attendance("stu_01")), len(alex_hist_before))

    def test_05_faculty_qr_and_face_verification_on_iiitnr_curriculum(self):
        # Register CSE Sem 5 student + enroll YuNet/SFace biometric
        ok_s, stu, msg_s = self._register_stu("CSE", "3rd Year", "5", sec="A")
        self.assertTrue(ok_s, msg_s)
        frame_results = [face_service.validate_enrollment_frame(f) for f in self.person_a[:4]]
        ok_tmpl, tmpl_vec, _, tmpl_msg = face_service.build_enrollment_template(frame_results)
        self.assertTrue(ok_tmpl, tmpl_msg)
        ok_enr, enr_msg = backend.enroll_student_face(
            stu["id"], tmpl_vec, sample_count=len(frame_results), consent_granted=True
        )
        self.assertTrue(ok_enr, enr_msg)

        stu_subs = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        cloud_sub = next(s for s in stu_subs if s["subject_name"] == "Cloud Computing")

        # Register faculty for CSE Sem 5 Cloud Computing & approve via Admin
        tag = uuid.uuid4().hex[:6]
        ok_f, fac, msg_f = backend.register_faculty_with_assignments(
            full_name=f"Prof. Cloud {tag}",
            email=f"pcloud_{tag}@iiitnr.edu.in",
            employee_id=f"EMP{tag.upper()}",
            phone="9876501234",
            department="CSE",
            password="Faculty123",
            confirm_password="Faculty123",
            assignments=[{
                "academic_year": "3rd Year",
                "branch": "CSE",
                "semester": "5",
                "section": "A",
                "subject_id": cloud_sub["id"],
            }],
        )
        self.assertTrue(ok_f, msg_f)
        self.assertTrue(backend.admin_set_faculty_status("admin", fac["id"], "APPROVED")[0])
        asg_id = backend.get_faculty_assignments(fac["id"], approved_only=False)[0]["id"]
        self.assertTrue(backend.admin_set_assignment_status("admin", asg_id, "APPROVED")[0])

        # Start session & student marks via dynamic QR + live face verification
        ok_sess, sess, eligible, s_msg = backend.start_assignment_attendance_session(fac["id"], asg_id, "Kubernetes Intro", 15, 10)
        self.assertTrue(ok_sess, s_msg)
        self.assertIn(stu["id"], [e["id"] for e in eligible])

        now_ts = int(time.time())
        _, _, _, qr_payload = qr_service.generate_qr_image(
            sess["id"], sess["subject_name"], sess["session_token_hash"], 10, now_ts=now_ts
        )
        att_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=stu["id"],
            submitted_student_id=stu["id"],
            session_id=sess["id"],
            qr_payload=qr_payload,
            probe_frames=self.person_a[3:5],
            client_ip="127.0.0.1",
            now_ts=now_ts,
        )
        self.assertTrue(att_res["success"], att_res["message"])

        # Dashboard Subject Breakdown now reflects 1/1 = 100.0% Safe for Cloud Computing, and "No Records" for others!
        updated_stats = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        cloud_after = next(s for s in updated_stats if s["id"] == cloud_sub["id"])
        crypto_after = next(s for s in updated_stats if s["subject_name"] == "Cryptography")
        self.assertEqual(cloud_after["attended"], 1)
        self.assertEqual(cloud_after["total_held"], 1)
        self.assertEqual(cloud_after["percentage"], 100.0)
        self.assertEqual(cloud_after["attendance_status"], "Safe")
        self.assertEqual(crypto_after["total_held"], 0)
        self.assertIsNone(crypto_after["percentage"])
        self.assertEqual(crypto_after["attendance_status"], "No Records")

    def test_06_subject_visibility_filters_and_curriculum_sync_are_idempotent(self):
        ok, stu, msg = self._register_stu("CSE", "3rd Year", "5")
        self.assertTrue(ok, msg)

        # Registration performs the first sync. Re-running it must not duplicate links.
        before = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        sync_again = backend.sync_student_curriculum_subjects(stu["id"])
        after = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        self.assertEqual(sync_again["synced_added"], 0)
        self.assertEqual(len(after), len(before))
        self.assertEqual(len({row["id"] for row in after}), len(after))

        # Active subject retrieval must stay scoped to the student's exact class.
        active_cse_sem5 = backend.get_subjects_for_class(
            "3rd Year", "CSE", "5", active_only=True,
            include_minor_courses=False,
            curriculum_version="IIITNR-BTech-v1",
        )
        self.assertTrue(active_cse_sem5)
        self.assertTrue(all(
            row["academic_year"] == "3rd Year"
            and row["branch"] == "CSE"
            and str(row["semester"]) == "5"
            and row["is_active"]
            and not row.get("minor_stream")
            for row in active_cse_sem5
        ))

        # Inactive subjects remain available to Admin catalogue queries but are
        # hidden from student matching and active catalogue reads.
        hidden_name = f"Inactive test elective {uuid.uuid4().hex[:8]}"
        ok_add, hidden_id, add_msg = backend.admin_add_subject(
            actor_role="admin",
            subject_code="",
            subject_name=hidden_name,
            academic_year="3rd Year",
            branch="CSE",
            semester="5",
            is_active=False,
            subject_category="Elective",
            is_compulsory=False,
            allow_blank_code=True,
        )
        self.assertTrue(ok_add, add_msg)
        visible = backend.get_subjects_for_class("3rd Year", "CSE", "5", active_only=True)
        admin_view = backend.get_subjects_for_class("3rd Year", "CSE", "5", active_only=False)
        student_matches = backend.get_student_matching_official_subjects(stu["id"])
        self.assertNotIn(hidden_id, {row["id"] for row in visible})
        self.assertIn(hidden_id, {row["id"] for row in admin_view})
        self.assertNotIn(hidden_id, {row["id"] for row in student_matches})


if __name__ == "__main__":
    unittest.main(verbosity=2)
