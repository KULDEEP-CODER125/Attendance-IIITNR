"""
AttendEase - Persistent Supabase Registration, Login & Session Recovery Test Suite
Covers all 12 persistence scenarios using an isolated in-memory mocked Supabase
Auth + PostgreSQL store plus simulated full app restarts (DB_PATH wipe & re-init).
Never touches production Supabase or production SQLite data.
"""

import os
import shutil
import sys
import tempfile
import types
import unittest
import uuid
from unittest.mock import patch

import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import backend
import services.supabase_auth_service as supabase_auth_service


class _MockResp:
    def __init__(self, data=None, user=None, session=None):
        self.data = data
        self.user = user
        self.session = session


class MockSupabaseStore:
    """In-memory PostgreSQL + GoTrue store shared across simulated app restarts."""

    def __init__(self):
        self.auth_users = {}  # email -> {id, email, password, metadata}
        self.tables = {
            "students": [],
            "faculty": [],
            "faculty_subjects": [],
            "user_roles": [],
            "student_enrollments": [],
            "student_subjects": [],
            "subjects": [],
            "attendance_sessions": [],
            "attendance_records": [],
            "face_profiles": [],
            "academic_classes": [
                {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{yr}|{br}|{sem}")), "academic_year": yr, "branch": br, "semester": sem}
                for yr, sems in backend.YEAR_TO_SEMESTERS.items()
                for br in backend.BRANCHES
                for sem in sems
            ],
        }
        self.signup_calls = 0
        self.signin_calls = 0
        self.signout_calls = 0
        self.fail_mode = None  # None | "connect_error" | "db_write_error"
        self.demo_admin_key = ""
        self.curriculum_subject_id = None
        self.curriculum_class_id = None
        self.skip_faculty_assignment_inserts = False

    def make_client(self):
        return _MockSupabaseClient(self)


class _MockTableQuery:
    def __init__(self, store: MockSupabaseStore, table_name: str, client):
        self.store = store
        self.table_name = table_name
        self.client = client
        self._op = "select"
        self._filters = []
        self._payload = None
        self._limit = None

    def select(self, *_args, **_kwargs):
        # In PostgREST, update(...).select(...) requests a representation of
        # changed rows; it does not turn the operation into a SELECT.
        if self._op != "update":
            self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def upsert(self, payload):
        self._op = "upsert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def ilike(self, col, val):
        self._filters.append(("ilike", col, val))
        return self

    def order(self, col, desc=False):
        self._order = (col, desc)
        return self

    def limit(self, n):
        self._limit = n
        return self

    def _matches(self, row):
        for kind, col, val in self._filters:
            rv = row.get(col)
            if kind == "eq" and str(rv) != str(val):
                return False
            if kind == "ilike" and str(rv or "").lower() != str(val or "").lower():
                return False
        return True

    def execute(self):
        if self.store.fail_mode == "connect_error":
            raise ConnectionError("ConnectError [Errno 8] nodename nor servname provided")

        rows = self.store.tables.setdefault(self.table_name, [])
        if self._op == "select":
            matched = [dict(r) for r in rows if self._matches(r)]
            if hasattr(self, "_order"):
                col, desc = self._order
                matched.sort(key=lambda row: row.get(col) or "", reverse=desc)
            if self._limit is not None:
                matched = matched[: self._limit]
            return _MockResp(data=matched)

        if self.store.fail_mode == "db_write_error":
            raise RuntimeError("Simulated database write failure")

        if self._op == "insert":
            rec = dict(self._payload)
            rec.setdefault("id", str(uuid.uuid4()))
            rows.append(rec)
            return _MockResp(data=[dict(rec)])

        if self._op == "upsert":
            rec = dict(self._payload)
            rows.append(rec)
            return _MockResp(data=[dict(rec)])

        if self._op == "update":
            updated = []
            for r in rows:
                if self._matches(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return _MockResp(data=updated)

        return _MockResp(data=[])


class _MockPostgrest:
    def __init__(self):
        self.token = None

    def auth(self, token):
        self.token = token
        return self


class _MockAuth:
    def __init__(self, store: MockSupabaseStore, client):
        self.store = store
        self.client = client

    def sign_up(self, creds):
        if self.store.fail_mode == "connect_error":
            raise ConnectionError("ConnectError: Network is unreachable")
        self.store.signup_calls += 1
        email = creds["email"].strip().lower()
        password = creds["password"]
        meta = (creds.get("options") or {}).get("data") or {}
        if email in self.store.auth_users:
            raise RuntimeError("User already registered")
        uid = str(uuid.uuid4())
        self.store.auth_users[email] = {
            "id": uid,
            "email": email,
            "password": password,
            "metadata": meta,
        }
        tok = f"at_{uid}_{uuid.uuid4().hex[:6]}"
        rtok = f"rt_{uid}"
        user_obj = types.SimpleNamespace(id=uid, email=email, user_metadata=meta, identities=[{"id": uid}])
        sess_obj = types.SimpleNamespace(access_token=tok, refresh_token=rtok, user=user_obj)
        self.client._current_uid = uid
        return _MockResp(user=user_obj, session=sess_obj)

    def sign_in_with_password(self, creds):
        if self.store.fail_mode == "connect_error":
            raise ConnectionError("ConnectError: Database/Auth host timed out")
        self.store.signin_calls += 1
        email = creds["email"].strip().lower()
        password = creds["password"]
        u = self.store.auth_users.get(email)
        if not u or u["password"] != password:
            raise RuntimeError("Invalid login credentials")
        uid = u["id"]
        tok = f"at_{uid}_{uuid.uuid4().hex[:6]}"
        rtok = f"rt_{uid}"
        user_obj = types.SimpleNamespace(id=uid, email=email, user_metadata=u["metadata"])
        sess_obj = types.SimpleNamespace(access_token=tok, refresh_token=rtok, user=user_obj)
        self.client._current_uid = uid
        return _MockResp(user=user_obj, session=sess_obj)

    def set_session(self, access_token, refresh_token):
        if access_token and access_token.startswith("at_"):
            parts = access_token.split("_")
            if len(parts) >= 2:
                self.client._current_uid = parts[1]
        sess_obj = types.SimpleNamespace(access_token=access_token, refresh_token=refresh_token)
        return _MockResp(session=sess_obj)

    def refresh_session(self, refresh_token=None):
        new_at = f"at_{self.client._current_uid}_refreshed"
        sess_obj = types.SimpleNamespace(access_token=new_at, refresh_token=refresh_token or "rt_refreshed")
        return _MockResp(session=sess_obj)

    def sign_out(self, _options=None):
        self.store.signout_calls += 1
        self.client._current_uid = None


class _MockRpcBuilder:
    def __init__(self, store: MockSupabaseStore, fn_name: str, params: dict, client):
        self.store = store
        self.fn_name = fn_name
        self.params = params or {}
        self.client = client

    def execute(self):
        if self.store.fail_mode == "connect_error":
            raise ConnectionError("ConnectError: RPC unreachable")
        if self.store.fail_mode == "db_write_error" and self.fn_name.startswith(("complete_", "upsert_")):
            raise RuntimeError("Simulated database write failure")

        uid = self.client._current_uid
        if self.fn_name == "demo_admin_faculty_directory":
            if self.params.get("p_demo_key") != self.store.demo_admin_key:
                raise RuntimeError("Unauthorized demo Admin capability.")
            return _MockResp(data=[dict(row) for row in self.store.tables["faculty"]])
        if self.fn_name == "demo_admin_set_faculty_status":
            if self.params.get("p_demo_key") != self.store.demo_admin_key:
                raise RuntimeError("Unauthorized demo Admin capability.")
            faculty = next(
                (row for row in self.store.tables["faculty"] if row["id"] == self.params.get("p_faculty_id")),
                None,
            )
            if not faculty:
                raise RuntimeError("Faculty record not found.")
            faculty["approval_status"] = self.params["p_status"]
            return _MockResp(data={"id": faculty["id"], "approval_status": faculty["approval_status"]})
        if self.fn_name == "demo_admin_set_assignment_status":
            if self.params.get("p_demo_key") != self.store.demo_admin_key:
                raise RuntimeError("Unauthorized demo Admin capability.")
            assignment = next(
                (row for row in self.store.tables["faculty_subjects"] if row["id"] == self.params.get("p_assignment_id")),
                None,
            )
            if not assignment:
                raise RuntimeError("Teaching assignment not found.")
            assignment["approval_status"] = self.params["p_status"]
            return _MockResp(data={"id": assignment["id"], "approval_status": assignment["approval_status"]})
        if self.fn_name == "is_admin":
            is_admin = any(
                row.get("auth_user_id") == uid and row.get("role") == "admin"
                for row in self.store.tables["user_roles"]
            )
            return _MockResp(data=is_admin)
        if self.fn_name == "sync_student_curriculum_subjects":
            student_id = self.params.get("p_student_id")
            student = next(
                (row for row in self.store.tables["students"] if row.get("id") == student_id),
                None,
            )
            if not student:
                raise RuntimeError("Student profile not found.")
            already_linked = any(
                row.get("student_id") == student_id
                and row.get("subject_id") == self.store.curriculum_subject_id
                for row in self.store.tables["student_subjects"]
            )
            if (self.store.curriculum_subject_id and student.get("academic_year") == "3rd Year"
                    and student.get("branch") == "CSE" and str(student.get("semester")) == "5"
                    and not already_linked):
                self.store.tables["student_subjects"].append({
                    "id": str(uuid.uuid4()), "student_id": student_id,
                    "subject_id": self.store.curriculum_subject_id,
                    "academic_class_id": self.store.curriculum_class_id,
                    "approval_status": "APPROVED",
                })
            return _MockResp(data=8)
        if self.fn_name == "get_my_subject_attendance_totals":
            student_id = self.params.get("p_student_id")
            return _MockResp(data=[{
                "subject_id": row["subject_id"], "total_held": 0, "attended": 0,
            } for row in self.store.tables["student_subjects"]
                if row.get("student_id") == student_id and row.get("approval_status") == "APPROVED"])
        if self.fn_name == "complete_student_registration":
            p = self.params
            auth_uid = p["p_auth_user_id"]
            if any(s["email"].lower() == p["p_email"].lower() for s in self.store.tables["students"]):
                raise RuntimeError("A student profile with this email already exists.")
            if any(s["roll_number"].lower() == p["p_roll_number"].lower() for s in self.store.tables["students"]):
                raise RuntimeError(f"Roll Number {p['p_roll_number']} already exists.")
            cls = next(
                c for c in self.store.tables["academic_classes"]
                if c["academic_year"] == p["p_academic_year"] and c["branch"] == p["p_branch"] and c["semester"] == p["p_semester"]
            )
            stu_id = str(uuid.uuid4())
            self.store.tables["students"].append({
                "id": stu_id,
                "auth_user_id": auth_uid,
                "full_name": p["p_full_name"],
                "roll_number": p["p_roll_number"],
                "email": p["p_email"],
                "phone": p["p_phone"],
                "department": p["p_department"],
                "branch": p["p_branch"],
                "academic_year": p["p_academic_year"],
                "semester": p["p_semester"],
                "section": p["p_section"],
                "curriculum_version": p["p_curriculum_version"],
                "selected_minor_stream": p.get("p_selected_minor_stream"),
            })
            self.store.tables["user_roles"].append({"auth_user_id": auth_uid, "role": "student"})
            self.store.tables["student_enrollments"].append({
                "id": str(uuid.uuid4()), "student_id": stu_id, "academic_class_id": cls["id"], "section": p["p_section"]
            })
            if self.store.curriculum_subject_id and cls["id"] == self.store.curriculum_class_id:
                self.store.tables["student_subjects"].append({
                    "id": str(uuid.uuid4()), "student_id": stu_id,
                    "subject_id": self.store.curriculum_subject_id,
                    "academic_class_id": cls["id"], "approval_status": "APPROVED",
                })
            return _MockResp(data={"student_id": stu_id, "academic_class_id": cls["id"], "synced_subjects_count": 8})

        if self.fn_name == "complete_faculty_registration":
            p = self.params
            auth_uid = p["p_auth_user_id"]
            if any(f["employee_id"].lower() == p["p_employee_id"].lower() for f in self.store.tables["faculty"]):
                raise RuntimeError("Employee ID already registered")
            fac_id = str(uuid.uuid4())
            self.store.tables["faculty"].append({
                "id": fac_id,
                "auth_user_id": auth_uid,
                "full_name": p["p_full_name"],
                "employee_id": p["p_employee_id"],
                "email": p["p_email"],
                "phone": p["p_phone"],
                "department": p["p_department"],
                "approval_status": "PENDING",
            })
            self.store.tables["user_roles"].append({"auth_user_id": auth_uid, "role": "faculty"})
            inserted_assignments = 0
            for a in ([] if self.store.skip_faculty_assignment_inserts else (p.get("p_assignments") or [])):
                cls = next(
                    c for c in self.store.tables["academic_classes"]
                    if c["academic_year"] == a["academic_year"] and c["branch"] == a["branch"] and c["semester"] == str(a["semester"])
                )
                self.store.tables["faculty_subjects"].append({
                    "id": str(uuid.uuid4()),
                    "faculty_id": fac_id,
                    "subject_id": a["subject_id"],
                    "academic_class_id": cls["id"],
                    "academic_year": a["academic_year"],
                    "branch": a["branch"],
                    "semester": str(a["semester"]),
                    "section": a.get("section"),
                    "approval_status": "APPROVED",
                })
                inserted_assignments += 1
            return _MockResp(data={
                "faculty_id": fac_id,
                "approval_status": "PENDING",
                "assignments_count": inserted_assignments,
                "assignments_approval_status": "APPROVED",
            })

        if self.fn_name == "get_my_auth_profile":
            if not uid:
                return _MockResp(data={"found": False})
            stu = next((s for s in self.store.tables["students"] if s["auth_user_id"] == uid), None)
            if stu:
                fp = next((f for f in self.store.tables["face_profiles"] if f["student_id"] == stu["id"] and f["consent_status"] == "granted"), None)
                enr = next((e for e in self.store.tables["student_enrollments"] if e["student_id"] == stu["id"]), None)
                return _MockResp(data={
                    **stu,
                    "found": True,
                    "role": "student",
                    "name": stu["full_name"],
                    "roll_no": stu["roll_number"],
                    "academic_class_id": enr["academic_class_id"] if enr else None,
                    "face_enrolled": fp is not None,
                })
            fac = next((f for f in self.store.tables["faculty"] if f["auth_user_id"] == uid), None)
            if fac:
                assigns = [dict(a) for a in self.store.tables["faculty_subjects"] if a["faculty_id"] == fac["id"]]
                return _MockResp(data={
                    **fac,
                    "found": True,
                    "role": "faculty",
                    "name": fac["full_name"],
                    "assignments": assigns,
                })
            role_row = next((r for r in self.store.tables["user_roles"] if r["auth_user_id"] == uid and r["role"] == "admin"), None)
            if role_row:
                return _MockResp(data={"found": True, "role": "admin", "id": uid, "auth_user_id": uid, "name": "Admin", "email": "supa_admin@university.edu"})
            return _MockResp(data={"found": False, "error": "Profile missing"})

        if self.fn_name == "upsert_own_face_profile":
            if self.store.fail_mode == "face_upsert_error":
                raise RuntimeError("Simulated Supabase face_profiles upsert error")
            if self.params.get("p_consent_granted") is not True:
                raise RuntimeError("Explicit biometric consent is required before saving facial templates.")
            stu = next((s for s in self.store.tables["students"] if s["auth_user_id"] == uid), None)
            if not stu:
                raise RuntimeError("Student not found")
            self.store.tables["face_profiles"] = [f for f in self.store.tables["face_profiles"] if f["student_id"] != stu["id"]]
            self.store.tables["face_profiles"].append({
                "student_id": stu["id"],
                "face_embedding": self.params["p_face_embedding"],
                "model_version": self.params["p_model_version"],
                "sample_count": self.params["p_sample_count"],
                "consent_status": "granted",
                "enrolled_at": "2026-12-12T00:00:00Z",
            })
            return _MockResp(data=True)

        if self.fn_name == "get_own_face_enrollment_status":
            stu = next((s for s in self.store.tables["students"] if s["auth_user_id"] == uid), None)
            fp = next((f for f in self.store.tables["face_profiles"] if stu and f["student_id"] == stu["id"]), None)
            if not fp:
                return _MockResp(data={"enrolled": False, "consent_status": "not_enrolled"})
            return _MockResp(data={"enrolled": fp["consent_status"] == "granted", **fp})

        if self.fn_name == "get_own_encrypted_face_embedding":
            stu = next((s for s in self.store.tables["students"] if s["auth_user_id"] == uid), None)
            fp = next((f for f in self.store.tables["face_profiles"] if stu and f["student_id"] == stu["id"] and f["consent_status"] == "granted"), None)
            if not fp:
                return _MockResp(data={"found": False})
            return _MockResp(data={"found": True, "face_embedding": fp["face_embedding"], "consent_status": "granted"})

        if self.fn_name == "delete_own_face_profile":
            if self.store.fail_mode == "face_delete_error":
                raise RuntimeError("Simulated Supabase face_profiles delete error")
            stu = next((s for s in self.store.tables["students"] if s["auth_user_id"] == uid), None)
            if stu:
                updated = False
                for f in self.store.tables["face_profiles"]:
                    if f["student_id"] == stu["id"]:
                        f["face_embedding"] = ""
                        f["consent_status"] = "deletion_requested"
                        updated = True
                return _MockResp(data=updated)
            return _MockResp(data=False)

        raise RuntimeError(f"PGRST202: Could not find function {self.fn_name}")


class _MockSupabaseClient:
    def __init__(self, store: MockSupabaseStore):
        self.store = store
        self._current_uid = None
        self.postgrest = _MockPostgrest()
        self.auth = _MockAuth(store, self)

    def table(self, name: str):
        return _MockTableQuery(self.store, name, self)

    def rpc(self, fn_name: str, params: dict = None):
        return _MockRpcBuilder(self.store, fn_name, params or {}, self)


class PersistentAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_db_path = backend.DB_PATH
        backend.DB_PATH = os.path.join(self.tmp_dir.name, "ephemeral_local.db")
        backend.init_database()
        self.store = MockSupabaseStore()
        local_conn = backend.get_db_connection()
        local_cloud = local_conn.execute("""
            SELECT s.*, ac.academic_year AS class_year, ac.branch AS class_branch,
                   ac.semester AS class_semester
            FROM subjects s JOIN academic_classes ac ON ac.id = s.academic_class_id
            WHERE lower(COALESCE(s.subject_name, s.name)) = 'cloud computing'
              AND ac.academic_year = '3rd Year' AND ac.branch = 'CSE' AND ac.semester = '5'
            LIMIT 1
        """).fetchone()
        local_conn.close()
        self.assertIsNotNone(local_cloud, "Expected local Cloud Computing curriculum fixture")
        remote_class = next(
            row for row in self.store.tables["academic_classes"]
            if row["academic_year"] == "3rd Year" and row["branch"] == "CSE" and row["semester"] == "5"
        )
        remote_subject = dict(local_cloud)
        remote_subject.update({
            "academic_class_id": remote_class["id"], "academic_year": "3rd Year",
            "branch": "CSE", "semester": "5", "is_active": True,
        })
        self.store.tables["subjects"].append(remote_subject)
        self.store.curriculum_subject_id = str(local_cloud["id"])
        self.store.curriculum_class_id = remote_class["id"]
        supabase_auth_service.set_client_factory(lambda _u, _k: self.store.make_client())
        for key in ("logged_in", "role", "user_id", "supa_access_token", "supa_refresh_token", "supabase"):
            try:
                backend.st.session_state.pop(key, None)
            except Exception:
                pass

    def tearDown(self):
        for key in ("logged_in", "role", "user_id", "supa_access_token", "supa_refresh_token", "supabase"):
            try:
                backend.st.session_state.pop(key, None)
            except Exception:
                pass
        supabase_auth_service.set_client_factory(None)
        backend.DB_PATH = self.orig_db_path
        self.tmp_dir.cleanup()

    def _simulate_app_restart(self):
        """Wipes the local ephemeral SQLite file completely and re-initializes fresh empty/demo DB."""
        if os.path.exists(backend.DB_PATH):
            os.remove(backend.DB_PATH)
        backend.init_database()

    def _set_supabase_admin_session(self):
        """Attach an authenticated Admin JWT for Supabase RLS-backed writes."""
        admin_uid = str(uuid.uuid4())
        self.store.tables["user_roles"].append({"auth_user_id": admin_uid, "role": "admin"})
        state = backend.st.session_state
        state["logged_in"] = True
        state["role"] = "admin"
        state["user_id"] = admin_uid
        state["supa_access_token"] = f"at_{admin_uid}_admin"
        state["supa_refresh_token"] = f"rt_{admin_uid}"
        state["supabase"] = self.store.make_client()

    def test_faculty_approval_requires_authenticated_supabase_admin(self):
        faculty_id = str(uuid.uuid4())
        self.store.tables["faculty"].append({
            "id": faculty_id,
            "auth_user_id": str(uuid.uuid4()),
            "approval_status": "PENDING",
        })
        assignment_id = str(uuid.uuid4())
        self.store.tables["faculty_subjects"].append({"id": assignment_id, "approval_status": "PENDING"})

        with self.assertRaisesRegex(RuntimeError, "No authenticated Supabase Admin session"):
            supabase_auth_service.sync_admin_faculty_status_supabase(
                {"logged_in": True}, faculty_id, "APPROVED"
            )
        self.assertEqual(self.store.tables["faculty"][0]["approval_status"], "PENDING")

        non_admin_uid = str(uuid.uuid4())
        session = {
            "logged_in": True,
            "supa_access_token": f"at_{non_admin_uid}_faculty",
            "supa_refresh_token": f"rt_{non_admin_uid}",
            "supabase": self.store.make_client(),
        }
        with self.assertRaisesRegex(RuntimeError, "not recognized as an Admin"):
            supabase_auth_service.sync_admin_faculty_status_supabase(session, faculty_id, "APPROVED")
        self.assertEqual(self.store.tables["faculty"][0]["approval_status"], "PENDING")

    def test_supabase_admin_login_restores_jwt_and_loads_remote_directory(self):
        demo_ok, _, demo_msg = backend.authenticate_user("admin@university.edu", "admin123")
        self.assertFalse(demo_ok)
        self.assertIn("Demo Admin key was not accepted", demo_msg)

        admin_email = "remote.admin@iiitnr.edu.in"
        admin_uid = str(uuid.uuid4())
        self.store.auth_users[admin_email] = {
            "id": admin_uid,
            "email": admin_email,
            "password": "AdminPassword123",
            "metadata": {"full_name": "Remote Admin"},
        }
        self.store.tables["user_roles"].append({"auth_user_id": admin_uid, "role": "admin"})
        faculty_id = str(uuid.uuid4())
        self.store.tables["faculty"].append({
            "id": faculty_id,
            "auth_user_id": str(uuid.uuid4()),
            "full_name": "Pending Faculty",
            "email": "pending.faculty@iiitnr.edu.in",
            "approval_status": "PENDING",
        })

        ok, admin_profile, message = backend.authenticate_user(admin_email, "AdminPassword123")
        self.assertTrue(ok, message)
        self.assertEqual(admin_profile["role"], "admin")
        self.assertTrue(admin_profile.get("supa_access_token"))

        state = backend.st.session_state
        state["logged_in"] = True
        state["role"] = "admin"
        state["user_id"] = admin_profile["id"]
        state["supa_access_token"] = admin_profile["supa_access_token"]
        state["supa_refresh_token"] = admin_profile["supa_refresh_token"]
        state["supabase"] = self.store.make_client()
        faculty = backend.get_all_faculty_with_assignments("PENDING")
        self.assertEqual([f["id"] for f in faculty], [faculty_id])

    def test_demo_admin_capability_is_scoped_and_persists_faculty_status(self):
        demo_key = "demo-key-for-tests-with-32-plus-random-characters"
        faculty_id = str(uuid.uuid4())
        self.store.demo_admin_key = demo_key
        self.store.tables["faculty"].append({
            "id": faculty_id,
            "auth_user_id": str(uuid.uuid4()),
            "full_name": "Demo Pending Faculty",
            "email": "demo.faculty@iiitnr.edu.in",
            "approval_status": "PENDING",
        })
        assignment_id = str(uuid.uuid4())
        self.store.tables["faculty_subjects"].append({"id": assignment_id, "approval_status": "PENDING"})

        with patch.dict(os.environ, {"ATTENDEASE_DEMO_ADMIN_KEY": demo_key}):
            ok, admin_user, message = backend.authenticate_user("admin@university.edu", demo_key)
            self.assertTrue(ok, message)
            self.assertEqual(admin_user.get("demo_admin_key"), demo_key)

        session = {
            "logged_in": True,
            "role": "admin",
            "demo_admin_key": demo_key,
            "supabase": self.store.make_client(),
        }
        remote = supabase_auth_service.fetch_all_faculty_directory_supabase(session)
        self.assertEqual(remote[0]["id"], faculty_id)
        self.assertEqual(remote[0]["approval_status"], "PENDING")
        self.assertTrue(supabase_auth_service.sync_admin_faculty_status_supabase(session, faculty_id, "APPROVED"))
        self.assertEqual(self.store.tables["faculty"][0]["approval_status"], "APPROVED")
        self.assertTrue(supabase_auth_service.sync_admin_assignment_status_supabase(session, assignment_id, "APPROVED"))
        self.assertEqual(self.store.tables["faculty_subjects"][0]["approval_status"], "APPROVED")

        wrong_key_session = {**session, "demo_admin_key": "wrong-key"}
        with self.assertRaisesRegex(RuntimeError, "Unauthorized demo Admin capability"):
            supabase_auth_service.sync_admin_faculty_status_supabase(wrong_key_session, faculty_id, "REJECTED")
        self.assertEqual(self.store.tables["faculty"][0]["approval_status"], "APPROVED")

    def test_01_student_registration_persistence_across_restart_and_no_reregister(self):
        # 1. Student Registration
        ok, stu, msg = backend.register_student(
            full_name="Ananya Rao",
            roll_number="2026CS901",
            email="ananya.rao@iiitnr.edu.in",
            phone="9876543211",
            department="CSE",
            branch="CSE",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
            academic_year="3rd Year",
        )
        self.assertTrue(ok, msg)
        self.assertEqual(self.store.signup_calls, 1)
        self.assertEqual(len(self.store.tables["students"]), 1)
        self.assertTrue(supabase_auth_service.is_valid_uuid(stu["id"]))
        self.assertTrue(supabase_auth_service.is_valid_uuid(stu["auth_user_id"]))

        # Verify no plaintext password stored in SQLite cache OR Supabase student profile
        conn = backend.get_db_connection()
        urow = conn.execute("SELECT password_hash FROM users WHERE lower(email) = ?", ("ananya.rao@iiitnr.edu.in",)).fetchone()
        conn.close()
        self.assertEqual(urow["password_hash"], "__SUPABASE_AUTH_MANAGED__")
        self.assertNotIn("password", self.store.tables["students"][0])

        # Enroll biometric face template while authenticated
        sess_state = {
            "logged_in": True,
            "role": "student",
            "user_id": stu["id"],
            "supa_access_token": stu["supa_access_token"],
            "supa_refresh_token": stu["supa_refresh_token"],
        }
        orig_ss = backend.st.session_state
        try:
            # Simulate enrolling in session
            backend.st.session_state.clear()
            backend.st.session_state.update(sess_state)
            fake_vec = np.ones(128, dtype=np.float32) / np.sqrt(128.0)
            ok_fp, _ = backend.enroll_student_face(stu["id"], fake_vec, sample_count=3, consent_granted=True)
            self.assertTrue(ok_fp)
        finally:
            backend.st.session_state.clear()

        # 2. Simulate closing app / Streamlit Cloud reboot (wipes attendance.db!)
        self._simulate_app_restart()

        # Verify student does NOT exist in freshly wiped SQLite yet
        conn = backend.get_db_connection()
        self.assertIsNone(conn.execute("SELECT id FROM students WHERE lower(email) = ?", ("ananya.rao@iiitnr.edu.in",)).fetchone())
        conn.close()

        # 3 & 5. Existing student logs in AFTER app restart WITHOUT registering again
        ok_login, logged_user, lmsg = backend.authenticate_user("ananya.rao@iiitnr.edu.in", "Password123")
        self.assertTrue(ok_login, lmsg)
        self.assertEqual(self.store.signup_calls, 1, "Login must NEVER call sign_up!")
        self.assertEqual(self.store.signin_calls, 1)
        self.assertEqual(logged_user["role"], "student")
        self.assertEqual(logged_user["roll_number"], "2026CS901")
        self.assertEqual(logged_user["branch"], "CSE")
        self.assertEqual(logged_user["semester"], "5")
        self.assertTrue(logged_user["face_enrolled"], "Enrolled face status must persist across restart!")

        # Curriculum subjects are automatically restored in student profile
        subs = backend.get_student_enrolled_subjects_with_stats(logged_user["id"])
        self.assertIn("Cloud Computing", [s["subject_name"] for s in subs])

    def test_faculty_registration_does_not_report_success_when_rpc_skips_subjects(self):
        self.store.skip_faculty_assignment_inserts = True
        class_row = next(
            row for row in self.store.tables["academic_classes"]
            if row["academic_year"] == "1st Year" and row["branch"] == "CSE" and row["semester"] == "2"
        )
        local_conn = backend.get_db_connection()
        subject = local_conn.execute(
            "SELECT id FROM subjects WHERE name = ? LIMIT 1", ("Operating Systems",)
        ).fetchone()
        local_conn.close()
        self.assertIsNotNone(subject)
        self.store.tables["subjects"].append({
            "id": subject["id"], "code": "CS102", "name": "Operating Systems",
            "subject_code": "CS102", "subject_name": "Operating Systems",
            "academic_class_id": class_row["id"], "academic_year": "1st Year",
            "branch": "CSE", "semester": "2", "is_active": True,
        })

        ok, profile, message = supabase_auth_service.register_faculty_supabase(
            full_name="Faculty Without Assignments",
            email="faculty.no.assignments@iiitnr.edu.in",
            employee_id="EMP-NO-ASG",
            phone="9876501122",
            department="CSE",
            password="Password123",
            assignments=[{
                "academic_year": "1st Year", "branch": "CSE", "semester": "2",
                "section": None, "subject_id": subject["id"],
            }],
        )
        self.assertFalse(ok)
        self.assertIsNone(profile)
        self.assertIn("did not confirm that every selected subject was saved as approved", message)
        self.assertEqual(self.store.tables["faculty_subjects"], [])

    def test_02_faculty_registration_pending_approval_and_restart_persistence(self):
        # Supabase mode now reads the remote catalogue. Provide an explicit
        # remote fixture rather than relying on the locally seeded SQLite rows.
        remote_class = next(
            row for row in self.store.tables["academic_classes"]
            if row["academic_year"] == "1st Year" and row["branch"] == "CSE" and row["semester"] == "2"
        )
        local_conn = backend.get_db_connection()
        local_subject = local_conn.execute(
            "SELECT id FROM subjects WHERE name = ? LIMIT 1", ("Operating Systems",)
        ).fetchone()
        local_conn.close()
        self.assertIsNotNone(local_subject)
        remote_subject = {
            "id": local_subject["id"], "code": "CS102", "name": "Operating Systems",
            "subject_code": "CS102", "subject_name": "Operating Systems",
            "academic_class_id": remote_class["id"], "academic_year": "1st Year",
            "branch": "CSE", "semester": "2", "subject_type": "Theory",
            "subject_category": "Compulsory", "is_compulsory": True,
            "curriculum_version": "IIITNR-BTech-v1", "is_active": True,
        }
        self.store.tables.setdefault("subjects", []).append(remote_subject)
        client = self.store.make_client()
        old_state = dict(backend.st.session_state)
        backend.st.session_state.clear()
        backend.st.session_state.update({
            "logged_in": True, "supa_access_token": "test-access-token", "supabase": client,
        })
        try:
            subs = backend.get_subjects_for_class("1st Year", "CSE", "2")
        finally:
            backend.st.session_state.clear()
            backend.st.session_state.update(old_state)
        os_sub = next(s for s in subs if s["subject_name"] == "Operating Systems")

        # Register faculty (PENDING approval, optional NULL section)
        # Assignment validation also reads the authenticated remote catalogue.
        with patch.object(backend, "_get_authenticated_subject_client", return_value=client):
            ok_f, fac, fmsg = backend.register_faculty_with_assignments(
                full_name="Dr. Kavita Iyer",
                email="kavita.iyer@iiitnr.edu.in",
                employee_id="EMP7788",
                phone="9876509988",
                department="CSE",
                password="Password123",
                confirm_password="Password123",
                assignments=[{
                    "academic_year": "1st Year",
                    "branch": "CSE",
                    "semester": "2",
                    "section": None,
                    "subject_id": os_sub["id"],
                }],
            )
        self.assertTrue(ok_f, fmsg)
        self.assertEqual(fac["approval_status"], "PENDING")
        self.assertEqual(fac["assignments_count"], 1)
        self.assertEqual(self.store.tables["faculty_subjects"][0]["approval_status"], "APPROVED")

        # Restart app -> Faculty logs in while PENDING
        self._simulate_app_restart()
        ok_l1, fac_login1, _ = backend.authenticate_user("kavita.iyer@iiitnr.edu.in", "Password123")
        self.assertTrue(ok_l1)
        self.assertEqual(fac_login1["role"], "faculty")
        self.assertEqual(fac_login1["approval_status"], "PENDING")
        asg_id = self.store.tables["faculty_subjects"][0]["id"]
        # Pending faculty cannot start attendance
        ok_start_pending, _, _, pend_msg = backend.start_assignment_attendance_session(fac_login1["id"], asg_id)
        self.assertFalse(ok_start_pending)
        self.assertIn("Supabase attendance is unavailable", pend_msg)

        # Admin approves faculty & assignment -> persists in Supabase across another restart
        self._set_supabase_admin_session()
        pending_directory = backend.get_all_faculty_with_assignments("PENDING")
        self.assertTrue(any(f["id"] == fac_login1["id"] for f in pending_directory))
        pending_faculty = next(f for f in pending_directory if f["id"] == fac_login1["id"])
        self.assertEqual(pending_faculty["approval_status"], "PENDING")
        self.assertEqual(len(pending_faculty["assignments"]), 1)
        self.assertEqual(pending_faculty["assignments"][0]["subject_id"], os_sub["id"])
        self.assertEqual(pending_faculty["assignments"][0]["approval_status"], "APPROVED")
        self.assertTrue(backend.admin_set_faculty_status("admin", fac_login1["id"], "APPROVED")[0])
        self.assertEqual(
            next(f for f in self.store.tables["faculty"] if f["id"] == fac_login1["id"])["approval_status"],
            "APPROVED",
        )
        self.assertEqual(
            next(a for a in self.store.tables["faculty_subjects"] if a["id"] == asg_id)["approval_status"],
            "APPROVED",
            "Selected subjects must be approved independently of the faculty account status.",
        )

        # Supabase is authoritative even if the local cache on this app
        # instance has not received the Admin's assignment update.
        faculty_state = backend.st.session_state
        faculty_state.update({
            "logged_in": True, "role": "faculty", "user_id": fac_login1["id"],
            "supa_access_token": fac_login1["supa_access_token"],
            "supa_refresh_token": fac_login1["supa_refresh_token"],
            "supabase": self.store.make_client(),
        })
        local_conn = backend.get_db_connection()
        local_conn.execute(
            "UPDATE faculty_subjects SET approval_status = 'PENDING' WHERE id = ?", (asg_id,)
        )
        local_conn.commit()
        local_conn.close()
        remote_approved = backend.get_faculty_assignments(fac_login1["id"], approved_only=True)
        self.assertEqual([a["id"] for a in remote_approved], [asg_id])
        self.assertEqual(remote_approved[0]["approval_status"], "APPROVED")

        self._simulate_app_restart()
        ok_l2, fac_login2, _ = backend.authenticate_user("kavita.iyer@iiitnr.edu.in", "Password123")
        self.assertTrue(ok_l2)
        self.assertEqual(fac_login2["approval_status"], "APPROVED")
        state = backend.st.session_state
        state["logged_in"] = True
        state["role"] = "faculty"
        state["user_id"] = fac_login2["id"]
        state["supa_access_token"] = fac_login2["supa_access_token"]
        state["supa_refresh_token"] = fac_login2["supa_refresh_token"]
        state["supabase"] = self.store.make_client()
        fresh_fac_profile = backend.get_faculty_profile(fac_login2["id"])
        self.assertEqual(fresh_fac_profile["approval_status"], "APPROVED")
        approved_list = backend.get_faculty_assignments(fac_login2["id"], approved_only=True)
        self.assertEqual(len(approved_list), 1)
        self.assertIsNone(approved_list[0]["section"])
        ok_start_app, sess, _, start_msg = backend.start_assignment_attendance_session(fac_login2["id"], asg_id)
        self.assertFalse(ok_start_app)
        self.assertIsNone(sess)
        self.assertIn("atomic attendance persistence", start_msg)

        # Rejection also round-trips through the authoritative Supabase profile.
        self._set_supabase_admin_session()
        self.assertTrue(backend.admin_set_faculty_status("admin", fac_login2["id"], "REJECTED")[0])
        self._simulate_app_restart()
        ok_l3, fac_login3, _ = backend.authenticate_user("kavita.iyer@iiitnr.edu.in", "Password123")
        self.assertTrue(ok_l3)
        self.assertEqual(fac_login3["approval_status"], "REJECTED")

    def test_03_incorrect_password_duplicate_registration_and_missing_profile(self):
        # Register one student
        ok, _, msg = backend.register_student(
            full_name="Rohan Verma",
            roll_number="2026DS201",
            email="rohan.v@iiitnr.edu.in",
            phone="9876543222",
            department="DSAI",
            branch="DSAI",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
            academic_year="3rd Year",
        )
        self.assertTrue(ok, msg)

        # Incorrect password MUST be rejected (even when cached locally!)
        bad_ok, bad_user, bad_msg = backend.authenticate_user("rohan.v@iiitnr.edu.in", "WrongPassword99")
        self.assertFalse(bad_ok)
        self.assertIsNone(bad_user)
        self.assertIn("invalid", bad_msg.lower())

        # Duplicate email rejected cleanly
        d1_ok, _, d1_msg = backend.register_student(
            full_name="Clone Email",
            roll_number="2026DS999",
            email="rohan.v@iiitnr.edu.in",
            phone="9876543223",
            department="DSAI",
            branch="DSAI",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
        )
        self.assertFalse(d1_ok)
        self.assertIn("exists", d1_msg.lower())

        # Duplicate roll number rejected cleanly without creating duplicate auth user
        d2_ok, _, d2_msg = backend.register_student(
            full_name="Clone Roll",
            roll_number="2026DS201",
            email="unique.other@iiitnr.edu.in",
            phone="9876543224",
            department="DSAI",
            branch="DSAI",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
        )
        self.assertFalse(d2_ok)
        self.assertIn("unique", d2_msg.lower())
        self.assertNotIn("unique.other@iiitnr.edu.in", self.store.auth_users)

        # Missing profile: Auth user exists, but `students`/`faculty`/`user_roles` row missing -> rejected!
        orphan_uid = str(uuid.uuid4())
        self.store.auth_users["orphan@iiitnr.edu.in"] = {
            "id": orphan_uid,
            "email": "orphan@iiitnr.edu.in",
            "password": "Password123",
            "metadata": {"role": "student"},
        }
        miss_ok, miss_user, miss_msg = backend.authenticate_user("orphan@iiitnr.edu.in", "Password123")
        self.assertFalse(miss_ok)
        self.assertIsNone(miss_user)
        self.assertIn("profile", miss_msg.lower())
        self.assertEqual(len(self.store.tables["students"]), 1, "Login must NOT create a missing profile!")

    def test_04_logout_relogin_multi_session_isolation_and_connection_failure(self):
        # Register Student A and Student B
        ok_a, stu_a, _ = backend.register_student(
            full_name="Student Alpha", roll_number="2026EC101", email="alpha@iiitnr.edu.in",
            phone="9876543101", department="ECE", branch="ECE", semester="5", section="A",
            password="Password123", confirm_password="Password123", academic_year="3rd Year",
        )
        ok_b, stu_b, _ = backend.register_student(
            full_name="Student Beta", roll_number="2026EC102", email="beta@iiitnr.edu.in",
            phone="9876543102", department="ECE", branch="ECE", semester="5", section="B",
            password="Password123", confirm_password="Password123", academic_year="3rd Year",
        )
        self.assertTrue(ok_a and ok_b)

        # Simulate separate concurrent browser session_states for Student A & Student B
        ok1, ua, _ = backend.authenticate_user("alpha@iiitnr.edu.in", "Password123")
        ok2, ub, _ = backend.authenticate_user("beta@iiitnr.edu.in", "Password123")
        self.assertTrue(ok1 and ok2)

        ss_a = {"logged_in": True, "user_id": ua["id"], "supa_access_token": ua["supa_access_token"], "supa_refresh_token": ua["supa_refresh_token"]}
        ss_b = {"logged_in": True, "user_id": ub["id"], "supa_access_token": ub["supa_access_token"], "supa_refresh_token": ub["supa_refresh_token"]}
        client_a = backend.restore_supabase_session(ss_a)
        client_b = backend.restore_supabase_session(ss_b)
        self.assertIsNot(client_a, client_b)
        self.assertEqual(client_a.rpc("get_my_auth_profile", {}).execute().data["id"], ua["id"])
        self.assertEqual(client_b.rpc("get_my_auth_profile", {}).execute().data["id"], ub["id"])

        # Logout User A, verify subsequent login works cleanly
        client_a.auth.sign_out()
        self.assertEqual(self.store.signout_calls, 1)
        ok_re, u_re, _ = backend.authenticate_user("alpha@iiitnr.edu.in", "Password123")
        self.assertTrue(ok_re)
        self.assertEqual(u_re["id"], ua["id"])

        # Supabase connection failure during registration & login reports clear error cleanly
        self.store.fail_mode = "connect_error"
        fail_reg_ok, _, fail_reg_msg = backend.register_student(
            full_name="Offline Fail", roll_number="2026EC999", email="off@iiitnr.edu.in",
            phone="9876543999", department="ECE", branch="ECE", semester="5", section="A",
            password="Password123", confirm_password="Password123",
        )
        self.assertFalse(fail_reg_ok)
        self.assertIn("connect", fail_reg_msg.lower())

        fail_log_ok, _, fail_log_msg = backend.authenticate_user("alpha@iiitnr.edu.in", "Password123")
        self.assertFalse(fail_log_ok)
        self.assertIn("connect", fail_log_msg.lower())

    def test_05_streamlit_ui_registration_restart_and_login_flow(self):
        from streamlit.testing.v1 import AppTest

        # 1. Register via app.py Quick Registration tab (entrypoint = app.py so switch_page works!)
        at_home_reg = AppTest.from_file(os.path.join(PROJECT_ROOT, "app.py"), default_timeout=15)
        at_home_reg.run()
        self.assertFalse(at_home_reg.exception, f"app.py initial load failed: {at_home_reg.exception}")

        for ti in at_home_reg.text_input:
            ph = ti.placeholder or ""
            if "Jordan Smith" in ph:
                ti.set_value("UI Persist Student")
            elif "jordan.s@university.edu" in ph:
                ti.set_value("ui.persist@iiitnr.edu.in")
            elif "2026CS105" in ph:
                ti.set_value("2026CS950")
            elif "9876543210" in ph:
                ti.set_value("9876500123")
            elif "Min 6 chars" in ph:
                ti.set_value("Password123")
            elif "Re-enter password" in ph:
                ti.set_value("Password123")

        for btn in at_home_reg.button:
            if "Register Student" in (btn.label or ""):
                btn.click()
                break
        at_home_reg.run()
        self.assertFalse(at_home_reg.exception, f"app.py registration submit raised: {at_home_reg.exception}")
        self.assertTrue(at_home_reg.session_state["logged_in"])
        stu_id = at_home_reg.session_state["user_id"]

        # 2. Simulate container restart (wipe local DB) & fresh browser session on app.py
        self._simulate_app_restart()

        at_home = AppTest.from_file(os.path.join(PROJECT_ROOT, "app.py"), default_timeout=15)
        at_home.run()
        self.assertFalse(at_home.exception, f"app.py failed: {at_home.exception}")

        for ti in at_home.text_input:
            ph = ti.placeholder or ""
            if "name@university.edu" in ph:
                ti.set_value("ui.persist@iiitnr.edu.in")
            elif "Enter your account password" in ph:
                ti.set_value("Password123")
        for btn in at_home.button:
            if "Sign In to Workspace" in (btn.label or ""):
                btn.click()
                break
        at_home.run()
        self.assertFalse(at_home.exception, f"app.py login raised: {at_home.exception}")
        self.assertTrue(at_home.session_state["logged_in"])
        self.assertEqual(at_home.session_state["user_id"], stu_id)
        self.assertEqual(at_home.session_state["roll_no"], "2026CS950")

        # 3. Verify normal Streamlit rerun on Student Dashboard preserves session without accidental logout
        at_stu = AppTest.from_file(os.path.join(PROJECT_ROOT, "pages/student.py"), default_timeout=15)
        at_stu.session_state["logged_in"] = True
        at_stu.session_state["role"] = "student"
        at_stu.session_state["user_id"] = stu_id
        at_stu.session_state["name"] = "UI Persist Student"
        at_stu.session_state["email"] = "ui.persist@iiitnr.edu.in"
        at_stu.session_state["roll_no"] = "2026CS950"
        at_stu.session_state["supa_access_token"] = at_home.session_state["supa_access_token"]
        at_stu.session_state["supa_refresh_token"] = at_home.session_state["supa_refresh_token"]
        at_stu.run()
        at_stu.run()  # Second rerun must preserve logged_in and curriculum subjects
        self.assertFalse(at_stu.exception)
        self.assertTrue(at_stu.session_state["logged_in"])
        self.assertIn("Cloud Computing", "\n".join(m.value for m in at_stu.markdown))

    def test_06_biometric_consent_sync_failure_and_deletion_reliability(self):
        ok, stu, msg = backend.register_student(
            full_name="Biometric Guard Student",
            roll_number="2026CS960",
            email="bio.guard@iiitnr.edu.in",
            phone="9876543960",
            department="CSE",
            branch="CSE",
            semester="5",
            section="A",
            password="Password123",
            confirm_password="Password123",
            academic_year="3rd Year",
        )
        self.assertTrue(ok, msg)
        stu_id = stu["id"]

        backend.st.session_state.clear()
        backend.st.session_state.update({
            "logged_in": True, "role": "student", "user_id": stu_id,
            "supa_access_token": stu["supa_access_token"],
            "supa_refresh_token": stu["supa_refresh_token"],
        })

        # Attendance-session helpers in this biometric retention test exercise the
        # SQLite compatibility path; add its local enrollment fixture explicitly.
        conn = backend.get_db_connection()
        class_row = conn.execute(
            "SELECT academic_class_id FROM student_enrollments WHERE student_id = ? LIMIT 1",
            (stu_id,),
        ).fetchone()
        subject_row = conn.execute(
            "SELECT id FROM subjects WHERE lower(COALESCE(subject_name, name)) = 'cloud computing' "
            "AND academic_class_id = ? LIMIT 1", (class_row["academic_class_id"],),
        ).fetchone() if class_row else None
        self.assertIsNotNone(subject_row)
        conn.execute(
            "INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at) "
            "VALUES (?, ?, ?, ?, 'APPROVED', ?)",
            (f"ss_test_{stu_id}", stu_id, subject_row["id"], class_row["academic_class_id"], "2026-01-01T00:00:00Z"),
        )
        conn.commit()
        conn.close()

        # Record a sample attendance entry to verify deletion never deletes attendance history
        subs = backend.get_student_enrolled_subjects_with_stats(stu_id)
        cloud_sub = next(s for s in subs if s["subject_name"] == "Cloud Computing")
        # These legacy attendance helpers intentionally exercise SQLite mode.
        with patch.object(backend, "is_supabase_active", return_value=False):
            sess = backend.create_faculty_session(
                "fac_01", "Dr. Marcus Vance", cloud_sub["id"], "Consent Preservation Check", 15, ["QR"], class_section="Section A", section="A"
            )
            self.assertTrue(backend.manual_mark_student(sess["id"], stu_id, stu["full_name"], "present", actor_faculty_id="fac_01"))

        vec_v1 = np.ones(128, dtype=np.float32) / np.sqrt(128.0)
        vec_v2 = -np.ones(128, dtype=np.float32) / np.sqrt(128.0)

        try:
            backend.st.session_state.clear()
            backend.st.session_state.update({
                "logged_in": True,
                "role": "student",
                "user_id": stu_id,
                "supa_access_token": stu["supa_access_token"],
                "supa_refresh_token": stu["supa_refresh_token"],
            })

            # 1. Consent omitted -> MUST be rejected (default consent_granted=False)
            ok_omit, msg_omit = backend.enroll_student_face(stu_id, vec_v1)
            self.assertFalse(ok_omit)
            self.assertIn("consent", msg_omit.lower())

            # 2. Consent denied -> MUST be rejected
            ok_deny, msg_deny = backend.enroll_student_face(stu_id, vec_v1, sample_count=3, consent_granted=False)
            self.assertFalse(ok_deny)
            self.assertIn("consent", msg_deny.lower())

            # Direct RPC call without p_consent_granted=True -> MUST be rejected
            client = backend.restore_supabase_session(backend.st.session_state)
            with self.assertRaises(RuntimeError):
                client.rpc("upsert_own_face_profile", {
                    "p_face_embedding": "enc",
                    "p_model_version": "v1",
                    "p_sample_count": 3,
                }).execute()

            # 3. Supabase enrollment failure BEFORE any enrollment -> MUST fail without writing SQLite granted row
            self.store.fail_mode = "face_upsert_error"
            ok_sb_fail, msg_sb_fail = backend.enroll_student_face(stu_id, vec_v1, sample_count=3, consent_granted=True)
            self.assertFalse(ok_sb_fail)
            self.assertIn("synchronization failed", msg_sb_fail.lower())
            self.assertFalse(backend.get_face_enrollment_status(stu_id)["enrolled"])

            # 4. Consent granted + Supabase up -> succeeds
            self.store.fail_mode = None
            ok_grant, msg_grant = backend.enroll_student_face(stu_id, vec_v1, sample_count=3, consent_granted=True)
            self.assertTrue(ok_grant, msg_grant)
            self.assertTrue(backend.get_face_enrollment_status(stu_id)["enrolled"])
            dec_v1, _ = backend._get_decrypted_embedding_server_only(stu_id)
            self.assertIsNotNone(dec_v1)

            # 5. Supabase re-enrollment failure -> existing valid template (vec_v1) preserved intact!
            self.store.fail_mode = "face_upsert_error"
            ok_re_fail, _ = backend.enroll_student_face(stu_id, vec_v2, sample_count=3, consent_granted=True)
            self.assertFalse(ok_re_fail)
            dec_after_fail, _ = backend._get_decrypted_embedding_server_only(stu_id)
            self.assertIsNotNone(dec_after_fail)
            self.assertAlmostEqual(float(np.dot(dec_after_fail, vec_v1)), 1.0, places=5)

            # 6. Supabase deletion failure -> local consent revoked immediately, verification blocked, returns False!
            self.store.fail_mode = "face_delete_error"
            ok_del_partial, msg_del_partial = backend.delete_student_biometric_data(stu_id)
            self.assertFalse(ok_del_partial)
            self.assertIn("revoked", msg_del_partial.lower())
            self.assertIn("could not be confirmed", msg_del_partial.lower())
            self.assertFalse(backend.get_face_enrollment_status(stu_id)["enrolled"])
            dec_revoked, rev_msg = backend._get_decrypted_embedding_server_only(stu_id)
            self.assertIsNone(dec_revoked, "Revoked consent MUST prevent verification even if remote copy still exists!")
            self.assertIn("revoked", rev_msg.lower())

            # 7. Confirmed deletion once Supabase recovers -> returns True & purges remote copy too
            self.store.fail_mode = None
            ok_del_full, msg_del_full = backend.delete_student_biometric_data(stu_id)
            self.assertTrue(ok_del_full, msg_del_full)
            self.assertIn("permanently purged", msg_del_full.lower())
            self.assertFalse(backend.get_face_enrollment_status(stu_id)["enrolled"])

            # 8. Student profile & attendance history strictly preserved!
            prof_after = backend.get_student_profile(stu_id)
            self.assertTrue(prof_after["found"])
            self.assertEqual(prof_after["roll_number"], "2026CS960")
            conn = backend.get_db_connection()
            preserved_rows = conn.execute(
                "SELECT COUNT(*) FROM attendance_records WHERE student_id = ?", (stu_id,)
            ).fetchone()[0]
            conn.close()
            self.assertEqual(preserved_rows, 1)

            # Missing profile returns found=False without fake 100% or fake email
            missing_p = backend.get_student_profile("stu_does_not_exist")
            self.assertFalse(missing_p["found"])
            self.assertIsNone(missing_p["overall_pct"])
            self.assertEqual(missing_p["email"], "")
        finally:
            self.store.fail_mode = None
            backend.st.session_state.clear()


if __name__ == "__main__":
    unittest.main()
