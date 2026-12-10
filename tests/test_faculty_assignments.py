"""
AttendEase - Faculty Registration, Multi-Subject Assignments, Optional Sections,
Admin Approval & Section-Scoped Attendance Test Suite (14 Scenarios)
"""

import os
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np
from sklearn.datasets import fetch_olivetti_faces

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import backend
import services.face_service as face_service
import services.qr_service as qr_service


def _olivetti_cam(face_gray_64: np.ndarray, sx: int = 0, sy: int = 0) -> np.ndarray:
    f240 = cv2.resize((face_gray_64 * 255).astype(np.uint8), (240, 240), interpolation=cv2.INTER_CUBIC)
    fbgr = cv2.cvtColor(f240, cv2.COLOR_GRAY2BGR)
    canvas = np.full((480, 640, 3), 215, dtype=np.uint8)
    canvas[120 + sy:360 + sy, 200 + sx:440 + sx] = fbgr
    return canvas


class FacultyAssignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(cls.tmp_dir.name, "test_faculty.db")
        backend.init_database()

        data = fetch_olivetti_faces(shuffle=False)
        cls.enroll_frames_a = [_olivetti_cam(data.images[0]), _olivetti_cam(data.images[1], 7, -3), _olivetti_cam(data.images[2], -5, 4)]
        cls.probe_a = [_olivetti_cam(data.images[3], 2, 0), _olivetti_cam(data.images[4], -8, 4)]

        cls.enroll_frames_b = [_olivetti_cam(data.images[10]), _olivetti_cam(data.images[11], 6, -3), _olivetti_cam(data.images[12], -6, 3)]
        cls.probe_b = [_olivetti_cam(data.images[13], 2, 0), _olivetti_cam(data.images[14], -7, 4)]

    @classmethod
    def tearDownClass(cls):
        backend.DB_PATH = cls.orig_db_path
        cls.tmp_dir.cleanup()

    def _enroll_student_helper(self, name, roll, email, branch, sem, sec, frames, subject_ids=None):
        ok, stu, msg = backend.register_student(
            full_name=name,
            roll_number=roll,
            email=email,
            phone="9876543210",
            department=branch,
            branch=branch,
            semester=sem,
            section=sec,
            password="Password123",
            confirm_password="Password123",
            selected_subject_ids=subject_ids,
        )
        self.assertTrue(ok, msg)
        res_frames = [face_service.validate_enrollment_frame(f) for f in frames]
        ok_t, tmpl, _, tmsg = face_service.build_enrollment_template(res_frames)
        self.assertTrue(ok_t, tmsg)
        ok_e, _ = backend.enroll_student_face(stu["id"], tmpl, sample_count=3, consent_granted=True)
        self.assertTrue(ok_e)
        return stu

    def test_all_14_faculty_assignment_scenarios(self):
        # Resolve canonical subjects seeded in DB
        os_subs = backend.get_subjects_for_class("1st Year", "CSE", "2")
        os_sub = next(s for s in os_subs if s["subject_name"] == "Operating Systems")

        dsai_subs = backend.get_subjects_for_class("2nd Year", "DSAI", "3")
        dsai_sub = next(s for s in dsai_subs if s["subject_name"] == "Data Science and AI")

        ece_subs = backend.get_subjects_for_class("1st Year", "ECE", "1")
        math_sub = next(s for s in ece_subs if s["subject_name"] == "Mathematics")

        # ------------------------------------------------------------------
        # Scenario 1 & 4: Faculty registration with ONE subject & blank section -> stored as SQL NULL
        # ------------------------------------------------------------------
        ok1, fac1, msg1 = backend.register_faculty_with_assignments(
            full_name="Prof. Single Subject",
            email="single.fac@university.edu",
            employee_id="EMP9001",
            phone="9876501111",
            department="DSAI",
            password="Password123",
            confirm_password="Password123",
            assignments=[{
                "academic_year": "2nd Year",
                "branch": "DSAI",
                "semester": "3",
                "section": "",  # blank -> MUST store NULL
                "subject_id": dsai_sub["id"],
            }],
        )
        self.assertTrue(ok1, msg1)
        self.assertEqual(fac1["approval_status"], "PENDING")

        conn = backend.get_db_connection()
        row_sec = conn.execute("SELECT section, approval_status FROM faculty_subjects WHERE faculty_id = ?", (fac1["id"],)).fetchone()
        conn.close()
        self.assertIsNone(row_sec["section"], "Blank section must be stored as SQL NULL!")
        self.assertEqual(row_sec["approval_status"], "PENDING")

        # ------------------------------------------------------------------
        # Scenario 5: Duplicate assignments -> rejected
        # ------------------------------------------------------------------
        dup_ok, _, dup_msg = backend.register_faculty_with_assignments(
            full_name="Prof. Dup Test",
            email="dup.fac@university.edu",
            employee_id="EMP9002",
            phone="9876501112",
            department="CSE",
            password="Password123",
            confirm_password="Password123",
            assignments=[
                {"academic_year": "1st Year", "branch": "CSE", "semester": "2", "section": "A", "subject_id": os_sub["id"]},
                {"academic_year": "1st Year", "branch": "CSE", "semester": "2", "section": "A", "subject_id": os_sub["id"]},
            ],
        )
        self.assertFalse(dup_ok)
        self.assertIn("duplicate", dup_msg.lower())

        # ------------------------------------------------------------------
        # Scenario 6: Invalid subject/class combination -> rejected
        # ------------------------------------------------------------------
        bad_ok, _, bad_msg = backend.register_faculty_with_assignments(
            full_name="Prof. Bad Combo",
            email="bad.fac@university.edu",
            employee_id="EMP9003",
            phone="9876501113",
            department="CSE",
            password="Password123",
            confirm_password="Password123",
            assignments=[
                # Operating Systems is 1st Year CSE Sem 2, NOT 1st Year ECE Sem 1!
                {"academic_year": "1st Year", "branch": "ECE", "semester": "1", "section": "B", "subject_id": os_sub["id"]},
            ],
        )
        self.assertFalse(bad_ok)
        self.assertIn("invalid subject/class", bad_msg.lower())

        # ------------------------------------------------------------------
        # Scenario 2, 3, 4: Faculty registration with MULTIPLE subjects across branches/years + specific & NULL sections
        # ------------------------------------------------------------------
        ok2, fac2, msg2 = backend.register_faculty_with_assignments(
            full_name="Dr. Multi Subject",
            email="multi.fac@university.edu",
            employee_id="EMP9004",
            phone="9876501114",
            department="CSE",
            password="Password123",
            confirm_password="Password123",
            assignments=[
                {"academic_year": "1st Year", "branch": "CSE", "semester": "2", "section": "A", "subject_id": os_sub["id"]},
                {"academic_year": "2nd Year", "branch": "DSAI", "semester": "3", "section": None, "subject_id": dsai_sub["id"]},
                {"academic_year": "1st Year", "branch": "ECE", "semester": "1", "section": "B", "subject_id": math_sub["id"]},
            ],
        )
        self.assertTrue(ok2, msg2)
        self.assertEqual(fac2["assignments_count"], 3)

        all_asg_fac2 = backend.get_faculty_assignments(fac2["id"], approved_only=False)
        self.assertEqual(len(all_asg_fac2), 3)
        os_asg = next(a for a in all_asg_fac2 if a["subject_id"] == os_sub["id"])
        dsai_asg = next(a for a in all_asg_fac2 if a["subject_id"] == dsai_sub["id"])
        math_asg = next(a for a in all_asg_fac2 if a["subject_id"] == math_sub["id"])
        self.assertEqual(os_asg["section"], "A")
        self.assertIsNone(dsai_asg["section"])
        self.assertEqual(math_asg["section"], "B")

        # ------------------------------------------------------------------
        # Scenario 7: Pending faculty CANNOT start attendance & CANNOT self-approve
        # ------------------------------------------------------------------
        self_app_ok, _ = backend.admin_set_faculty_status("faculty", fac2["id"], "APPROVED")
        self.assertFalse(self_app_ok, "Faculty must NOT be able to self-approve!")

        pend_ok, _, _, pend_msg = backend.start_assignment_attendance_session(fac2["id"], os_asg["id"])
        self.assertFalse(pend_ok)
        self.assertIn("pending", pend_msg.lower())

        # ------------------------------------------------------------------
        # Scenario 8 & 9: Admin approves faculty & ONLY 2 of 3 assignments -> Faculty sees only 2 approved assignments
        # ------------------------------------------------------------------
        self.assertTrue(backend.admin_set_faculty_status("admin", fac2["id"], "APPROVED")[0])
        self.assertTrue(backend.admin_set_assignment_status("admin", os_asg["id"], "APPROVED")[0])
        self.assertTrue(backend.admin_set_assignment_status("admin", dsai_asg["id"], "APPROVED")[0])
        # Leave math_asg as PENDING (or REJECTED) -> cannot see or start it!
        self.assertTrue(backend.admin_set_assignment_status("admin", math_asg["id"], "REJECTED")[0])

        visible_approved = backend.get_faculty_assignments(fac2["id"], approved_only=True)
        self.assertEqual(len(visible_approved), 2)
        self.assertNotIn(math_asg["id"], [a["id"] for a in visible_approved])

        # Rejected assignment cannot start attendance even for approved faculty
        rej_start_ok, _, _, _ = backend.start_assignment_attendance_session(fac2["id"], math_asg["id"])
        self.assertFalse(rej_start_ok)

        # Enroll students across different branches, years, semesters & sections into matching official subjects!
        stu_cse_1y_a = self._enroll_student_helper("Aarav CSE-A", "2026CSE001", "aarav.csea@university.edu", "CSE", "2", "A", self.enroll_frames_a, [os_sub["id"]])
        stu_cse_1y_b = self._enroll_student_helper("Riya CSE-B", "2026CSE002", "riya.cseb@university.edu", "CSE", "2", "B", self.enroll_frames_b, [os_sub["id"]])
        stu_dsai_2y_a = self._enroll_student_helper("Kabir DSAI-A", "2025DS001", "kabir.dsaia@university.edu", "DSAI", "3", "A", self.enroll_frames_a, [dsai_sub["id"]])
        stu_dsai_2y_b = self._enroll_student_helper("Meera DSAI-B", "2025DS002", "meera.dsaib@university.edu", "DSAI", "3", "B", self.enroll_frames_b, [dsai_sub["id"]])
        stu_ece_1y_a = self._enroll_student_helper("Zara ECE-A", "2026ECE001", "zara.ecea@university.edu", "ECE", "1", "A", self.enroll_frames_a, [math_sub["id"]])

        # ------------------------------------------------------------------
        # Scenario 10: Specific-section assignment (1st Year CSE Sem 2 Section A) loads ONLY Section A
        # ------------------------------------------------------------------
        start1_ok, sess_cse_a, eligible_cse_a, _ = backend.start_assignment_attendance_session(fac2["id"], os_asg["id"], duration_minutes=10)
        self.assertTrue(start1_ok)
        elig_ids_1 = {s["id"] for s in eligible_cse_a}
        self.assertIn(stu_cse_1y_a["id"], elig_ids_1)
        self.assertNotIn(stu_cse_1y_b["id"], elig_ids_1, "Section B student must NOT be in Section A session!")
        self.assertNotIn(stu_dsai_2y_a["id"], elig_ids_1)
        self.assertNotIn(stu_ece_1y_a["id"], elig_ids_1)

        # Verify manual_mark_student blocks unauthorized student from Section B
        self.assertFalse(backend.manual_mark_student(sess_cse_a["id"], stu_cse_1y_b["id"], stu_cse_1y_b["full_name"], "present"))

        # ------------------------------------------------------------------
        # Scenario 12: Cross-section & Cross-branch/semester student rejected on QR/Attendance submission
        # ------------------------------------------------------------------
        now_ts = int(time.time())
        _, _, _, qr_cse_a = qr_service.generate_session_token(sess_cse_a["id"], sess_cse_a["session_token_hash"], 10, now_ts)

        # Section B student in same branch/sem rejected!
        wrong_sec_res = backend.verify_and_mark_face_attendance(
            stu_cse_1y_b["id"], stu_cse_1y_b["id"], sess_cse_a["id"], qr_cse_a, self.probe_b, client_ip="192.168.1.10", now_ts=now_ts
        )
        self.assertFalse(wrong_sec_res["success"])
        self.assertIn("section", wrong_sec_res["message"].lower())

        # Student from DSAI 2nd year rejected!
        wrong_branch_res = backend.verify_and_mark_face_attendance(
            stu_dsai_2y_a["id"], stu_dsai_2y_a["id"], sess_cse_a["id"], qr_cse_a, self.probe_a, client_ip="192.168.1.10", now_ts=now_ts
        )
        self.assertFalse(wrong_branch_res["success"])
        self.assertIn("not enrolled", wrong_branch_res["message"].lower())

        # Eligible Section A student succeeds!
        ok_att_1 = backend.verify_and_mark_face_attendance(
            stu_cse_1y_a["id"], stu_cse_1y_a["id"], sess_cse_a["id"], qr_cse_a, self.probe_a, client_ip="192.168.1.10", now_ts=now_ts
        )
        self.assertTrue(ok_att_1["success"], ok_att_1["message"])

        # ------------------------------------------------------------------
        # Scenario 13: Duplicate attendance rejected
        # ------------------------------------------------------------------
        _, _, _, qr_cse_a_next = qr_service.generate_session_token(sess_cse_a["id"], sess_cse_a["session_token_hash"], 10, now_ts + 10)
        dup_att = backend.verify_and_mark_face_attendance(
            stu_cse_1y_a["id"], stu_cse_1y_a["id"], sess_cse_a["id"], qr_cse_a_next, self.probe_a, client_ip="192.168.1.10", now_ts=now_ts + 10
        )
        self.assertFalse(dup_att["success"])
        self.assertIn("duplicate", dup_att["message"].lower())

        # Reject ending session without authenticated role/owner or by another faculty member
        self.assertFalse(backend.end_faculty_session(sess_cse_a["id"]))
        self.assertFalse(backend.end_faculty_session(sess_cse_a["id"], actor_faculty_id=fac1["id"], actor_role="faculty"))
        self.assertTrue(backend.end_faculty_session(sess_cse_a["id"], actor_faculty_id=fac2["id"], actor_role="faculty"))

        # ------------------------------------------------------------------
        # Scenario 11: NULL-section assignment (2nd Year DSAI Sem 3 NULL) loads ALL eligible sections of that class only
        # ------------------------------------------------------------------
        start2_ok, sess_dsai_all, eligible_dsai, _ = backend.start_assignment_attendance_session(fac2["id"], dsai_asg["id"], duration_minutes=10)
        self.assertTrue(start2_ok)
        elig_ids_2 = {s["id"] for s in eligible_dsai}
        self.assertIn(stu_dsai_2y_a["id"], elig_ids_2)
        self.assertIn(stu_dsai_2y_b["id"], elig_ids_2)
        self.assertNotIn(stu_cse_1y_a["id"], elig_ids_2, "Other branch/year must NOT be included!")
        self.assertNotIn(stu_ece_1y_a["id"], elig_ids_2)

        # Both DSAI Sec A and DSAI Sec B can check in cleanly
        _, _, _, qr_dsai = qr_service.generate_session_token(sess_dsai_all["id"], sess_dsai_all["session_token_hash"], 10, now_ts)
        res_da = backend.verify_and_mark_face_attendance(stu_dsai_2y_a["id"], stu_dsai_2y_a["id"], sess_dsai_all["id"], qr_dsai, self.probe_a, client_ip="10.0.1.5", now_ts=now_ts)
        res_db = backend.verify_and_mark_face_attendance(stu_dsai_2y_b["id"], stu_dsai_2y_b["id"], sess_dsai_all["id"], qr_dsai, self.probe_b, client_ip="10.0.1.6", now_ts=now_ts)
        self.assertTrue(res_da["success"], res_da["message"])
        self.assertTrue(res_db["success"], res_db["message"])

        # ------------------------------------------------------------------
        # Scenario 14: QR refresh (10s rotation produces new token) & expiry (old slot rejected)
        # ------------------------------------------------------------------
        t0_tok, t0_slot, _, t0_qr = qr_service.generate_session_token(sess_dsai_all["id"], sess_dsai_all["session_token_hash"], 10, now_ts)
        t1_tok, t1_slot, _, _ = qr_service.generate_session_token(sess_dsai_all["id"], sess_dsai_all["session_token_hash"], 10, now_ts + 10)
        self.assertNotEqual(t0_tok, t1_tok)
        self.assertEqual(t1_slot, t0_slot + 1)

        exp_ok, _, _, exp_msg = backend.validate_student_qr_scan(stu_dsai_2y_a["id"], t0_qr, now_ts=now_ts + 25)
        self.assertFalse(exp_ok)
        self.assertIn("expired", exp_msg.lower())

        # Check live breakdown & Admin / Faculty reports
        bd = backend.get_session_attendance_breakdown(sess_dsai_all["id"])
        self.assertGreaterEqual(bd["present_count"], 2)
        admin_rep = backend.get_admin_attendance_report(academic_year="2nd Year", branch="DSAI", faculty_id=fac2["id"])
        self.assertEqual(len(admin_rep), 2)
        fac_rep = backend.get_faculty_attendance_report(fac2["id"])
        self.assertEqual(len(fac_rep["subject_summary"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
