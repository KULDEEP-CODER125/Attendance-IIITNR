"""
AttendEase - Complete Audit Test Suite (Phases 3-14)
Covers isolated DB tests, exact attendance percentage calculations, role-based
security/ownership guards, voice/geo/crypto/network/face service edge cases,
and live Streamlit AppTest page rendering + DeltaGenerator regression checks.
"""

import io
import os
import tempfile
import unittest
import uuid
import wave
import cv2
import numpy as np
from streamlit.testing.v1 import AppTest

import backend
import services.crypto_service as crypto_service
import services.face_service as face_service
import services.geo_service as geo_service
import services.network_service as network_service
import services.voice_service as voice_service


ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class AttendEaseCompleteAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(cls.tmp_dir.name, "audit_test.db")
        backend.init_database()

    @classmethod
    def tearDownClass(cls):
        backend.DB_PATH = cls.orig_db_path
        cls.tmp_dir.cleanup()

    def _new_student(self, branch: str, year: str, semester: str, sec: str = "A"):
        tag = uuid.uuid4().hex[:6]
        return backend.register_student(
            full_name=f"Audit {branch} S{semester} {tag}",
            roll_number=f"26{branch}{semester}{tag.upper()}",
            email=f"audit_{branch.lower()}_{semester}_{tag}@iiitnr.edu.in",
            phone="9876543210",
            department=branch,
            branch=branch,
            semester=semester,
            section=sec,
            password="Password123",
            confirm_password="Password123",
            academic_year=year,
        )

    def test_01_attendance_percentage_formulas_and_zero_classes_rule(self):
        cases = [
            # (attended_count, held_count, expected_pct, expected_status)
            (0, 0, None, "No Records"),
            (15, 20, 75.0, "Safe"),
            (13, 18, 72.2, "Warning"),
            (20, 20, 100.0, "Safe"),
            (0, 10, 0.0, "Warning"),
        ]
        for idx, (att_cnt, held_cnt, exp_pct, exp_stat) in enumerate(cases):
            sec_tag = f"F{idx}"
            ok, stu, msg = self._new_student("CSE", "3rd Year", "5", sec=sec_tag)
            self.assertTrue(ok, msg)
            subs = backend.get_student_enrolled_subjects_with_stats(stu["id"])
            cloud_sub = next(s for s in subs if s["subject_name"] == "Cloud Computing")

            for s_idx in range(held_cnt):
                sess = backend.create_faculty_session(
                    "fac_01", "Dr. Marcus Vance", cloud_sub["id"],
                    f"Formula Session {idx}-{s_idx}", 15, ["QR"],
                    class_section=f"Section {sec_tag}", section=sec_tag,
                )
                if s_idx < att_cnt:
                    self.assertTrue(
                        backend.manual_mark_student(sess["id"], stu["id"], stu["full_name"], "present", actor_faculty_id="fac_01")
                    )
                else:
                    self.assertTrue(
                        backend.manual_mark_student(sess["id"], stu["id"], stu["full_name"], "absent", actor_faculty_id="fac_01")
                    )

            after = next(
                s for s in backend.get_student_enrolled_subjects_with_stats(stu["id"])
                if s["id"] == cloud_sub["id"]
            )
            self.assertEqual(after["attended"], att_cnt)
            self.assertEqual(after["total_held"], held_cnt)
            self.assertEqual(after["percentage"], exp_pct)
            self.assertEqual(after["attendance_status"], exp_stat)

    def test_02_curriculum_phase4_all_seven_targets(self):
        targets = [
            ("CSE", "2nd Year", "3", "Operating Systems"),
            ("CSE", "3rd Year", "5", "Cloud Computing"),
            ("DSAI", "2nd Year", "4", "AI Foundations"),
            ("DSAI", "3rd Year", "5", "Natural Language Processing"),
            ("ECE", "2nd Year", "3", "Electromagnetic Field Theory"),
            ("ECE", "2nd Year", "4", "FPGA-based System Design"),
            ("ECE", "3rd Year", "5", "VLSI Design and IC Technology"),
        ]
        for br, yr, sem, expected_course in targets:
            ok, stu, msg = self._new_student(br, yr, sem)
            self.assertTrue(ok, msg)
            subs = backend.get_student_enrolled_subjects_with_stats(stu["id"])
            self.assertTrue(len(subs) >= 8, f"Expected >= 8 subjects for {br} S{sem}")
            self.assertIn(expected_course, [s["subject_name"] for s in subs])
            self.assertTrue(all(s["branch"] == br and str(s["semester"]) == sem for s in subs))

    def test_03_security_authorization_and_cross_faculty_isolation(self):
        # 1. Fail-closed network config checks (default/omitted role, student, faculty rejected; admin succeeds)
        ok_net_default, _ = backend.update_network_config("HackNet", "0.0.0.0/0", "", True)
        self.assertFalse(ok_net_default, "Omitted actor_role MUST default to unauthorized and be rejected!")
        ok_net_stu, _ = backend.update_network_config("HackNet", "0.0.0.0/0", "", True, actor_role="student")
        self.assertFalse(ok_net_stu)
        ok_net_fac, _ = backend.update_network_config("HackNet", "0.0.0.0/0", "", True, actor_role="faculty")
        self.assertFalse(ok_net_fac)
        ok_net_adm, _ = backend.update_network_config(
            "University Academic Wi-Fi",
            network_service.DEFAULT_ALLOWED_CIDRS,
            network_service.DEFAULT_ALLOWED_GATEWAYS,
            True,
            updated_by="admin@university.edu",
            actor_role="admin",
        )
        self.assertTrue(ok_net_adm)

        # 2. Password hashed using PBKDF2, never plaintext
        conn = backend.get_db_connection()
        row = conn.execute("SELECT password_hash FROM users WHERE email = 'alex.rivera@university.edu'").fetchone()
        conn.close()
        self.assertTrue(row["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertNotIn("alex123", row["password_hash"])

        # 3. Cross-faculty session ownership & fail-closed end_faculty_session enforcement
        ok_s, stu, _ = self._new_student("CSE", "3rd Year", "5", sec="A")
        self.assertTrue(ok_s)
        subs = backend.get_student_enrolled_subjects_with_stats(stu["id"])
        cloud_sub = next(s for s in subs if s["subject_name"] == "Cloud Computing")

        sess = backend.create_faculty_session(
            "fac_01", "Dr. Marcus Vance", cloud_sub["id"], "Owned Session", 15, ["QR"],
            class_section="Section A", section="A",
        )
        # Missing role/identity, invalid roles, missing faculty_id, and other faculty MUST all be rejected
        self.assertFalse(backend.end_faculty_session(sess["id"]))
        self.assertFalse(backend.end_faculty_session(sess["id"], actor_role="faculty"))
        self.assertFalse(backend.end_faculty_session(sess["id"], actor_faculty_id="", actor_role="faculty"))
        self.assertFalse(backend.end_faculty_session(sess["id"], actor_faculty_id="fac_01"))  # default actor_role is unauthorized
        self.assertFalse(backend.end_faculty_session(sess["id"], actor_faculty_id=stu["id"], actor_role="student"))
        self.assertFalse(backend.end_faculty_session(sess["id"], actor_faculty_id="fac_other", actor_role="faculty"))

        self.assertFalse(backend.manual_mark_student(sess["id"], stu["id"], stu["full_name"], "present", actor_faculty_id="fac_other"))
        ok_req, _ = backend.submit_manual_verification_request(stu["id"], stu["full_name"], sess["id"], "Camera failed")
        self.assertTrue(ok_req)
        req_id = backend.get_manual_verification_requests()[0]["id"]
        self.assertFalse(backend.resolve_manual_verification_request(req_id, True, "Intruder", actor_faculty_id="fac_other"))
        # Owner faculty succeeds
        self.assertTrue(backend.resolve_manual_verification_request(req_id, True, "Dr. Marcus Vance", actor_faculty_id="fac_01"))
        self.assertTrue(backend.end_faculty_session(sess["id"], actor_faculty_id="fac_01", actor_role="faculty"))

        # Administrator can also end a session
        sess_adm = backend.create_faculty_session(
            "fac_01", "Dr. Marcus Vance", cloud_sub["id"], "Admin Endable Session", 15, ["QR"],
            class_section="Section A", section="A",
        )
        self.assertTrue(backend.end_faculty_session(sess_adm["id"], actor_faculty_id="admin_01", actor_role="admin"))

    def test_04_voice_geo_crypto_network_and_face_edge_cases(self):
        # Voice service: deterministic phrase + missing/short/silent/valid WAV
        p1 = voice_service.get_current_phrase("sess_abc")
        p2 = voice_service.get_current_phrase("sess_abc")
        self.assertEqual(p1, p2)
        self.assertFalse(voice_service.verify_voice_sample(None, p1)[0])
        self.assertFalse(voice_service.verify_voice_sample(io.BytesIO(b"tiny"), p1)[0])

        # Build silent WAV (>2KB)
        silent_buf = io.BytesIO()
        with wave.open(silent_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(8000)
            wf.writeframes(b"\x00" * 4000)
        self.assertFalse(voice_service.verify_voice_sample(silent_buf, p1)[0])

        # Build spoken-like dynamic WAV
        t = np.linspace(0, 0.5, 4000)
        wave_samples = (np.sin(2 * np.pi * 240 * t) * 12000).astype(np.int16)
        spoken_buf = io.BytesIO()
        with wave.open(spoken_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(8000)
            wf.writeframes(wave_samples.tobytes())
        ok_v, conf_v, _ = voice_service.verify_voice_sample(spoken_buf, p1)
        self.assertTrue(ok_v)
        self.assertGreater(conf_v, 90.0)

        # Geo service: inside vs outside 50m radius
        lab = geo_service.CAMPUS_LOCATIONS["lab_4b"]
        in_ok, _, _ = geo_service.is_within_geofence(lab["lat"], lab["lon"], lab["lat"], lab["lon"], 50)
        self.assertTrue(in_ok)
        out_ok, _, _ = geo_service.is_within_geofence(lab["lat"] + 0.01, lab["lon"], lab["lat"], lab["lon"], 50)
        self.assertFalse(out_ok)

        # Crypto service: round-trip + invalid token handling
        vec = np.ones(128, dtype=np.float32) / np.sqrt(128.0)
        enc = crypto_service.encrypt_embedding(vec)
        dec = crypto_service.decrypt_embedding(enc)
        self.assertIsNotNone(dec)
        self.assertAlmostEqual(float(np.dot(vec, dec)), 1.0, places=5)
        self.assertIsNone(crypto_service.decrypt_embedding("not-a-valid-fernet-token"))

        # Network service
        cfg = backend.get_network_config()
        self.assertTrue(network_service.verify_campus_network(cfg, client_ip="127.0.0.1")["authorized"])
        self.assertFalse(network_service.verify_campus_network(cfg, client_ip="8.8.8.8")["authorized"])

        # Face service invalid/dark/no-face guards
        res_bad = face_service.validate_enrollment_frame(b"corrupted-bytes")
        self.assertFalse(res_bad["ok"])
        dark_img = np.zeros((480, 640, 3), dtype=np.uint8)
        res_dark = face_service.validate_enrollment_frame(dark_img)
        self.assertFalse(res_dark["ok"])
        self.assertIn(res_dark["error_code"], ("POOR_LIGHTING", "NO_FACE"))

    def test_05_streamlit_apptest_pages_and_no_deltagenerator_leak(self):
        # 1. Landing page renders cleanly
        at_home = AppTest.from_file(os.path.join(ROOT_DIR, "app.py"), default_timeout=15)
        at_home.run()
        self.assertFalse(at_home.exception, f"app.py raised exception: {at_home.exception}")

        # 2. Student Registration & Faculty Registration render cleanly
        at_reg = AppTest.from_file(os.path.join(ROOT_DIR, "pages/register.py"), default_timeout=15)
        at_reg.run()
        self.assertFalse(at_reg.exception, f"pages/register.py raised exception: {at_reg.exception}")

        at_freg = AppTest.from_file(os.path.join(ROOT_DIR, "pages/faculty_register.py"), default_timeout=15)
        at_freg.run()
        self.assertFalse(at_freg.exception, f"pages/faculty_register.py raised exception: {at_freg.exception}")

        # 3. Student role cannot access Admin or Faculty portals (role protection check)
        ok_s, stu, _ = self._new_student("CSE", "3rd Year", "5", sec="A")
        self.assertTrue(ok_s)

        for restricted_page in ("pages/admin.py", "pages/faculty.py"):
            at_block = AppTest.from_file(os.path.join(ROOT_DIR, restricted_page), default_timeout=15)
            at_block.session_state["logged_in"] = True
            at_block.session_state["role"] = "student"
            at_block.session_state["user_id"] = stu["id"]
            at_block.session_state["name"] = stu["full_name"]
            at_block.session_state["email"] = stu["email"]
            at_block.run()
            self.assertFalse(at_block.exception, f"{restricted_page} crashed on student check: {at_block.exception}")
            err_texts = [e.value for e in at_block.error]
            self.assertTrue(
                any("not authorized" in t.lower() or "security violation" in t.lower() or "privileges are required" in t.lower() for t in err_texts),
                f"Expected unauthorized error on {restricted_page}, got: {err_texts}",
            )

        # 4. Student Dashboard renders real curriculum subjects with "No attendance records yet" (0 held classes)
        at_stu = AppTest.from_file(os.path.join(ROOT_DIR, "pages/student.py"), default_timeout=15)
        at_stu.session_state["logged_in"] = True
        at_stu.session_state["role"] = "student"
        at_stu.session_state["user_id"] = stu["id"]
        at_stu.session_state["name"] = stu["full_name"]
        at_stu.session_state["email"] = stu["email"]
        at_stu.session_state["roll_no"] = stu["roll_number"]
        at_stu.run()
        self.assertFalse(at_stu.exception, f"pages/student.py raised exception: {at_stu.exception}")
        all_markdown = "\n".join(m.value for m in at_stu.markdown)
        self.assertIn("Cloud Computing", all_markdown)
        self.assertIn("No attendance records yet", all_markdown)
        self.assertNotIn("DeltaGenerator", all_markdown)

        # 5. Admin Dashboard duplicate-subject submission produces error WITHOUT leaking DeltaGenerator
        at_adm = AppTest.from_file(os.path.join(ROOT_DIR, "pages/admin.py"), default_timeout=15)
        at_adm.session_state["logged_in"] = True
        at_adm.session_state["role"] = "admin"
        at_adm.session_state["user_id"] = "admin_01"
        at_adm.session_state["name"] = "University Administrator"
        at_adm.session_state["email"] = "admin@university.edu"
        at_adm.run()
        self.assertFalse(at_adm.exception, f"pages/admin.py raised exception: {at_adm.exception}")

        # Verify no DeltaGenerator text anywhere in rendered Admin widgets before or after duplicate-subject submit
        at_adm.selectbox(key="cat_add_yr").select("3rd Year").run()
        at_adm.selectbox(key="cat_add_br").select("CSE").run()
        at_adm.selectbox(key="cat_add_sem").select("5").run()
        # Enter an existing IIITNR CSE Sem 5 subject ("Cloud Computing") -> triggers duplicate error
        for ti in at_adm.text_input:
            if "Compiler Design" in (ti.placeholder or ""):
                ti.set_value("Cloud Computing")
        for btn in at_adm.button:
            if "Add Official Subject" in (btn.label or ""):
                btn.click()
                break
        at_adm.run()
        self.assertFalse(at_adm.exception)
        all_els = (
            list(at_adm.markdown) + list(at_adm.text) + list(at_adm.error)
            + list(at_adm.warning) + list(at_adm.info) + list(at_adm.success)
        )
        rendered_dumps = [str(w.value) for w in all_els]
        self.assertFalse(any("DeltaGenerator" in txt for txt in rendered_dumps), f"DeltaGenerator leaked in UI: {rendered_dumps}")
        self.assertTrue(any("already exists" in e.value.lower() for e in at_adm.error), "Expected duplicate subject error message")

        # 6. Approved Faculty Dashboard & Face Enrollment render cleanly
        at_fac = AppTest.from_file(os.path.join(ROOT_DIR, "pages/faculty.py"), default_timeout=15)
        at_fac.session_state["logged_in"] = True
        at_fac.session_state["role"] = "faculty"
        at_fac.session_state["user_id"] = "fac_01"
        at_fac.session_state["name"] = "Dr. Marcus Vance"
        at_fac.session_state["email"] = "m.vance@university.edu"
        at_fac.run()
        self.assertFalse(at_fac.exception, f"pages/faculty.py raised exception: {at_fac.exception}")

        at_face = AppTest.from_file(os.path.join(ROOT_DIR, "pages/face_enrollment.py"), default_timeout=15)
        at_face.session_state["logged_in"] = True
        at_face.session_state["role"] = "student"
        at_face.session_state["user_id"] = stu["id"]
        at_face.session_state["name"] = stu["full_name"]
        at_face.session_state["email"] = stu["email"]
        at_face.session_state["roll_no"] = stu["roll_number"]
        at_face.run()
        self.assertFalse(at_face.exception, f"pages/face_enrollment.py raised exception: {at_face.exception}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
