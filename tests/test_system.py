"""
AttendEase - End-to-End Verification Suite (13 Required Scenarios)
Uses real OpenCV YuNet + SFace ONNX models, real Fernet encryption,
PBKDF2 password hashing, real dynamic 10s HMAC QR image encoding/decoding,
and real CIDR network validation against an isolated test SQLite database.
"""

import os
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np
from sklearn.datasets import fetch_olivetti_faces

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import backend
import services.crypto_service as crypto_service
import services.face_service as face_service
import services.qr_service as qr_service


def _olivetti_to_camera_bgr(face_gray_64: np.ndarray, shift_x: int = 0, shift_y: int = 0) -> np.ndarray:
    """
    Converts a 64x64 Olivetti real human face into a 480x640 realistic camera frame
    with centered positioning and optional subtle head shift for liveness frames.
    """
    face_240 = cv2.resize((face_gray_64 * 255).astype(np.uint8), (240, 240), interpolation=cv2.INTER_CUBIC)
    face_bgr = cv2.cvtColor(face_240, cv2.COLOR_GRAY2BGR)
    # Create clean neutral studio background (480x640)
    canvas = np.full((480, 640, 3), 215, dtype=np.uint8)
    # Add subtle natural background gradient
    grad = np.linspace(195, 230, 640, dtype=np.uint8)[None, :, None]
    canvas[:] = grad

    y0 = max(0, 120 + shift_y)
    x0 = max(0, 200 + shift_x)
    canvas[y0:y0 + 240, x0:x0 + 240] = face_bgr
    return canvas


class AttendEaseEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(cls.tmp_dir.name, "test_attendance.db")
        backend.init_database()

        data = fetch_olivetti_faces(shuffle=False)
        # Subject 0 (images 0..9) -> Enrolled Student
        # Subject 1 (images 10..19) -> Different Person (Impostor)
        cls.student_frames_enroll = [
            _olivetti_to_camera_bgr(data.images[0], shift_x=0, shift_y=0),
            _olivetti_to_camera_bgr(data.images[1], shift_x=8, shift_y=-4),
            _olivetti_to_camera_bgr(data.images[2], shift_x=-6, shift_y=4),
        ]
        cls.student_probe_live = [
            _olivetti_to_camera_bgr(data.images[3], shift_x=2, shift_y=0),
            _olivetti_to_camera_bgr(data.images[4], shift_x=-10, shift_y=5),
        ]
        cls.other_person_probe = [
            _olivetti_to_camera_bgr(data.images[10], shift_x=0, shift_y=0),
            _olivetti_to_camera_bgr(data.images[11], shift_x=9, shift_y=-4),
        ]
        cls.blank_frame = np.full((480, 640, 3), 180, dtype=np.uint8)

        # Two distinct faces side-by-side in one camera frame
        multi = np.full((480, 640, 3), 210, dtype=np.uint8)
        f_a = cv2.resize((data.images[0] * 255).astype(np.uint8), (220, 220))
        f_b = cv2.resize((data.images[10] * 255).astype(np.uint8), (220, 220))
        multi[130:350, 60:280] = cv2.cvtColor(f_a, cv2.COLOR_GRAY2BGR)
        multi[130:350, 360:580] = cv2.cvtColor(f_b, cv2.COLOR_GRAY2BGR)
        cls.multi_face_frame = multi

    @classmethod
    def tearDownClass(cls):
        backend.DB_PATH = cls.orig_db_path
        cls.tmp_dir.cleanup()

    def test_full_13_scenarios(self):
        # ------------------------------------------------------------------
        # Scenario 1: New student registration (PBKDF2 hashed password)
        # ------------------------------------------------------------------
        ok, stu_user, msg = backend.register_student(
            full_name="Priya Sharma",
            roll_number="2026CS777",
            email="priya.sharma@university.edu",
            phone="+91 9876543210",
            department="Computer Science & Engineering",
            branch="CSE",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
            selected_subject_ids=["sub_cs301"],
        )
        self.assertTrue(ok, f"Scenario 1 failed: {msg}")
        student_id = stu_user["id"]

        # Verify password is NOT stored plaintext and authenticates via PBKDF2
        conn = backend.get_db_connection()
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (student_id,)).fetchone()
        conn.close()
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertNotIn("Password123", row["password_hash"])
        auth_ok, auth_user, _ = backend.authenticate_user("priya.sharma@university.edu", "Password123")
        self.assertTrue(auth_ok)
        self.assertEqual(auth_user["roll_number"], "2026CS777")

        # ------------------------------------------------------------------
        # Scenario 2: Duplicate roll number registration -> rejected
        # ------------------------------------------------------------------
        dup_ok, _, dup_msg = backend.register_student(
            full_name="Other Student",
            roll_number="2026CS777",
            email="other.student@university.edu",
            phone="9998887776",
            department="Computer Science & Engineering",
            branch="CS",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
            selected_subject_ids=["sub_cs301"],
        )
        self.assertFalse(dup_ok)
        self.assertIn("unique", dup_msg.lower())

        # ------------------------------------------------------------------
        # Scenario 4: Face enrollment with no face visible -> rejected
        # ------------------------------------------------------------------
        no_face_res = face_service.validate_enrollment_frame(self.blank_frame)
        self.assertFalse(no_face_res["ok"])
        self.assertEqual(no_face_res["error_code"], "NO_FACE")

        # ------------------------------------------------------------------
        # Scenario 5: Face enrollment with multiple faces -> rejected
        # ------------------------------------------------------------------
        multi_res = face_service.validate_enrollment_frame(self.multi_face_frame, require_centered=False)
        self.assertFalse(multi_res["ok"])
        self.assertEqual(multi_res["error_code"], "MULTIPLE_FACES")
        self.assertGreaterEqual(multi_res["face_count"], 2)

        # ------------------------------------------------------------------
        # Scenario 3: Successful multi-frame face enrollment (encrypted)
        # ------------------------------------------------------------------
        frame_results = [face_service.validate_enrollment_frame(img) for img in self.student_frames_enroll]
        for idx, fr in enumerate(frame_results):
            self.assertTrue(fr["ok"], f"Enrollment frame {idx} failed: {fr['message']}")

        tmpl_ok, template_vec, consistency, tmpl_msg = face_service.build_enrollment_template(frame_results)
        self.assertTrue(tmpl_ok, f"Template build failed: {tmpl_msg}")
        self.assertEqual(template_vec.shape, (128,))
        self.assertGreater(consistency, 0.40)

        enr_ok, enr_msg = backend.enroll_student_face(
            student_id=student_id,
            template_embedding=template_vec,
            sample_count=len(frame_results),
            consent_granted=True,
        )
        self.assertTrue(enr_ok)
        self.assertEqual(enr_msg, "Face Registration Successful!")

        # Verify embedding is encrypted in DB and never exposed via get_student_profile
        safe_prof = backend.get_student_profile(student_id)
        self.assertTrue(safe_prof["face_enrolled"])
        self.assertNotIn("face_embedding", safe_prof)
        self.assertNotIn("face_embedding", safe_prof["face_status"])

        # ------------------------------------------------------------------
        # Faculty creates live attendance session (10s dynamic QR, Section A)
        # ------------------------------------------------------------------
        sess = backend.create_faculty_session(
            faculty_id="fac_01",
            faculty_name="Dr. Marcus Vance",
            subject_id="sub_cs301",
            topic="Biometric Vision Lecture",
            duration_minutes=15,
            allowed_methods=["Academic Wi-Fi + Dynamic QR + Live Face Scan"],
            class_section="A",
            qr_interval_seconds=10,
        )
        sess_id = sess["id"]
        now_ts = int(time.time())

        # Generate dynamic QR image & decode it via OpenCV QRCodeDetector
        qr_img, _, _, full_qr_payload = qr_service.generate_qr_image(
            session_id=sess_id,
            session_name=sess["subject_name"],
            session_token_hash=sess["session_token_hash"],
            interval_seconds=10,
            now_ts=now_ts,
        )
        decoded_qr = qr_service.decode_qr_from_image(qr_img)
        self.assertEqual(decoded_qr, full_qr_payload)

        # ------------------------------------------------------------------
        # Scenario 8: Expired QR code (from 30 seconds ago) -> rejected
        # ------------------------------------------------------------------
        _, _, _, expired_qr_payload = qr_service.generate_session_token(
            session_id=sess_id,
            session_token_hash=sess["session_token_hash"],
            interval_seconds=10,
            now_ts=now_ts - 30,
        )
        exp_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=expired_qr_payload,
            probe_frames=self.student_probe_live,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(exp_res["success"])
        self.assertEqual(exp_res["error_code"], "QR_INVALID_OR_EXPIRED")
        self.assertIn("expired", exp_res["message"].lower())

        # ------------------------------------------------------------------
        # Scenario 9: Invalid QR code -> rejected
        # ------------------------------------------------------------------
        inv_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=f"AE:{sess_id}:{now_ts // 10}:deadbeef0000",
            probe_frames=self.student_probe_live,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(inv_res["success"])
        self.assertEqual(inv_res["error_code"], "QR_INVALID_OR_EXPIRED")

        # ------------------------------------------------------------------
        # Scenario 10: Attendance attempt from unauthorized network -> rejected
        # ------------------------------------------------------------------
        unauth_net_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=self.student_probe_live,
            client_ip="8.8.8.8",  # Off-campus public IP
            now_ts=now_ts,
        )
        self.assertFalse(unauth_net_res["success"])
        self.assertEqual(unauth_net_res["error_code"], "UNAUTHORIZED_NETWORK")

        # ------------------------------------------------------------------
        # Scenario 12: Camera permission denied (None / empty frames)
        # ------------------------------------------------------------------
        cam_denied_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=None,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(cam_denied_res["success"])
        self.assertEqual(cam_denied_res["error_code"], "CAMERA_UNAVAILABLE")

        # Test safe alternative request submission
        alt_ok, _ = backend.submit_manual_verification_request(
            student_id, "Priya Sharma", sess_id, "Camera permission denied"
        )
        self.assertTrue(alt_ok)

        # ------------------------------------------------------------------
        # Scenario 7 & 13: Different person's face -> Verification Failed!
        # ------------------------------------------------------------------
        impostor_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=self.other_person_probe,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(impostor_res["success"])
        self.assertEqual(impostor_res["message"], "Face Verification Failed. Please Try Again.")
        self.assertLess(impostor_res["face_result"]["similarity"], face_service.DEFAULT_MATCH_THRESHOLD)

        # Also verify anti-spoofing blocks identical frozen frame replay
        replay_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=[self.student_probe_live[0], self.student_probe_live[0].copy()],
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(replay_res["success"])
        self.assertEqual(replay_res["error_code"], "LIVENESS_FAILED")

        # Also verify proxy submission for another student ID is blocked
        proxy_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id="stu_01",
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=self.student_probe_live,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertFalse(proxy_res["success"])
        self.assertEqual(proxy_res["error_code"], "IDENTITY_MISMATCH")

        # ------------------------------------------------------------------
        # Scenario 6: Successful attendance with registered student -> PRESENT!
        # ------------------------------------------------------------------
        ok_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=decoded_qr,
            probe_frames=self.student_probe_live,
            client_ip="192.168.1.42",
            now_ts=now_ts,
        )
        self.assertTrue(ok_res["success"], f"Scenario 6 failed: {ok_res['message']}")
        self.assertEqual(ok_res["message"], "Attendance Marked Successfully!")
        self.assertEqual(ok_res["record"]["attendance_status"], "PRESENT")
        self.assertEqual(ok_res["record"]["student_id"], student_id)
        self.assertEqual(ok_res["record"]["subject_id"], "sub_cs301")
        self.assertEqual(ok_res["record"]["faculty_id"], "fac_01")
        self.assertGreaterEqual(ok_res["face_result"]["similarity"], face_service.DEFAULT_MATCH_THRESHOLD)

        # The verified write is visible to the student history, faculty roster,
        # session breakdown, and subject-level attendance calculation.
        student_history = backend.get_student_attendance(student_id)
        self.assertTrue(any(r["session_id"] == sess_id and r["status"] == "present" for r in student_history))
        faculty_roster = backend.get_session_roster(sess_id)
        self.assertTrue(any(r["student_id"] == student_id for r in faculty_roster))
        self.assertEqual(backend.get_session_attendance_breakdown(sess_id)["present_count"], 1)
        subject_stats = backend.get_student_enrolled_subjects_with_stats(student_id)
        checked_subject = next(s for s in subject_stats if s["id"] == "sub_cs301")
        self.assertEqual(checked_subject["attended"], 1)
        self.assertTrue(any(s["id"] == sess_id for s in backend.get_all_sessions(faculty_id="fac_01")))

        # ------------------------------------------------------------------
        # Scenario 11: Duplicate attendance attempt -> rejected!
        # ------------------------------------------------------------------
        # Even with a brand-new QR slot from 10s later, duplicate attendance must be blocked
        _, _, _, fresh_qr_later = qr_service.generate_session_token(
            session_id=sess_id,
            session_token_hash=sess["session_token_hash"],
            interval_seconds=10,
            now_ts=now_ts + 10,
        )
        dup_att_res = backend.verify_and_mark_face_attendance(
            authenticated_student_id=student_id,
            submitted_student_id=student_id,
            session_id=sess_id,
            qr_payload=fresh_qr_later,
            probe_frames=self.student_probe_live,
            client_ip="192.168.1.42",
            now_ts=now_ts + 10,
        )
        self.assertFalse(dup_att_res["success"])
        self.assertIn("duplicate", dup_att_res["message"].lower())

        # Verify biometric data deletion works cleanly
        del_ok, _ = backend.delete_student_biometric_data(student_id)
        self.assertTrue(del_ok)
        self.assertFalse(backend.get_face_enrollment_status(student_id)["enrolled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
