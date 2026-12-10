"""
AttendEase - Admin Official Subject Catalogue, Student Subject Selection,
Missing Subject Suggestions & Attendance Coupling Test Suite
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


class SubjectCatalogueAndRequestsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(cls.tmp_dir.name, "test_catalogue.db")
        backend.init_database()

        data = fetch_olivetti_faces(shuffle=False)
        cls.enroll_a = [_olivetti_cam(data.images[0]), _olivetti_cam(data.images[1], 7, -3), _olivetti_cam(data.images[2], -5, 4)]
        cls.probe_a = [_olivetti_cam(data.images[3], 2, 0), _olivetti_cam(data.images[4], -8, 4)]
        cls.enroll_b = [_olivetti_cam(data.images[10]), _olivetti_cam(data.images[11], 6, -3), _olivetti_cam(data.images[12], -6, 3)]
        cls.probe_b = [_olivetti_cam(data.images[13], 2, 0), _olivetti_cam(data.images[14], -7, 4)]

    @classmethod
    def tearDownClass(cls):
        backend.DB_PATH = cls.orig_db_path
        cls.tmp_dir.cleanup()

    def _register_and_enroll_face(self, name, roll, email, branch, sem, sec, frames):
        ok, stu, msg = backend.register_student(
            full_name=name, roll_number=roll, email=email, phone="9876543210",
            department=branch, branch=branch, semester=sem, section=sec,
            password="Password123", confirm_password="Password123",
        )
        self.assertTrue(ok, msg)
        res_f = [face_service.validate_enrollment_frame(f) for f in frames]
        ok_t, tmpl, _, _ = face_service.build_enrollment_template(res_f)
        self.assertTrue(ok_t)
        self.assertTrue(backend.enroll_student_face(stu["id"], tmpl, sample_count=3, consent_granted=True)[0])
        return stu

    def test_complete_catalogue_and_subject_request_workflow(self):
        # ------------------------------------------------------------------
        # 1. Admin creates official subject for 3rd Year CSE, Semester 5
        # ------------------------------------------------------------------
        # Verify non-admin student/faculty CANNOT add subjects
        unauth_ok, _, _ = backend.admin_add_subject("student", "CS599", "Fake", "3rd Year", "CSE", "5")
        self.assertFalse(unauth_ok)

        ok_add, official_sid, msg_add = backend.admin_add_subject(
            actor_role="admin",
            subject_code="CS505",
            subject_name="Distributed Cloud Computing",
            academic_year="3rd Year",
            branch="CSE",
            semester="5",
            location="Lab 5C",
            subject_type="Theory",
            is_active=True,
        )
        self.assertTrue(ok_add, msg_add)

        # Register 2 students in 3rd Year CSE Sem 5 Sec A + 1 student in 2nd Year ECE Sem 3 Sec A
        stu_cse_1 = self._register_and_enroll_face("Ananya CSE", "2024CSE501", "ananya@university.edu", "CSE", "5", "A", self.enroll_a)
        stu_cse_unenrolled = self._register_and_enroll_face("Vikram Unenrolled", "2024CSE502", "vikram@university.edu", "CSE", "5", "A", self.enroll_b)
        stu_ece_2y = self._register_and_enroll_face("Neha ECE", "2025ECE301", "neha@university.edu", "ECE", "3", "A", self.enroll_a)

        # ------------------------------------------------------------------
        # 2 & 3. Matching student sees the official subject & selects/saves it
        # ------------------------------------------------------------------
        cse_matches = backend.get_student_matching_official_subjects(stu_cse_1["id"])
        self.assertIn(official_sid, [s["id"] for s in cse_matches])

        save_ok, save_msg = backend.save_student_subjects(stu_cse_1["id"], [official_sid, official_sid])  # duplicate ID deduplicated
        self.assertTrue(save_ok, save_msg)

        stats_before = backend.get_student_enrolled_subjects_with_stats(stu_cse_1["id"])
        self.assertEqual(len(stats_before), 1)
        self.assertEqual(stats_before[0]["subject_code"], "CS505")
        self.assertEqual(stats_before[0]["total_held"], 0)
        self.assertIsNone(stats_before[0]["percentage"])  # No fake percentage!

        # ------------------------------------------------------------------
        # 4. Student from 2nd Year ECE Sem 3 CANNOT see or enroll in 3rd Year CSE Sem 5 subject
        # ------------------------------------------------------------------
        ece_matches = backend.get_student_matching_official_subjects(stu_ece_2y["id"])
        self.assertNotIn(official_sid, [s["id"] for s in ece_matches])
        cross_ok, _ = backend.save_student_subjects(stu_ece_2y["id"], [official_sid])
        self.assertFalse(cross_ok)

        # ------------------------------------------------------------------
        # 5. Student suggests a missing subject -> saved as PENDING, not in official catalogue
        # ------------------------------------------------------------------
        sug_ok, req_id, sug_msg = backend.submit_subject_request(
            student_id=stu_cse_1["id"],
            suggested_subject_name="Quantum Computing Elective",
            suggested_subject_code="CS512",
            subject_type="Elective",
            branch="CSE",
            academic_year="3rd Year",
            semester="5",
            section="A",
            additional_information="New open elective for Sem 5",
        )
        self.assertTrue(sug_ok, sug_msg)
        self.assertEqual(sug_msg, "Your subject suggestion has been submitted for Admin verification.")

        # Duplicate pending suggestion blocked
        dup_sug_ok, _, _ = backend.submit_subject_request(
            stu_cse_1["id"], "Quantum Computing Elective", "CS512", "Elective", "CSE", "3rd Year", "5"
        )
        self.assertFalse(dup_sug_ok)

        # Not in official catalogue yet
        cat_now = backend.get_all_subjects_catalog(search_query="Quantum Computing Elective")
        self.assertEqual(len(cat_now), 0)

        # ------------------------------------------------------------------
        # 6, 7 & 8. Admin sees pending request & approves as new official subject
        # ------------------------------------------------------------------
        pending_reqs = backend.admin_get_subject_requests(status_filter="PENDING", branch="CSE", academic_year="3rd Year", semester="5")
        self.assertTrue(any(r["id"] == req_id for r in pending_reqs))

        # Student/faculty cannot approve subject requests
        self.assertFalse(backend.admin_approve_request_as_new_subject("student", req_id, "CS512")[0])

        app_ok, new_quantum_sid, app_msg = backend.admin_approve_request_as_new_subject(
            actor_role="admin",
            request_id=req_id,
            subject_code="CS512",
            subject_name="Quantum Computing Elective",
            subject_type="Elective",
            location="Seminar Hall C",
            reviewer_email="admin@university.edu",
        )
        self.assertTrue(app_ok, app_msg)

        # Appears in official catalogue
        cat_after = backend.get_all_subjects_catalog(search_query="Quantum Computing Elective")
        self.assertEqual(len(cat_after), 1)
        self.assertTrue(cat_after[0]["is_active"])

        # ------------------------------------------------------------------
        # 9. Student's dashboard automatically displays the approved subject!
        # ------------------------------------------------------------------
        stats_after = backend.get_student_enrolled_subjects_with_stats(stu_cse_1["id"])
        enrolled_ids = {s["id"] for s in stats_after}
        self.assertIn(official_sid, enrolled_ids)
        self.assertIn(new_quantum_sid, enrolled_ids)

        my_reqs = backend.get_student_subject_requests(stu_cse_1["id"])
        q_req = next(r for r in my_reqs if r["id"] == req_id)
        self.assertEqual(q_req["status"], "APPROVED")
        self.assertEqual(q_req["approved_subject_id"], new_quantum_sid)

        # Also test Action B (Match existing) and Action C (Reject with reason)
        _, req2_id, _ = backend.submit_subject_request(stu_cse_unenrolled["id"], "Cloud Computing Distributed", "", "Theory", "CSE", "3rd Year", "5")
        self.assertTrue(backend.admin_match_request_to_existing_subject("admin", req2_id, official_sid)[0])
        # Un-enroll stu_cse_unenrolled from official_sid for Quantum test next (stu_cse_unenrolled is NOT in new_quantum_sid!)

        _, req3_id, _ = backend.submit_subject_request(stu_cse_1["id"], "Invalid Cooking 101", "", "Theory", "CSE", "3rd Year", "5")
        self.assertTrue(backend.admin_reject_subject_request("admin", req3_id, "Not part of CSE curriculum")[0])
        r3 = next(r for r in backend.get_student_subject_requests(stu_cse_1["id"]) if r["id"] == req3_id)
        self.assertEqual(r3["status"], "REJECTED")
        self.assertEqual(r3["rejection_reason"], "Not part of CSE curriculum")

        # ------------------------------------------------------------------
        # 10 & 11. Faculty with approved assignment for Quantum Computing starts attendance;
        # ONLY enrolled student in that official subject can mark attendance!
        # ------------------------------------------------------------------
        ok_f, fac, _ = backend.register_faculty_with_assignments(
            "Prof. Quantum", "quantum.fac@university.edu", "EMP777", "9876543219", "CSE", "Password123", "Password123",
            assignments=[{"academic_year": "3rd Year", "branch": "CSE", "semester": "5", "section": "A", "subject_id": new_quantum_sid}],
        )
        self.assertTrue(ok_f)
        self.assertTrue(backend.admin_set_faculty_status("admin", fac["id"], "APPROVED")[0])
        asg_id = backend.get_faculty_assignments(fac["id"], approved_only=False)[0]["id"]
        self.assertTrue(backend.admin_set_assignment_status("admin", asg_id, "APPROVED")[0])

        st_ok, sess, eligible, _ = backend.start_assignment_attendance_session(fac["id"], asg_id, duration_minutes=15)
        self.assertTrue(st_ok)
        eligible_ids = {s["id"] for s in eligible}
        self.assertIn(stu_cse_1["id"], eligible_ids)
        self.assertNotIn(stu_cse_unenrolled["id"], eligible_ids, "Student in same class/section but NOT enrolled in this subject must NOT be eligible!")

        now_ts = int(time.time())
        _, _, _, qr_q = qr_service.generate_session_token(sess["id"], sess["session_token_hash"], 10, now_ts)

        # Unenrolled student in the SAME 3rd Year CSE Sem 5 Sec A is rejected!
        un_res = backend.verify_and_mark_face_attendance(
            stu_cse_unenrolled["id"], stu_cse_unenrolled["id"], sess["id"], qr_q, self.probe_b, client_ip="192.168.1.25", now_ts=now_ts
        )
        self.assertFalse(un_res["success"])
        self.assertIn("not enrolled", un_res["message"].lower())

        # Enrolled student succeeds!
        ok_att = backend.verify_and_mark_face_attendance(
            stu_cse_1["id"], stu_cse_1["id"], sess["id"], qr_q, self.probe_a, client_ip="192.168.1.25", now_ts=now_ts
        )
        self.assertTrue(ok_att["success"], ok_att["message"])

        # Verify real subject stats updated dynamically: 1/1 = 100.0%
        stats_final = backend.get_student_enrolled_subjects_with_stats(stu_cse_1["id"])
        q_stat = next(s for s in stats_final if s["id"] == new_quantum_sid)
        self.assertEqual(q_stat["total_held"], 1)
        self.assertEqual(q_stat["attended"], 1)
        self.assertEqual(q_stat["percentage"], 100.0)

        # Safe Delete guard: cannot delete subject with existing attendance records/sessions!
        del_fail, del_msg = backend.admin_delete_subject("admin", new_quantum_sid)
        self.assertFalse(del_fail)
        self.assertIn("deactivate", del_msg.lower())

        # Unused subject deletes safely
        _, unused_sid, _ = backend.admin_add_subject("admin", "CS598", "Unused Elective", "3rd Year", "CSE", "5")
        self.assertTrue(backend.admin_delete_subject("admin", unused_sid)[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
