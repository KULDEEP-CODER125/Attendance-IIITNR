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
        self.op, self.payload, self.filters, self.fields, self.max_rows = "select", None, [], "*", None

    def select(self, fields="*"):
        self.fields = fields
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def limit(self, n):
        self.max_rows = n
        return self

    def execute(self):
        if self.client.fail:
            raise RuntimeError("remote write/read failed")
        if self.op in ("insert", "update", "delete") and not self.client.admin:
            raise PermissionError("RLS denied")
        rows = self.client.tables.setdefault(self.name, [])
        matched = [r for r in rows if all(str(r.get(k)) == str(v) for k, v in self.filters)]
        if self.name == "subjects" and not self.client.admin:
            matched = [r for r in matched if r.get("is_active", True)]
        if self.op == "select":
            result = [dict(r) for r in matched]
        elif self.op == "insert":
            row = dict(self.payload)
            rows.append(row)
            result = [dict(row)]
        elif self.op == "update":
            for row in matched:
                row.update(self.payload)
            result = [dict(r) for r in matched]
        else:
            for row in matched:
                rows.remove(row)
            result = [dict(r) for r in matched]
        if self.max_rows is not None:
            result = result[:self.max_rows]
        return _Response(result)


class _Client:
    def __init__(self, admin=True, fail=False):
        self.admin, self.fail = admin, fail
        self.tables = {
            "subjects": [
                {"id": "sub_active", "code": "CS101", "name": "Intro", "subject_code": "CS101",
                 "subject_name": "Intro", "academic_class_id": "class1", "branch": "CSE",
                 "academic_year": "1st Year", "semester": "1", "is_active": True,
                 "curriculum_version": "IIITNR-BTech-v1", "is_compulsory": True},
                {"id": "sub_inactive", "code": "CS102", "name": "Inactive", "subject_code": "CS102",
                 "subject_name": "Inactive", "academic_class_id": "class1", "branch": "CSE",
                 "academic_year": "1st Year", "semester": "1", "is_active": False,
                 "curriculum_version": "IIITNR-BTech-v1", "is_compulsory": False},
            ],
            "academic_classes": [{"id": "class1", "academic_year": "1st Year", "branch": "CSE", "semester": "1"}],
        }

    def table(self, name):
        return _Query(self, name)


class SupabaseSubjectCatalogueTests(unittest.TestCase):
    def _invoke(self, client, fn, *args, **kwargs):
        with patch.object(backend, "is_supabase_active", return_value=True), \
             patch.object(backend, "_get_authenticated_subject_client", return_value=client), \
             patch.object(backend, "_get_subject_catalogue_read_client", return_value=client):
            return fn(*args, **kwargs)

    def test_reads_apply_class_filters_and_rls_hides_inactive_from_students(self):
        student = _Client(admin=False)
        rows = self._invoke(student, backend.get_subjects_for_class, "1st Year", "CSE", "1")
        self.assertEqual([r["id"] for r in rows], ["sub_active"])
        admin = _Client(admin=True)
        rows = self._invoke(admin, backend.get_all_subjects_catalog, branch="CSE", academic_year="1st Year")
        self.assertEqual({r["id"] for r in rows}, {"sub_active", "sub_inactive"})

    def test_admin_add_edit_and_toggle_use_remote_catalogue_and_preserve_id(self):
        client = _Client(admin=True)
        ok, sid, _ = self._invoke(client, backend.admin_add_subject, "admin", "CS111", "New",
                                  "1st Year", "CSE", "1")
        self.assertTrue(ok)
        created = next(r for r in client.tables["subjects"] if r["id"] == sid)
        self.assertEqual(created["subject_name"], "New")
        ok, _ = self._invoke(client, backend.admin_update_subject, "admin", sid, "CS112", "Renamed",
                             "1st Year", "CSE", "1")
        self.assertTrue(ok)
        self.assertEqual(created["id"], sid)
        self.assertEqual(created["subject_name"], "Renamed")
        ok, _ = self._invoke(client, backend.admin_toggle_subject_active, "admin", sid, False)
        self.assertTrue(ok)
        self.assertFalse(created["is_active"])

    def test_remote_failures_do_not_fall_back_to_sqlite_or_report_success(self):
        client = _Client(fail=True)
        with tempfile.TemporaryDirectory() as tmp:
            old_path = backend.DB_PATH
            backend.DB_PATH = os.path.join(tmp, "local.db")
            try:
                backend.init_database()
                before = len(backend.get_all_subjects_catalog())
                ok, sid, _ = self._invoke(client, backend.admin_add_subject, "admin", "CS199", "Remote fail",
                                          "1st Year", "CSE", "1")
                self.assertFalse(ok)
                self.assertIsNone(sid)
                self.assertEqual(len(backend.get_all_subjects_catalog()), before)
                with self.assertRaises(Exception):
                    self._invoke(client, backend.get_all_subjects_catalog)
            finally:
                backend.DB_PATH = old_path


if __name__ == "__main__":
    unittest.main()
