"""
Focused End-to-End & Unit Test Suite for:
  Issue 1: Stage 2 QR Verification Persistence Across Stage 3 & Reruns (Security-Bound)
  Issue 2: Low-Light Face Enhancement, Uneven Shadow Recovery, EXIF Mobile Captures,
           Blur/Dark Rejections, FAR/FRR, and Liveness Integrity
"""

import io
import os
import tempfile
import time
import unittest
import uuid
import cv2
import numpy as np
from PIL import Image
from sklearn.datasets import fetch_olivetti_faces
from streamlit.testing.v1 import AppTest

import backend
import services.face_service as face_service
import services.qr_service as qr_service

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _olivetti_camera_bgr(img_2d: np.ndarray, shift_x: int = 0, shift_y: int = 0, width: int = 640, height: int = 480) -> np.ndarray:
    gray = np.clip(img_2d * 255.0, 0, 255).astype(np.uint8)
    face_bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    face_bgr = cv2.resize(face_bgr, (240, 240), interpolation=cv2.INTER_CUBIC)
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    grad = np.linspace(92, 146, width, dtype=np.uint8)
    canvas[:] = grad[None, :, None]
    y0 = max(0, (height - 240) // 2 + shift_y)
    x0 = max(0, (width - 240) // 2 + shift_x)
    canvas[y0:y0 + 240, x0:x0 + 240] = face_bgr
    return canvas


def _make_dim_indoor(bgr: np.ndarray, scale: float = 0.22, add_noise_sigma: float = 2.0) -> np.ndarray:
    """Simulates dim indoor smartphone camera capture (mean intensity ~20-26)."""
    rng = np.random.default_rng(42)
    dim = bgr.astype(np.float32) * scale
    noise = rng.normal(0.0, add_noise_sigma, size=dim.shape).astype(np.float32)
    return np.clip(dim + noise, 0, 255).astype(np.uint8)


def _make_uneven_lit(bgr: np.ndarray) -> np.ndarray:
    """Simulates strong side lighting: left half dim shadow (0.24x), right half bright window (1.18x)."""
    h, w = bgr.shape[:2]
    ramp = np.linspace(0.24, 1.18, w, dtype=np.float32)[None, :, None]
    return np.clip(bgr.astype(np.float32) * ramp, 0, 255).astype(np.uint8)


def _encode_exif_rotated_jpeg(bgr: np.ndarray, exif_orientation: int, target_size=(1600, 1200)) -> bytes:
    """
    Encodes a mobile-resolution JPEG whose pixel buffer is stored un-upright and tagged
    with EXIF Orientation (6 = iPhone 90 CW / 8 = Android 270 CW), mimicking real phone captures.
    """
    upscaled = cv2.resize(bgr, target_size, interpolation=cv2.INTER_CUBIC)
    rgb_upright = cv2.cvtColor(upscaled, cv2.COLOR_BGR2RGB)
    pil_upright = Image.fromarray(rgb_upright)
    if exif_orientation == 6:
        stored_img = pil_upright.rotate(90, expand=True)
    elif exif_orientation == 8:
        stored_img = pil_upright.rotate(270, expand=True)
    else:
        stored_img = pil_upright
    exif = Image.Exif()
    exif[274] = exif_orientation  # 0x0112 Orientation tag
    buf = io.BytesIO()
    stored_img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


class QrPersistenceAndLowLightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(cls.tmp_dir.name, "qr_lowlight_test.db")
        backend.init_database()

        data = fetch_olivetti_faces(shuffle=False)
        # Subject 0 (images 0..9) -> Registered Student A
        cls.stu_a_enroll = [
            _olivetti_camera_bgr(data.images[0], shift_x=0, shift_y=0),
            _olivetti_camera_bgr(data.images[1], shift_x=7, shift_y=-4),
            _olivetti_camera_bgr(data.images[2], shift_x=-6, shift_y=4),
        ]
        cls.stu_a_normal = [
            _olivetti_camera_bgr(data.images[3], shift_x=2, shift_y=0),
            _olivetti_camera_bgr(data.images[4], shift_x=-3, shift_y=2),
        ]
        # Distinct unknown/impostor subjects (1, 2, 3)
        cls.impostors = [
            [_olivetti_camera_bgr(data.images[10], shift_x=0, shift_y=0), _olivetti_camera_bgr(data.images[11], shift_x=5, shift_y=-3)],
            [_olivetti_camera_bgr(data.images[20], shift_x=0, shift_y=0), _olivetti_camera_bgr(data.images[21], shift_x=5, shift_y=-3)],
            [_olivetti_camera_bgr(data.images[30], shift_x=0, shift_y=0), _olivetti_camera_bgr(data.images[31], shift_x=5, shift_y=-3)],
        ]

        # Build enrolled template for Subject 0
        fr = [face_service.validate_enrollment_frame(f) for f in cls.stu_a_enroll]
        ok_t, tmpl, _, msg_t = face_service.build_enrollment_template(fr)
        assert ok_t, f"Template failed: {msg_t}"
        cls.stu_a_template = tmpl

    @classmethod
    def tearDownClass(cls):
        backend.DB_PATH = cls.orig_db_path
        cls.tmp_dir.cleanup()

    def _create_student_and_session(self, enroll_face: bool = True, create_session: bool = True):
        tag = uuid.uuid4().hex[:6]
        ok, stu, msg = backend.register_student(
            f"QR Test Student {tag}", f"26QR{tag.upper()}", f"qr_{tag}@iiitnr.edu.in",
            "9876543210", "CSE", "CSE", "5", "A", "Password123", "Password123", academic_year="3rd Year",
        )
        self.assertTrue(ok, msg)
        if enroll_face:
            ok_e, msg_e = backend.enroll_student_face(stu["id"], self.stu_a_template, sample_count=3, consent_granted=True)
            self.assertTrue(ok_e, msg_e)
        subs = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        cloud_sub = next(s for s in subs if s["subject_name"] == "Cloud Computing")
        sess = None
        if create_session:
            sess = backend.create_faculty_session(
                "fac_01", "Dr. Marcus Vance", cloud_sub["id"], f"QR Session {tag}", 15, ["QR"],
                class_section="Section A", section="A", qr_interval_seconds=10,
            )
        return stu, cloud_sub, sess

    # =========================================================================
    # ISSUE 1 TESTS: STAGE 2 QR STATE PERSISTENCE & SECURITY BINDING
    # =========================================================================

    def test_01_qr_expired_before_scan_rejected(self):
        stu, _, sess = self._create_student_and_session()
        t_qr = 1_760_000_000
        _, _, _, qr_payload = qr_service.generate_qr_image(
            sess["id"], sess["subject_name"], sess["session_token_hash"], 10, now_ts=t_qr
        )
        # Scan occurs 25 seconds later -> expired BEFORE Stage 2 validation!
        res = backend.complete_stage2_qr_verification(stu["id"], sess["id"], qr_payload, now_ts=t_qr + 25)
        self.assertFalse(res["success"])
        self.assertIsNone(res["grant"])
        self.assertIn("expired", res["message"].lower())

        # Direct attendance submission with expired QR without Stage 2 grant also fails
        att = backend.verify_and_mark_face_attendance(
            stu["id"], stu["id"], sess["id"], qr_payload, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_qr + 25,
        )
        self.assertFalse(att["success"])

    def test_02_qr_expires_during_stage3_still_allows_attendance_and_blocks_cross_use(self):
        stu_a, _, sess1 = self._create_student_and_session()
        stu_b, _, sess2 = self._create_student_and_session()

        t_scan = int(time.time())
        _, _, _, qr1 = qr_service.generate_qr_image(
            sess1["id"], sess1["subject_name"], sess1["session_token_hash"], 10, now_ts=t_scan
        )
        # Stage 2 validates inside active 10s slot
        s2 = backend.complete_stage2_qr_verification(stu_a["id"], sess1["id"], qr1, now_ts=t_scan)
        self.assertTrue(s2["success"], s2["message"])
        grant_token = s2["grant"]["grant_token"]

        # Security checks before completion:
        # 5a. Different student (stu_b) CANNOT reuse stu_a's Stage 2 grant
        cross_stu = backend.verify_and_mark_face_attendance(
            stu_b["id"], stu_b["id"], sess1["id"], qr1, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 30, stage2_grant=grant_token,
        )
        self.assertFalse(cross_stu["success"])
        self.assertIn("another student", cross_stu["message"].lower())

        # 5b. Different session (sess2) CANNOT reuse sess1's Stage 2 grant
        cross_sess = backend.verify_and_mark_face_attendance(
            stu_a["id"], stu_a["id"], sess2["id"], qr1, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 30, stage2_grant=grant_token,
        )
        self.assertFalse(cross_sess["success"])

        # 5c. Forged grant rejected
        forged = backend.verify_and_mark_face_attendance(
            stu_a["id"], stu_a["id"], sess1["id"], qr1, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 30, stage2_grant=grant_token[:-4] + "0000",
        )
        self.assertFalse(forged["success"])

        # 3. 45 seconds elapse while student A captures Stage 3 face frames (well past 10s QR window!):
        #    Stage 3 attendance MUST STILL SUCCEED!
        ok_res = backend.verify_and_mark_face_attendance(
            stu_a["id"], stu_a["id"], sess1["id"], qr1, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 45, stage2_grant=grant_token,
        )
        self.assertTrue(ok_res["success"], ok_res["message"])

        # 7. After successful attendance submission, same grant/QR cannot be replayed
        replay = backend.verify_and_mark_face_attendance(
            stu_a["id"], stu_a["id"], sess1["id"], qr1, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 50, stage2_grant=grant_token,
        )
        self.assertFalse(replay["success"])

    def test_03_attempt_cancellation_and_streamlit_reruns_user_switch(self):
        stu_a, _, sess = self._create_student_and_session()
        stu_b, _, _ = self._create_student_and_session(create_session=False)

        t_scan = int(time.time())
        _, _, _, qr_payload = qr_service.generate_qr_image(
            sess["id"], sess["subject_name"], sess["session_token_hash"], 10, now_ts=t_scan
        )
        s2 = backend.complete_stage2_qr_verification(stu_a["id"], sess["id"], qr_payload, now_ts=t_scan)
        self.assertTrue(s2["success"])
        grant = s2["grant"]

        # Load pages/student.py via AppTest with Stage 1 & Stage 2 already passed for stu_a
        at = AppTest.from_file(os.path.join(ROOT_DIR, "pages/student.py"), default_timeout=15)
        at.session_state["logged_in"] = True
        at.session_state["role"] = "student"
        at.session_state["user_id"] = stu_a["id"]
        at.session_state["name"] = stu_a["full_name"]
        at.session_state["email"] = stu_a["email"]
        at.session_state["roll_no"] = stu_a["roll_number"]
        at.session_state["_stu_portal_owner"] = stu_a["id"]
        at.session_state[f"wifi_res_{stu_a['id']}_{sess['id']}"] = {"authorized": True, "campus_name": "Campus Wi-Fi", "message": "OK"}
        at.session_state[f"qr_verified_{stu_a['id']}_{sess['id']}"] = {
            "qr_payload": qr_payload,
            "grant_token": grant["grant_token"],
            "attempt_id": grant["attempt_id"],
            "student_id": stu_a["id"],
            "session_id": sess["id"],
            "validated_at": grant["validated_at"],
        }
        at.run()
        self.assertFalse(at.exception)

        # Simulated Streamlit rerun during Stage 3 MUST preserve Stage 2 completion & stay in Stage 3
        at.run()
        self.assertFalse(at.exception)
        md_joined = "\n".join(m.value for m in at.markdown)
        self.assertIn("STEP 2 COMPLETE", md_joined)
        self.assertIn("Liveness Frame 1 of 2", "\n".join(i.value for i in at.info))

        # Switching user to stu_b in same browser session wipes stu_a's Stage 2 state cleanly
        at.session_state["user_id"] = stu_b["id"]
        at.session_state["name"] = stu_b["full_name"]
        at.session_state["email"] = stu_b["email"]
        at.session_state["roll_no"] = stu_b["roll_number"]
        at.run()
        self.assertFalse(at.exception)
        self.assertNotIn(f"qr_verified_{stu_a['id']}_{sess['id']}", at.session_state)
        self.assertNotIn("STEP 2 COMPLETE", "\n".join(m.value for m in at.markdown))

        # Test cancellation on stu_a's active session -> clears state AND revokes grant server-side
        at2 = AppTest.from_file(os.path.join(ROOT_DIR, "pages/student.py"), default_timeout=15)
        at2.session_state["logged_in"] = True
        at2.session_state["role"] = "student"
        at2.session_state["user_id"] = stu_a["id"]
        at2.session_state["name"] = stu_a["full_name"]
        at2.session_state["email"] = stu_a["email"]
        at2.session_state["roll_no"] = stu_a["roll_number"]
        at2.session_state["_stu_portal_owner"] = stu_a["id"]
        at2.session_state[f"wifi_res_{stu_a['id']}_{sess['id']}"] = {"authorized": True, "campus_name": "Campus Wi-Fi", "message": "OK"}
        at2.session_state[f"qr_verified_{stu_a['id']}_{sess['id']}"] = {
            "qr_payload": qr_payload,
            "grant_token": grant["grant_token"],
            "attempt_id": grant["attempt_id"],
            "student_id": stu_a["id"],
            "session_id": sess["id"],
            "validated_at": grant["validated_at"],
        }
        at2.run()
        cancel_btn = next((b for b in at2.button if "Cancel Attendance Attempt" in (b.label or "")), None)
        self.assertIsNotNone(cancel_btn, "Expected Cancel Attendance Attempt button in Stage 3")
        cancel_btn.click()
        at2.run()
        self.assertNotIn(f"qr_verified_{stu_a['id']}_{sess['id']}", at2.session_state)
        cancelled_use = backend.verify_and_mark_face_attendance(
            stu_a["id"], stu_a["id"], sess["id"], qr_payload, self.stu_a_normal,
            client_ip="127.0.0.1", now_ts=t_scan + 15, stage2_grant=grant["grant_token"],
        )
        self.assertFalse(cancelled_use["success"])
        self.assertEqual(cancelled_use["error_code"], "STAGE2_GRANT_REVOKED")

    # =========================================================================
    # ISSUE 2 TESTS: LOW-LIGHT ENHANCEMENT, MOBILE EXIF, FAR/FRR & LIVENESS
    # =========================================================================

    def test_04_face_recognition_normal_dim_uneven_and_mobile_iphone_android(self):
        # 1. Normal lighting
        res_norm = face_service.verify_live_face(self.stu_a_normal, self.stu_a_template)
        self.assertTrue(res_norm["matched"], res_norm["message"])
        self.assertGreaterEqual(res_norm["similarity"], face_service.DEFAULT_MATCH_THRESHOLD)

        # 2. Dim indoor lighting (mean intensity ~22, far darker than raw threshold 35)
        dim_frames = [_make_dim_indoor(f, scale=0.22) for f in self.stu_a_normal]
        res_dim = face_service.verify_live_face(dim_frames, self.stu_a_template)
        self.assertTrue(res_dim["matched"], f"Dim indoor lighting failed: {res_dim['message']} (sim={res_dim['similarity']})")
        self.assertGreaterEqual(res_dim["similarity"], face_service.DEFAULT_MATCH_THRESHOLD)

        # 3. Uneven shadow lighting (left shaded, right bright)
        uneven_frames = [_make_uneven_lit(f) for f in self.stu_a_normal]
        res_uneven = face_service.verify_live_face(uneven_frames, self.stu_a_template)
        self.assertTrue(res_uneven["matched"], f"Uneven lighting failed: {res_uneven['message']}")

        # 4. iPhone-style EXIF Orientation=6 (90 deg) dim capture at high mobile resolution
        iphone_frames = [_encode_exif_rotated_jpeg(_make_dim_indoor(f, scale=0.30), exif_orientation=6) for f in self.stu_a_normal]
        res_iphone = face_service.verify_live_face(iphone_frames, self.stu_a_template)
        self.assertTrue(res_iphone["matched"], f"iPhone EXIF capture failed: {res_iphone['message']}")

        # 5. Android-style EXIF Orientation=8 (270 deg) uneven-lit capture
        android_frames = [_encode_exif_rotated_jpeg(_make_uneven_lit(f), exif_orientation=8, target_size=(1920, 1440)) for f in self.stu_a_normal]
        res_android = face_service.verify_live_face(android_frames, self.stu_a_template)
        self.assertTrue(res_android["matched"], f"Android EXIF capture failed: {res_android['message']}")

    def test_05_unknown_rejection_blurry_dark_liveness_far_frr(self):
        # 6 & 9. Unknown faces MUST be rejected under normal, dim, and uneven lighting (FAR = 0)
        for idx, imp_frames in enumerate(self.impostors):
            r_n = face_service.verify_live_face(imp_frames, self.stu_a_template)
            self.assertFalse(r_n["matched"], f"Impostor {idx} falsely accepted under normal light (sim={r_n['similarity']})")

            imp_dim = [_make_dim_indoor(f, scale=0.24) for f in imp_frames]
            r_d = face_service.verify_live_face(imp_dim, self.stu_a_template)
            self.assertFalse(r_d["matched"], f"Impostor {idx} falsely accepted under dim light (sim={r_d['similarity']})")

            imp_un = [_make_uneven_lit(f) for f in imp_frames]
            r_u = face_service.verify_live_face(imp_un, self.stu_a_template)
            self.assertFalse(r_u["matched"], f"Impostor {idx} falsely accepted under uneven light (sim={r_u['similarity']})")

        # 7. Extremely dark pitch-black image & severely blurred face rejected with helpful messages
        pitch_dark = np.full((480, 640, 3), 2, dtype=np.uint8)
        res_dark = face_service.verify_live_face([pitch_dark], self.stu_a_template)
        self.assertFalse(res_dark["matched"])
        self.assertIn("too dark", res_dark["message"].lower())

        blurry_dim = [cv2.GaussianBlur(_make_dim_indoor(f, scale=0.35), (27, 27), 9.0) for f in self.stu_a_normal]
        res_blur = face_service.verify_live_face(blurry_dim, self.stu_a_template)
        self.assertFalse(res_blur["matched"])
        self.assertIn(res_blur["error_code"], ("QUALITY_FAILED", "NO_FACE"))

        # 8. Liveness anti-spoofing STILL rejects identical static replay even on dim enhanced frames!
        dim_static = _make_dim_indoor(self.stu_a_normal[0], scale=0.25)
        res_static = face_service.verify_live_face([dim_static, dim_static.copy()], self.stu_a_template)
        self.assertFalse(res_static["matched"])
        self.assertEqual(res_static["error_code"], "LIVENESS_FAILED")
        self.assertIn("static", res_static["message"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
