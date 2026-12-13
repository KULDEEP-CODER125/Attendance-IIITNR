import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import backend
from streamlit.testing.v1 import AppTest


ADMIN_PAGE = os.path.join(ROOT, "pages", "admin.py")


class AdminDemoModeTests(unittest.TestCase):
    def _base_patches(self):
        return [
            patch.object(backend, "is_supabase_active", return_value=True),
            patch.object(backend, "restore_supabase_session"),
            patch.object(backend, "get_all_faculty_with_assignments", return_value=[]),
        ]

    def test_demo_admin_uses_only_limited_faculty_view_without_auth_catalogue_calls(self):
        catalog = patch.object(backend, "get_all_subjects_catalog")
        requests = patch.object(backend, "admin_get_subject_requests")
        students = patch.object(backend, "get_all_enrolled_students")
        with self._base_patches()[0], self._base_patches()[1], self._base_patches()[2], \
             catalog as catalog_mock, requests as requests_mock, students as students_mock:
            at = AppTest.from_file(ADMIN_PAGE, default_timeout=15)
            at.session_state["logged_in"] = True
            at.session_state["role"] = "admin"
            at.session_state["demo_admin_key"] = "configured-demo-capability"
            at.session_state["name"] = "Demo Admin"
            at.run()

        self.assertFalse(at.exception, f"Demo Admin page raised: {at.exception}")
        catalog_mock.assert_not_called()
        requests_mock.assert_not_called()
        students_mock.assert_not_called()
        self.assertIn("limited to faculty and assignment approvals", " ".join(x.value for x in at.info))

    def test_auth_backed_admin_keeps_full_admin_data_loading(self):
        with self._base_patches()[0], self._base_patches()[1], self._base_patches()[2], \
             patch.object(backend, "get_all_subjects_catalog", return_value=[]) as catalog_mock, \
             patch.object(backend, "admin_get_subject_requests", return_value=[]), \
             patch.object(backend, "get_all_enrolled_students", return_value=[]):
            at = AppTest.from_file(ADMIN_PAGE, default_timeout=15)
            at.session_state["logged_in"] = True
            at.session_state["role"] = "admin"
            at.session_state["supa_access_token"] = "valid-auth-session-token"
            at.session_state["name"] = "Auth Admin"
            at.run()

        self.assertFalse(at.exception, f"Auth-backed Admin page raised: {at.exception}")
        self.assertGreaterEqual(catalog_mock.call_count, 1)
        self.assertEqual(catalog_mock.call_args_list[0].args, ())
        self.assertEqual(catalog_mock.call_args_list[0].kwargs, {})
        self.assertTrue(any("Official Subject Catalogue" in tab.label for tab in at.tabs))


if __name__ == "__main__":
    unittest.main()
