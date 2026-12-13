import os
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import backend


class _Response:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, client, table):
        self.client, self.name = client, table
        self.op, self.payload, self.filters = "select", None, []
        self.sort = None
        self.conflict = None
        self.ignore_duplicates = False

    def select(self, _fields="*"):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def order(self, key, desc=False):
        self.sort = (key, desc)
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def upsert(self, payload, on_conflict=None, ignore_duplicates=False):
        self.op, self.payload = "upsert", payload
        self.conflict, self.ignore_duplicates = on_conflict, ignore_duplicates
        return self

    def execute(self):
        if self.client.fail:
            raise RuntimeError("simulated remote failure")
        if self.op == "insert" and getattr(self.client, "duplicate_request", False):
            raise RuntimeError("23505 duplicate key value violates unique constraint")
        rows = self.client.tables.setdefault(self.name, [])
        matched = [row for row in rows if all(str(row.get(k)) == str(v) for k, v in self.filters)]
        if self.op == "select":
            result = [dict(row) for row in matched]
            if self.sort:
                key, desc = self.sort
                result.sort(key=lambda row: row.get(key) or "", reverse=desc)
        elif self.op == "insert":
            row = dict(self.payload)
            row.setdefault("id", f"remote-{len(rows) + 1}")
            rows.append(row)
            result = [dict(row)]
        elif self.op == "upsert":
            payloads = self.payload if isinstance(self.payload, list) else [self.payload]
            result = []
            for payload in payloads:
                row = dict(payload)
                prior = next((old for old in rows if self.conflict and all(
                    str(old.get(column)) == str(row.get(column)) for column in self.conflict.split(",")
                )), None)
                if prior:
                    if not self.ignore_duplicates:
                        prior.update(row)
                    result.append(dict(prior))
                else:
                    row.setdefault("id", f"remote-{len(rows) + 1}")
                    rows.append(row)
                    result.append(dict(row))
        else:
            result = []
        return _Response(result)


class _Rpc:
    def __init__(self, client, name, params):
        self.client, self.name, self.params = client, name, params

    def execute(self):
        if self.client.fail:
            raise RuntimeError("simulated remote failure")
        self.client.rpc_calls.append((self.name, self.params))
        return _Response(self.client.rpc_results.get(self.name, 0))


class _Client:
    def __init__(self, fail=False):
        self.fail = fail
        self.duplicate_request = False
        self.rpc_calls = []
        self.rpc_results = {
            "sync_student_curriculum_subjects": 1,
            "get_my_subject_attendance_totals": [{
                "subject_id": "sub-1", "total_held": 0, "attended": 0,
            }],
        }
        self.tables = {
            "students": [{
                "id": "student-1", "full_name": "Remote Student", "branch": "CSE",
                "department": "CSE", "academic_year": "1st Year", "semester": "1",
                "section": "A", "curriculum_version": "IIITNR-BTech-v1",
                "selected_minor_stream": "",
            }],
            "student_enrollments": [{
                "id": "enr-1", "student_id": "student-1", "academic_class_id": "class-1", "section": "A",
            }],
            "academic_classes": [{
                "id": "class-1", "academic_year": "1st Year", "branch": "CSE", "semester": "1",
            }],
            "subjects": [{
                "id": "sub-1", "code": "CS101", "name": "Algorithms",
                "subject_code": "CS101", "subject_name": "Algorithms",
                "academic_class_id": "class-1", "academic_year": "1st Year",
                "branch": "CSE", "semester": "1", "is_active": True,
                "is_compulsory": True, "curriculum_version": "IIITNR-BTech-v1",
                "subject_type": "Theory", "subject_category": "Compulsory",
            }],
            "student_subjects": [{
                "id": "ss-1", "student_id": "student-1", "subject_id": "sub-1",
                "academic_class_id": "class-1", "approval_status": "APPROVED",
            }],
            "subject_requests": [],
            "attendance_records": [{
                "id": "att-1", "student_id": "student-1", "session_id": "sess-1",
                "subject_id": "sub-1", "faculty_id": "fac-1", "attendance_status": "PRESENT",
                "verification_status": "VERIFIED", "verification_method": "QR+Face",
                "confidence_score": 0.91, "liveness_score": 0.88, "network_ip": "127.0.0.1",
                "timestamp": "2026-01-01T09:00:00+00:00",
            }],
        }

    def table(self, name):
        return _Query(self, name)

    def rpc(self, name, params):
        return _Rpc(self, name, params)


class SupabaseStudentSubjectWorkflowTests(unittest.TestCase):
    def _invoke(self, client, function, *args, **kwargs):
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "_get_authenticated_subject_client", return_value=client):
            return function(*args, **kwargs)

    def test_curriculum_sync_uses_rpc_and_remote_enrollment_count_idempotently(self):
        client = _Client()
        result = self._invoke(client, backend.sync_student_curriculum_subjects, "student-1")
        self.assertEqual(client.rpc_calls[0][0], "sync_student_curriculum_subjects")
        self.assertEqual(result["synced_added"], 1)
        self.assertEqual(result["total_compulsory_enrolled"], 1)
        client.rpc_results["sync_student_curriculum_subjects"] = 0
        repeated = self._invoke(client, backend.sync_student_curriculum_subjects, "student-1")
        self.assertEqual(repeated["synced_added"], 0)
        self.assertEqual(repeated["total_compulsory_enrolled"], 1)

    def test_optional_selection_and_class_change_fail_closed_without_remote_capability(self):
        client = _Client()
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback")):
            ok, message = backend.save_student_electives_and_minor("student-1", ["sub-2"])
            self.assertFalse(ok)
            self.assertIn("atomic", message)
            ok, message = backend.update_student_academic_class("student-1", "CSE", "2", "A")
            self.assertFalse(ok)
            self.assertIn("transaction", message)
        self.assertEqual(len(client.tables["student_subjects"]), 1)

    def test_subject_request_submission_and_history_use_supabase(self):
        client = _Client()
        ok, request_id, message = self._invoke(
            client, backend.submit_subject_request, "student-1", "New Course", "CS999", "Theory",
            "CSE", "1st Year", "1", "A", "Please add this course",
        )
        self.assertTrue(ok, message)
        self.assertEqual(request_id, "remote-1")
        self.assertEqual(client.tables["subject_requests"][0]["status"], "PENDING")
        history = self._invoke(client, backend.get_student_subject_requests, "student-1")
        self.assertEqual(history[0]["id"], request_id)

    def test_duplicate_subject_request_is_rejected_before_remote_insert(self):
        client = _Client()
        client.tables["subject_requests"].append({
            "id": "req-1", "student_id": "student-1", "suggested_subject_name": "New Course",
            "branch": "CSE", "academic_year": "1st Year", "semester": "1", "status": "PENDING",
        })
        ok, request_id, message = self._invoke(
            client, backend.submit_subject_request, "student-1", "new course", "", "Theory",
            "CSE", "1st Year", "1",
        )
        self.assertFalse(ok)
        self.assertIsNone(request_id)
        self.assertIn("already have a PENDING request", message)
        self.assertEqual(len(client.tables["subject_requests"]), 1)

    def test_subject_request_maps_remote_unique_violation_to_duplicate_message(self):
        client = _Client()
        client.duplicate_request = True
        ok, request_id, message = self._invoke(
            client, backend.submit_subject_request, "student-1", "New Course", "", "Theory",
            "CSE", "1st Year", "1",
        )
        self.assertFalse(ok)
        self.assertIsNone(request_id)
        self.assertIn("already have a PENDING request", message)

    def test_request_remote_failure_does_not_fall_back_to_sqlite(self):
        client = _Client(fail=True)
        with patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback")):
            ok, request_id, message = self._invoke(
                client, backend.submit_subject_request, "student-1", "New Course", "", "Theory",
                "CSE", "1st Year", "1",
            )
        self.assertFalse(ok)
        self.assertIsNone(request_id)
        self.assertIn("Supabase", message)

    def test_attendance_history_reads_authenticated_remote_records(self):
        client = _Client()
        with patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback")):
            history = self._invoke(client, backend.get_student_attendance, "student-1")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["status"], "present")
        self.assertEqual(history[0]["marked_at"], "2026-01-01T09:00:00+00:00")
        self.assertEqual(history[0]["subject_name"], "Algorithms")

    def test_enrolled_subjects_use_remote_profile_enrollment_and_totals_rpc(self):
        client = _Client()
        subjects = self._invoke(client, backend.get_student_enrolled_subjects_with_stats, "student-1")
        self.assertEqual([row["id"] for row in subjects], ["sub-1"])
        self.assertEqual(subjects[0]["total_held"], 0)
        self.assertIsNone(subjects[0]["percentage"])
        self.assertEqual(subjects[0]["attendance_status"], "No Records")
        self.assertEqual(client.rpc_calls[-1][0], "get_my_subject_attendance_totals")
        self.assertEqual(client.rpc_calls[-1][1], {"p_student_id": "student-1"})

    def test_enrolled_subject_remote_failure_never_falls_back_to_sqlite(self):
        client = _Client(fail=True)
        with patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback")):
            with self.assertRaisesRegex(RuntimeError, "simulated remote failure"):
                self._invoke(client, backend.get_student_enrolled_subjects_with_stats, "student-1")

    def test_sqlite_request_and_attendance_reads_remain_available(self):
        old_path = backend.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            backend.DB_PATH = os.path.join(tmp, "student.db")
            try:
                backend.init_database()
                self.assertIsInstance(backend.get_student_subject_requests("stu_01"), list)
                self.assertIsInstance(backend.get_student_attendance("stu_01"), list)
            finally:
                backend.DB_PATH = old_path


if __name__ == "__main__":
    unittest.main()
