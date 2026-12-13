import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import backend


class SupabaseAttendanceFailClosedTests(unittest.TestCase):
    def test_session_creation_does_not_fall_back_to_sqlite(self):
        blocker = "atomic attendance persistence"
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite write")):
            ok, session, eligible, message = backend.start_assignment_attendance_session("faculty-1", "assignment-1")
            self.assertFalse(ok)
            self.assertIsNone(session)
            self.assertEqual(eligible, [])
            self.assertIn(blocker, message)
            with self.assertRaisesRegex(RuntimeError, blocker):
                backend.create_faculty_session(
                    "faculty-1", "Faculty", "subject-1", "Topic", 15, ["QR"]
                )

    def test_face_attendance_never_accepts_local_or_client_claim_as_remote_persistence(self):
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite write")), \
             patch.object(backend.face_service, "verify_live_face", side_effect=AssertionError("verification should not run without persistence")):
            qr_result = backend.complete_stage2_qr_verification(
                "student-1", "session-1", "valid-looking-qr"
            )
            self.assertFalse(qr_result["success"])
            self.assertIsNone(qr_result["grant"])
            result = backend.verify_and_mark_face_attendance(
                authenticated_student_id="student-1",
                submitted_student_id="student-1",
                session_id="session-1",
                qr_payload="valid-looking-qr",
                probe_frames=[b"frames"],
                stage2_grant="client-controlled-claim",
            )
            self.assertFalse(result["success"])
            self.assertEqual(result["error_code"], "REMOTE_ATTENDANCE_UNAVAILABLE")
            self.assertIn("trusted", result["message"])

    def test_manual_and_compatibility_attendance_writes_fail_closed(self):
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite write")):
            self.assertEqual(
                backend.mark_student_attendance("student-1", "Student", "session-1", "manual"),
                (False, backend._supabase_attendance_unavailable_message()),
            )
            self.assertFalse(backend.manual_mark_student("session-1", "student-1", "Student", "present"))
            self.assertEqual(
                backend.submit_manual_verification_request("student-1", "Student", "session-1", "Camera issue")[0],
                False,
            )
            self.assertFalse(backend.resolve_manual_verification_request("request-1", True, "Faculty"))
            self.assertFalse(backend.end_faculty_session("session-1", actor_faculty_id="faculty-1", actor_role="faculty"))
            self.assertEqual(backend.get_manual_verification_requests(), [])


if __name__ == "__main__":
    unittest.main()
