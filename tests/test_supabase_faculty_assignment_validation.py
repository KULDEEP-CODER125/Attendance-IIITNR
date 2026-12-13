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
        self.client = client
        self.table_name = table
        self.filters = []

    def select(self, _fields="*"):
        return self

    def eq(self, column, value):
        self.filters.append((column, value))
        return self

    def execute(self):
        if self.client.fail:
            raise RuntimeError("remote query failed")
        rows = self.client.tables.get(self.table_name, [])
        rows = [row for row in rows if all(str(row.get(k)) == str(v) for k, v in self.filters)]
        if self.table_name == "subjects":
            rows = [row for row in rows if row.get("is_active", True)]
        return _Response([dict(row) for row in rows])


class _Client:
    def __init__(self, subject_class_id="class-1", fail=False):
        self.fail = fail
        self.tables = {
            "academic_classes": [{
                "id": "class-1", "academic_year": "1st Year", "branch": "CSE", "semester": "1",
            }],
            "subjects": [{
                "id": "remote-subject", "code": "CS101", "name": "Remote Algorithms",
                "subject_code": "CS101", "subject_name": "Remote Algorithms",
                "academic_class_id": subject_class_id, "academic_year": "1st Year",
                "branch": "CSE", "semester": "1", "is_active": True,
            }],
        }

    def table(self, name):
        return _Query(self, name)


class SupabaseFacultyAssignmentValidationTests(unittest.TestCase):
    assignment = {
        "academic_year": "1st Year", "branch": "CSE", "semester": "1",
        "section": "A", "subject_id": "remote-subject",
    }

    def _validate_remote(self, client, assignment=None):
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "_get_authenticated_subject_client", return_value=client), \
             patch.object(backend, "_get_subject_catalogue_read_client", return_value=client):
            return backend.validate_teaching_assignment(assignment or dict(self.assignment))

    def test_accepts_valid_remote_subject_without_sqlite_lookup(self):
        with patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite lookup used")):
            ok, normalized, message = self._validate_remote(_Client())
        self.assertTrue(ok, message)
        self.assertEqual(normalized["subject_id"], "remote-subject")
        self.assertEqual(normalized["academic_class_id"], "class-1")

    def test_rejects_subject_absent_from_supabase_catalogue(self):
        assignment = {**self.assignment, "subject_id": "unknown-subject"}
        ok, row, message = self._validate_remote(_Client(), assignment)
        self.assertFalse(ok)
        self.assertIsNone(row)
        self.assertIn("not active in the Supabase catalog", message)

    def test_rejects_subject_with_different_academic_class_id(self):
        ok, row, message = self._validate_remote(_Client(subject_class_id="class-2"))
        self.assertFalse(ok)
        self.assertIsNone(row)
        self.assertIn("does not belong to the selected Supabase academic class", message)

    def test_remote_failure_fails_closed_without_sqlite_fallback(self):
        with patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback used")):
            ok, row, message = self._validate_remote(_Client(fail=True))
        self.assertFalse(ok)
        self.assertIsNone(row)
        self.assertIn("Could not validate the assignment against Supabase", message)

    def test_faculty_registration_catalogue_load_works_before_auth_session(self):
        # Faculty choose assignments before sign-up, so this page has no Auth
        # token yet. The existing RLS policy allows anon reads of active rows.
        anon_client = _Client()
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend.st, "session_state", {}), \
             patch.object(backend, "_get_authenticated_subject_client",
                          side_effect=AssertionError("auth-required helper must not be called")), \
             patch.object(backend.supabase_auth_service, "create_supabase_client", return_value=anon_client), \
             patch.object(backend, "get_db_connection", side_effect=AssertionError("SQLite fallback used")):
            subjects = backend.get_subjects_for_class(
                "1st Year", "CSE", "1", include_minor_courses=True
            )
        self.assertEqual([subject["id"] for subject in subjects], ["remote-subject"])

    def test_sqlite_registration_path_still_accepts_local_subject(self):
        old_path = backend.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            backend.DB_PATH = os.path.join(tmp, "faculty.db")
            try:
                backend.init_database()
                subjects = backend.get_subjects_for_class("1st Year", "CSE", "1")
                subject = subjects[0]
                ok, faculty, message = backend.register_faculty_with_assignments(
                    full_name="SQLite Faculty",
                    email="sqlite.faculty@example.edu",
                    employee_id="SQLITE-TEST-1",
                    phone="9876501234",
                    department="CSE",
                    password="Password123",
                    confirm_password="Password123",
                    assignments=[{
                        "academic_year": "1st Year", "branch": "CSE", "semester": "1",
                        "section": None, "subject_id": subject["id"],
                    }],
                )
                self.assertTrue(ok, message)
                self.assertEqual(faculty["approval_status"], "PENDING")
                self.assertEqual(faculty["assignments_count"], 1)
            finally:
                backend.DB_PATH = old_path


if __name__ == "__main__":
    unittest.main()
