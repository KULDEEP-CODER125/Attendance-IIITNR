"""
AttendEase - Persistent Supabase Authentication & Profile Service
Handles:
  - Supabase client initialization & per-session token restoration/refresh
  - Permanent student & faculty registration via Supabase Auth + PostgreSQL
  - Login via sign_in_with_password (never creates accounts on login)
  - Role & profile hydration (Student / Faculty / Admin) across app restarts
  - Secure biometric status/upsert via SECURITY DEFINER RPCs (no public embedding read)
  - Clear differentiation between invalid credentials, missing profiles, and DB/network errors
"""

import os
import re
import uuid
import hmac
from typing import Any, Callable, Dict, List, Optional, Tuple


_CLIENT_FACTORY: Optional[Callable[[str, str], Any]] = None
_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def is_valid_uuid(value: Any) -> bool:
    return bool(value and _UUID_RE.match(str(value).strip()))


def set_client_factory(factory: Optional[Callable[[str, str], Any]]) -> None:
    """Allows automated tests to inject an isolated mocked Supabase client factory."""
    global _CLIENT_FACTORY
    _CLIENT_FACTORY = factory


def get_supabase_credentials() -> Tuple[str, str]:
    """Reads Supabase URL and anon/publishable key from environment or st.secrets (never exposes service_role)."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_KEY", "").strip()
    if url and key:
        return url, key

    try:
        import streamlit as st
        if hasattr(st, "secrets") and "SUPABASE_URL" in st.secrets and "SUPABASE_KEY" in st.secrets:
            url = str(st.secrets["SUPABASE_URL"]).strip()
            key = str(st.secrets["SUPABASE_KEY"]).strip()
            if url and key and "YOUR_" not in url and "YOUR_" not in key:
                return url, key
    except Exception:
        pass
    return "", ""


def get_demo_admin_key() -> str:
    """Returns the optional high-entropy demo Admin capability from server config."""
    value = os.environ.get("ATTENDEASE_DEMO_ADMIN_KEY", "").strip()
    if value:
        return value if len(value) >= 32 else ""
    try:
        import streamlit as st
        if hasattr(st, "secrets"):
            value = str(st.secrets.get("ATTENDEASE_DEMO_ADMIN_KEY", "")).strip()
            return value if len(value) >= 32 else ""
    except Exception:
        pass
    return ""


def authenticate_demo_admin_password(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Builds a demo Admin session only when the operator supplies the configured secret."""
    key = get_demo_admin_key()
    if email.strip().lower() != "admin@university.edu" or not key or not hmac.compare_digest(password or "", key):
        return None
    return {
        "id": "demo_admin",
        "auth_user_id": "demo_admin",
        "name": "University Administrator",
        "email": "admin@university.edu",
        "department": "Administration",
        "role": "admin",
        "approval_status": "APPROVED",
        "demo_admin_key": key,
    }


def is_supabase_enabled(is_default_db: bool = True) -> bool:
    """
    Returns True when a mocked client factory is active, OR when running against the
    primary app database with valid SUPABASE_URL + SUPABASE_KEY configured.
    Prevents isolated SQLite tests (which swap DB_PATH without mocking Supabase)
    from touching live production Supabase.
    """
    if _CLIENT_FACTORY is not None:
        return True
    if os.environ.get("ATTENDEASE_DISABLE_SUPABASE", "").strip() == "1":
        return False
    if not is_default_db:
        return False
    url, key = get_supabase_credentials()
    return bool(url and key)


def create_supabase_client() -> Any:
    """Creates a fresh per-session Supabase client (or test mock client)."""
    if _CLIENT_FACTORY is not None:
        url, key = get_supabase_credentials()
        return _CLIENT_FACTORY(url or "https://mock.supabase.co", key or "mock-anon-key")

    url, key = get_supabase_credentials()
    if not url or not key:
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except Exception:
        return None


def attach_session_tokens(client: Any, access_token: Optional[str], refresh_token: Optional[str] = None) -> None:
    """Binds a user's JWT onto the Supabase client so PostgREST & RPCs execute with auth.uid()."""
    if client is None or not access_token:
        return
    try:
        if hasattr(client, "postgrest") and hasattr(client.postgrest, "auth"):
            client.postgrest.auth(access_token)
    except Exception:
        pass
    try:
        if refresh_token and hasattr(client, "auth") and hasattr(client.auth, "set_session"):
            client.auth.set_session(access_token, refresh_token)
    except Exception:
        # Keep postgrest JWT header attached even if refresh token isn't needed or offline
        pass


def restore_supabase_session(session_state: Any, is_default_db: bool = True) -> Any:
    """
    Restores or refreshes the authenticated Supabase client in `session_state`
    across Streamlit reruns without overwriting authenticated tokens or causing
    accidental logouts.
    """
    if session_state is None or not is_supabase_enabled(is_default_db=is_default_db):
        return None

    client = session_state.get("supabase")
    if client is None:
        client = create_supabase_client()
        if client is None:
            return None
        session_state["supabase"] = client

    access_token = session_state.get("supa_access_token")
    refresh_token = session_state.get("supa_refresh_token")

    if session_state.get("logged_in") and access_token:
        try:
            if hasattr(client, "postgrest") and hasattr(client.postgrest, "auth"):
                client.postgrest.auth(access_token)
            if refresh_token and hasattr(client, "auth") and hasattr(client.auth, "set_session"):
                res = client.auth.set_session(access_token, refresh_token)
                new_sess = getattr(res, "session", None)
                if new_sess is not None:
                    new_at = getattr(new_sess, "access_token", None)
                    new_rt = getattr(new_sess, "refresh_token", None)
                    if new_at:
                        session_state["supa_access_token"] = new_at
                        if hasattr(client, "postgrest") and hasattr(client.postgrest, "auth"):
                            client.postgrest.auth(new_at)
                    if new_rt:
                        session_state["supa_refresh_token"] = new_rt
        except Exception as exc:
            # Attempt token refresh only if session expired; ignore transient network errors
            if refresh_token and "expired" in str(exc).lower() and hasattr(client.auth, "refresh_session"):
                try:
                    ref_res = client.auth.refresh_session(refresh_token)
                    ref_sess = getattr(ref_res, "session", None)
                    if ref_sess is not None:
                        session_state["supa_access_token"] = getattr(ref_sess, "access_token", access_token)
                        session_state["supa_refresh_token"] = getattr(ref_sess, "refresh_token", refresh_token)
                        attach_session_tokens(
                            client,
                            session_state.get("supa_access_token"),
                            session_state.get("supa_refresh_token"),
                        )
                except Exception:
                    pass
    return client


def _err_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)}".lower()


def is_connection_error(exc: Exception) -> bool:
    txt = _err_text(exc)
    markers = (
        "connecterror",
        "connectionerror",
        "timeout",
        "timed out",
        "nodename nor servname",
        "name or service not known",
        "network is unreachable",
        "connection refused",
        "temporary failure in name resolution",
        "sslerror",
        "502 bad gateway",
        "503 service unavailable",
        "504 gateway timeout",
    )
    return any(m in txt for m in markers)


def is_duplicate_auth_error(exc: Exception) -> bool:
    txt = _err_text(exc)
    return any(m in txt for m in ("already registered", "already exists", "user_already_exists", "duplicate key"))


def is_email_not_confirmed_error(exc: Exception) -> bool:
    txt = _err_text(exc)
    return "email not confirmed" in txt or "email_not_confirmed" in txt


def is_invalid_credentials_error(exc: Exception) -> bool:
    txt = _err_text(exc)
    return "invalid login credentials" in txt or "invalid_credentials" in txt


def is_rpc_missing_error(exc: Exception) -> bool:
    txt = _err_text(exc)
    return "pgrst202" in txt or "could not find the function" in txt or ("function" in txt and "does not exist" in txt)


def _extract_session_tokens(auth_response: Any) -> Tuple[Optional[str], Optional[str]]:
    sess = getattr(auth_response, "session", None)
    if sess is None and isinstance(auth_response, dict):
        sess = auth_response.get("session")
    if sess is None:
        return None, None
    if isinstance(sess, dict):
        return sess.get("access_token"), sess.get("refresh_token")
    return getattr(sess, "access_token", None), getattr(sess, "refresh_token", None)


def _extract_auth_user(auth_response: Any) -> Tuple[Optional[str], Optional[Dict[str, Any]], bool]:
    """Returns (user_id, user_metadata, is_obfuscated_duplicate_signup)."""
    user = getattr(auth_response, "user", None)
    if user is None and isinstance(auth_response, dict):
        user = auth_response.get("user")
    if user is None:
        return None, None, False
    if isinstance(user, dict):
        uid = user.get("id")
        meta = user.get("user_metadata") or {}
        identities = user.get("identities")
    else:
        uid = getattr(user, "id", None)
        meta = getattr(user, "user_metadata", None) or {}
        identities = getattr(user, "identities", None)
    # In Supabase v2 with email confirmation on, signing up an existing email returns
    # a fake User with identities == [] instead of raising an error.
    is_obf_dup = identities is not None and isinstance(identities, list) and len(identities) == 0
    return (str(uid) if uid else None), (dict(meta) if isinstance(meta, dict) else {}), is_obf_dup


def _resolve_supabase_class_id(client: Any, academic_year: str, branch: str, semester: str) -> Optional[str]:
    try:
        res = (
            client.table("academic_classes")
            .select("id")
            .eq("academic_year", academic_year)
            .eq("branch", branch)
            .eq("semester", str(semester))
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        if rows:
            return str(rows[0]["id"])
    except Exception:
        pass
    return None


def check_remote_student_uniqueness(client: Any, email_clean: str, roll_clean: str) -> Optional[str]:
    """Checks Supabase `students` table before calling Auth sign_up to prevent orphan auth accounts."""
    try:
        r_email = client.table("students").select("id").ilike("email", email_clean).limit(1).execute()
        if getattr(r_email, "data", None):
            return "A student profile with this email address already exists."
        r_roll = client.table("students").select("id").ilike("roll_number", roll_clean).limit(1).execute()
        if getattr(r_roll, "data", None):
            return f"Roll Number '{roll_clean}' is already registered. Roll numbers must be unique."
    except Exception as exc:
        if is_connection_error(exc):
            return f"Unable to connect to the Supabase database: {str(exc)}"
    return None


def check_remote_faculty_uniqueness(client: Any, email_clean: str, emp_clean: str) -> Optional[str]:
    """Checks Supabase `faculty` table for duplicate email or employee ID."""
    try:
        r_email = client.table("faculty").select("id").ilike("email", email_clean).limit(1).execute()
        if getattr(r_email, "data", None):
            return "A faculty profile with this Email already exists."
        r_emp = client.table("faculty").select("id").ilike("employee_id", emp_clean).limit(1).execute()
        if getattr(r_emp, "data", None):
            return f"Employee ID '{emp_clean}' is already registered. Employee IDs must be unique."
    except Exception as exc:
        if is_connection_error(exc):
            return f"Unable to connect to the Supabase database: {str(exc)}"
    return None


def register_student_supabase(
    *,
    full_name: str,
    roll_number: str,
    email: str,
    phone: str,
    department: str,
    branch: str,
    academic_year: str,
    semester: str,
    section: str,
    password: str,
    curriculum_version: str,
    selected_minor_stream: Optional[str] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Permanently registers a student in Supabase Auth + Supabase PostgreSQL (`students`,
    `user_roles`, `student_enrollments`, `student_subjects`).
    """
    client = create_supabase_client()
    if client is None:
        return False, None, "Supabase client could not be initialized. Check SUPABASE_URL and SUPABASE_KEY."

    email_clean = email.strip().lower()
    roll_clean = roll_number.strip().upper()

    dup_err = check_remote_student_uniqueness(client, email_clean, roll_clean)
    if dup_err:
        return False, None, dup_err

    # 1. Create Supabase Auth account
    try:
        auth_res = client.auth.sign_up({
            "email": email_clean,
            "password": password,
            "options": {
                "data": {
                    "full_name": full_name.strip(),
                    "roll_number": roll_clean,
                    "role": "student",
                    "branch": branch,
                    "academic_year": academic_year,
                    "semester": str(semester),
                    "section": section,
                }
            },
        })
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Database/Auth connection failed during registration: {str(exc)}"
        if is_duplicate_auth_error(exc):
            return False, None, "An account with this email address already exists. Please sign in instead."
        return False, None, f"Authentication registration failed: {str(exc)}"

    auth_uid, _, is_dup_obf = _extract_auth_user(auth_res)
    if is_dup_obf or not auth_uid:
        return False, None, "An account with this email address already exists. Please sign in instead."

    access_token, refresh_token = _extract_session_tokens(auth_res)
    if access_token:
        attach_session_tokens(client, access_token, refresh_token)

    # 2. Persist permanent profile in Supabase PostgreSQL (RPC first, direct table fallback)
    student_id: Optional[str] = None
    class_id: Optional[str] = None
    synced_count = 0

    try:
        rpc_res = client.rpc("complete_student_registration", {
            "p_auth_user_id": auth_uid,
            "p_full_name": full_name.strip(),
            "p_roll_number": roll_clean,
            "p_email": email_clean,
            "p_phone": phone.strip(),
            "p_department": department.strip(),
            "p_branch": branch,
            "p_academic_year": academic_year,
            "p_semester": str(semester),
            "p_section": section,
            "p_curriculum_version": curriculum_version,
            "p_selected_minor_stream": selected_minor_stream,
        }).execute()
        rdata = getattr(rpc_res, "data", None)
        if isinstance(rdata, list) and rdata:
            rdata = rdata[0]
        if isinstance(rdata, dict) and rdata.get("student_id"):
            student_id = str(rdata["student_id"])
            class_id = str(rdata["academic_class_id"]) if rdata.get("academic_class_id") else None
            synced_count = int(rdata.get("synced_subjects_count") or 0)
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Unable to save student profile to Supabase database: {str(exc)}"
        if not is_rpc_missing_error(exc):
            return False, None, f"Failed to persist student profile in Supabase database: {str(exc)}"

    if not student_id:
        if not access_token:
            return False, None, (
                "Your authentication account was created, but database registration RPC is not installed and email verification "
                "requires completing migration 006/007 in Supabase SQL Editor."
            )
        try:
            gen_stu_id = str(uuid.uuid4())
            class_id = _resolve_supabase_class_id(client, academic_year, branch, str(semester))
            if not class_id:
                return False, None, f"Official academic class ({academic_year} {branch} Sem {semester}) was not found in Supabase."
            ins = client.table("students").insert({
                "id": gen_stu_id,
                "auth_user_id": auth_uid,
                "full_name": full_name.strip(),
                "roll_number": roll_clean,
                "email": email_clean,
                "phone": phone.strip(),
                "department": department.strip(),
                "branch": branch,
                "academic_year": academic_year,
                "semester": str(semester),
                "section": section,
                "overall_pct": 0.0,
                "curriculum_version": curriculum_version,
                "selected_minor_stream": selected_minor_stream,
            }).execute()
            ins_data = getattr(ins, "data", None) or []
            student_id = str(ins_data[0]["id"]) if ins_data and ins_data[0].get("id") else gen_stu_id

            try:
                client.table("user_roles").upsert({
                    "auth_user_id": auth_uid,
                    "role": "student",
                }).execute()
            except Exception as role_exc:
                # Ignore only if user_roles is strictly Admin-managed by RLS while `students` links role
                if is_connection_error(role_exc):
                    return False, None, f"Database connection failed while assigning student role: {str(role_exc)}"

            client.table("student_enrollments").insert({
                "id": str(uuid.uuid4()),
                "student_id": student_id,
                "academic_class_id": class_id,
                "section": section,
            }).execute()

            try:
                sync_r = client.rpc("sync_student_curriculum_subjects", {"p_student_id": student_id}).execute()
                if isinstance(getattr(sync_r, "data", None), int):
                    synced_count = int(sync_r.data)
            except Exception as sync_exc:
                if not is_rpc_missing_error(sync_exc) and is_connection_error(sync_exc):
                    return False, None, f"Connection lost while syncing curriculum subjects: {str(sync_exc)}"
        except Exception as exc:
            if is_connection_error(exc):
                return False, None, f"Database connection failed while saving profile: {str(exc)}"
            return False, None, f"Failed to persist student profile in Supabase database: {str(exc)}"

    return True, {
        "id": student_id,
        "auth_user_id": auth_uid,
        "name": full_name.strip(),
        "full_name": full_name.strip(),
        "email": email_clean,
        "phone": phone.strip(),
        "role": "student",
        "department": branch,
        "branch": branch,
        "academic_year": academic_year,
        "academic_class_id": class_id,
        "semester": str(semester),
        "section": section,
        "roll_no": roll_clean,
        "roll_number": roll_clean,
        "curriculum_version": curriculum_version,
        "selected_minor_stream": selected_minor_stream,
        "synced_subjects_count": synced_count,
        "face_enrolled": False,
        "supa_access_token": access_token,
        "supa_refresh_token": refresh_token,
        "email_confirmation_pending": access_token is None,
    }, (
        "Student registration saved permanently! Please verify your email if prompted, then sign in."
        if access_token is None
        else "Student registration completed! Curriculum subjects assigned automatically. Please enroll your face to continue."
    )


def register_faculty_supabase(
    *,
    full_name: str,
    email: str,
    employee_id: str,
    phone: str,
    department: str,
    password: str,
    assignments: List[Dict[str, Any]],
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Permanently registers a faculty account (forced PENDING) + teaching assignments
    (forced PENDING, NULL section allowed) in Supabase Auth + Supabase PostgreSQL.
    """
    client = create_supabase_client()
    if client is None:
        return False, None, "Supabase client could not be initialized. Check SUPABASE_URL and SUPABASE_KEY."

    email_clean = email.strip().lower()
    emp_clean = employee_id.strip().upper()

    dup_err = check_remote_faculty_uniqueness(client, email_clean, emp_clean)
    if dup_err:
        return False, None, dup_err

    try:
        auth_res = client.auth.sign_up({
            "email": email_clean,
            "password": password,
            "options": {
                "data": {
                    "full_name": full_name.strip(),
                    "employee_id": emp_clean,
                    "role": "faculty",
                    "department": department.strip(),
                }
            },
        })
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Database/Auth connection failed during faculty registration: {str(exc)}"
        if is_duplicate_auth_error(exc):
            return False, None, "An account with this Faculty Email already exists. Please sign in instead."
        return False, None, f"Faculty authentication registration failed: {str(exc)}"

    auth_uid, _, is_dup_obf = _extract_auth_user(auth_res)
    if is_dup_obf or not auth_uid:
        return False, None, "An account with this Faculty Email already exists. Please sign in instead."

    access_token, refresh_token = _extract_session_tokens(auth_res)
    if access_token:
        attach_session_tokens(client, access_token, refresh_token)

    faculty_id: Optional[str] = None
    rpc_assignment_count: Optional[int] = None
    rpc_assigns = [
        {
            "academic_year": a["academic_year"],
            "branch": a["branch"],
            "semester": str(a["semester"]),
            "section": a.get("section"),
            "subject_id": a["subject_id"],
        }
        for a in assignments
    ]
    saved_assignments: List[Dict[str, Any]] = []

    try:
        rpc_res = client.rpc("complete_faculty_registration", {
            "p_auth_user_id": auth_uid,
            "p_full_name": full_name.strip(),
            "p_employee_id": emp_clean,
            "p_email": email_clean,
            "p_phone": phone.strip(),
            "p_department": department.strip(),
            "p_assignments": rpc_assigns,
        }).execute()
        rdata = getattr(rpc_res, "data", None)
        if isinstance(rdata, list) and rdata:
            rdata = rdata[0]
        if isinstance(rdata, dict) and rdata.get("faculty_id"):
            faculty_id = str(rdata["faculty_id"])
            try:
                rpc_assignment_count = int(rdata.get("assignments_count"))
            except (TypeError, ValueError):
                rpc_assignment_count = None
            if rdata.get("already_exists") or rpc_assignment_count != len(rpc_assigns):
                return False, None, (
                    "Supabase created or found the faculty profile but did not confirm saving every requested "
                    "subject assignment. No registration success was reported; verify the Supabase registration RPC."
                )
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Unable to save faculty profile to Supabase database: {str(exc)}"
        if not is_rpc_missing_error(exc):
            return False, None, f"Failed to persist faculty profile in Supabase database: {str(exc)}"

    if not faculty_id:
        if not access_token:
            return False, None, (
                "Your faculty login was created, but database registration RPC is not installed and email verification "
                "requires applying migration 006/007 in Supabase SQL Editor."
            )
        try:
            gen_fac_id = str(uuid.uuid4())
            ins = client.table("faculty").insert({
                "id": gen_fac_id,
                "auth_user_id": auth_uid,
                "full_name": full_name.strip(),
                "employee_id": emp_clean,
                "email": email_clean,
                "phone": phone.strip(),
                "department": department.strip(),
                "approval_status": "PENDING",
            }).execute()
            ins_data = getattr(ins, "data", None) or []
            faculty_id = str(ins_data[0]["id"]) if ins_data and ins_data[0].get("id") else gen_fac_id

            try:
                client.table("user_roles").upsert({
                    "auth_user_id": auth_uid,
                    "role": "faculty",
                }).execute()
            except Exception as role_exc:
                if is_connection_error(role_exc):
                    return False, None, f"Database connection failed while assigning faculty role: {str(role_exc)}"

            for a in assignments:
                cid = _resolve_supabase_class_id(client, a["academic_year"], a["branch"], str(a["semester"])) or a.get("academic_class_id")
                if not cid or not is_valid_uuid(cid):
                    return False, None, f"Official academic class ({a['academic_year']} {a['branch']} Sem {a['semester']}) is missing in Supabase."
                fs_id = str(uuid.uuid4())
                client.table("faculty_subjects").insert({
                    "id": fs_id,
                    "faculty_id": faculty_id,
                    "subject_id": a["subject_id"],
                    "academic_class_id": cid,
                    "section": a.get("section"),
                    "approval_status": "PENDING",
                }).execute()
                saved_assignments.append({**a, "id": fs_id, "faculty_id": faculty_id, "academic_class_id": cid, "approval_status": "PENDING"})
        except Exception as exc:
            if is_connection_error(exc):
                return False, None, f"Database connection failed while saving faculty profile: {str(exc)}"
            return False, None, f"Failed to persist faculty profile in Supabase database: {str(exc)}"

    return True, {
        "id": faculty_id,
        "auth_user_id": auth_uid,
        "name": full_name.strip(),
        "full_name": full_name.strip(),
        "employee_id": emp_clean,
        "email": email_clean,
        "phone": phone.strip(),
        "department": department.strip(),
        "role": "faculty",
        "approval_status": "PENDING",
        "assignments_count": len(assignments),
        "saved_assignments": saved_assignments,
    }, "Faculty registration submitted! Account and assignments are saved permanently as PENDING administrator approval."


def _fetch_profile_for_authenticated_user(client: Any, auth_uid: str, email_clean: str, user_meta: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Fetches an existing profile from Supabase PostgreSQL ONLY (never auto-creates one during login).
    Returns (True, user_data, "") or (False, None, clear_error_message).
    """
    # 1. Try secure RPC first (returns student / faculty / admin profile + face_enrolled + assignments)
    try:
        rpc_res = client.rpc("get_my_auth_profile", {}).execute()
        rdata = getattr(rpc_res, "data", None)
        if isinstance(rdata, list) and rdata:
            rdata = rdata[0]
        if isinstance(rdata, dict) and rdata.get("found"):
            return True, rdata, ""
        if isinstance(rdata, dict) and rdata.get("found") is False and not is_rpc_missing_error(Exception("")):
            # Also try direct queries in case profile exists by email/auth_user_id
            pass
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Database connection failed while loading profile: {str(exc)}"

    # 2. Direct table lookup (works both with mocks and when migration 006 RPC hasn't been applied)
    try:
        stu_res = client.table("students").select("*").eq("auth_user_id", auth_uid).limit(1).execute()
        stu_rows = getattr(stu_res, "data", None) or []
        if stu_rows:
            sd = dict(stu_rows[0])
            stu_id = str(sd["id"])
            class_id = None
            try:
                enr_res = client.table("student_enrollments").select("academic_class_id, section").eq("student_id", stu_id).limit(1).execute()
                enr_rows = getattr(enr_res, "data", None) or []
                if enr_rows:
                    class_id = enr_rows[0].get("academic_class_id")
            except Exception:
                pass

            face_enrolled = False
            try:
                fp_res = client.rpc("get_own_face_enrollment_status", {}).execute()
                fp_data = getattr(fp_res, "data", None)
                if isinstance(fp_data, dict):
                    face_enrolled = bool(fp_data.get("enrolled"))
            except Exception:
                pass

            return True, {
                "found": True,
                "role": "student",
                "id": stu_id,
                "auth_user_id": auth_uid,
                "name": sd.get("full_name") or sd.get("name") or "Student",
                "full_name": sd.get("full_name") or sd.get("name") or "Student",
                "email": (sd.get("email") or email_clean).lower(),
                "roll_no": sd.get("roll_number") or sd.get("roll_no") or "",
                "roll_number": sd.get("roll_number") or sd.get("roll_no") or "",
                "phone": sd.get("phone") or "",
                "department": sd.get("department") or sd.get("branch") or "CSE",
                "branch": sd.get("branch") or sd.get("department") or "CSE",
                "academic_year": sd.get("academic_year") or "3rd Year",
                "semester": str(sd.get("semester") or "5"),
                "section": sd.get("section") or "A",
                "academic_class_id": str(class_id) if class_id else None,
                "curriculum_version": sd.get("curriculum_version") or "IIITNR-BTech-v1",
                "selected_minor_stream": sd.get("selected_minor_stream"),
                "face_enrolled": face_enrolled,
            }, ""

        fac_res = client.table("faculty").select("*").eq("auth_user_id", auth_uid).limit(1).execute()
        fac_rows = getattr(fac_res, "data", None) or []
        if fac_rows:
            fd = dict(fac_rows[0])
            fac_id = str(fd["id"])
            assigns: List[Dict[str, Any]] = []
            try:
                fs_res = client.table("faculty_subjects").select("*").eq("faculty_id", fac_id).execute()
                assigns = [dict(x) for x in (getattr(fs_res, "data", None) or [])]
            except Exception:
                pass

            return True, {
                "found": True,
                "role": "faculty",
                "id": fac_id,
                "auth_user_id": auth_uid,
                "name": fd.get("full_name") or "Faculty",
                "full_name": fd.get("full_name") or "Faculty",
                "email": (fd.get("email") or email_clean).lower(),
                "employee_id": fd.get("employee_id") or "",
                "phone": fd.get("phone") or "",
                "department": fd.get("department") or "CSE",
                "approval_status": fd.get("approval_status") or "PENDING",
                "assignments": assigns,
            }, ""

        role_res = client.table("user_roles").select("role").eq("auth_user_id", auth_uid).limit(1).execute()
        role_rows = getattr(role_res, "data", None) or []
        if role_rows and role_rows[0].get("role") == "admin":
            return True, {
                "found": True,
                "role": "admin",
                "id": auth_uid,
                "auth_user_id": auth_uid,
                "name": user_meta.get("full_name") or "University Administrator",
                "email": email_clean,
                "department": "Administration",
            }, ""

    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Database connection failed while fetching user profile: {str(exc)}"
        return False, None, f"Could not load user profile from Supabase: {str(exc)}"

    return False, None, (
        "Authentication succeeded, but no Student, Faculty, or Admin profile was found for this account. "
        "Please register your academic profile or contact the Administrator."
    )


def authenticate_with_supabase(email: str, password: str) -> Tuple[bool, Optional[Dict[str, Any]], str, str]:
    """
    Authenticates via Supabase Auth `sign_in_with_password` (NEVER creates accounts)
    and loads the persisted profile from Supabase PostgreSQL.

    Returns `(ok, user_data, message, failure_kind)` where `failure_kind` is one of:
      - "" (success)
      - "INVALID_CREDENTIALS"
      - "EMAIL_NOT_CONFIRMED"
      - "MISSING_PROFILE"
      - "CONNECTION_ERROR"
      - "AUTH_ERROR"
    """
    client = create_supabase_client()
    if client is None:
        return False, None, "Supabase client is not configured.", "CONNECTION_ERROR"

    email_clean = email.strip().lower()
    try:
        auth_res = client.auth.sign_in_with_password({
            "email": email_clean,
            "password": password,
        })
    except Exception as exc:
        if is_connection_error(exc):
            return False, None, f"Unable to connect to authentication server: {str(exc)}", "CONNECTION_ERROR"
        if is_email_not_confirmed_error(exc):
            return False, None, "Your email is not verified yet. Please open the confirmation link sent to your inbox, then sign in.", "EMAIL_NOT_CONFIRMED"
        if is_invalid_credentials_error(exc):
            return False, None, "Invalid email or password. Please verify your credentials.", "INVALID_CREDENTIALS"
        return False, None, f"Authentication error: {str(exc)}", "AUTH_ERROR"

    auth_uid, user_meta, _ = _extract_auth_user(auth_res)
    if not auth_uid:
        return False, None, "Invalid email or password. Please verify your credentials.", "INVALID_CREDENTIALS"

    access_token, refresh_token = _extract_session_tokens(auth_res)
    attach_session_tokens(client, access_token, refresh_token)

    ok_prof, profile, prof_msg = _fetch_profile_for_authenticated_user(client, auth_uid, email_clean, user_meta)
    if not ok_prof or not profile:
        kind = "CONNECTION_ERROR" if "connection failed" in prof_msg.lower() else "MISSING_PROFILE"
        return False, None, prof_msg, kind

    profile["supa_access_token"] = access_token
    profile["supa_refresh_token"] = refresh_token
    return True, profile, f"Welcome back, {profile['name']}!", ""


def sync_face_profile_supabase(
    session_state: Any,
    encrypted_blob: str,
    model_version: str,
    sample_count: int,
    consent_granted: bool = False,
    is_default_db: bool = True,
) -> Tuple[Optional[bool], str]:
    """
    Saves/updates encrypted face template in Supabase via `upsert_own_face_profile` RPC
    only when explicit biometric consent is granted and a valid authenticated session exists.
    Returns `(True, "OK")` on confirmed sync, `(False, error)` on failure, or `(None, reason)` if Supabase is inactive.
    """
    if consent_granted is not True:
        return False, "Explicit biometric consent is required before saving facial templates."
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None, "Supabase disabled."

    client = restore_supabase_session(session_state, is_default_db=is_default_db)
    if client is None or not (session_state and session_state.get("supa_access_token")):
        return False, "No active authenticated Supabase session. Please sign in again before saving face biometrics."

    last_err = ""
    for attempt in range(2):
        try:
            res = client.rpc("upsert_own_face_profile", {
                "p_face_embedding": encrypted_blob,
                "p_model_version": model_version,
                "p_sample_count": int(sample_count),
                "p_consent_granted": True,
            }).execute()
            if getattr(res, "data", None) is False:
                return False, "Supabase RPC declined biometric enrollment update."
            return True, "Face template synced to Supabase."
        except Exception as exc:
            last_err = str(exc)
            if attempt == 0 and is_connection_error(exc):
                continue
            return False, f"Supabase face sync error: {last_err}"
    return False, f"Supabase face sync error: {last_err}"


def get_face_status_supabase(session_state: Any, is_default_db: bool = True) -> Optional[Dict[str, Any]]:
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None
    client = restore_supabase_session(session_state, is_default_db=is_default_db)
    if client is None or not (session_state and session_state.get("supa_access_token")):
        return None
    try:
        res = client.rpc("get_own_face_enrollment_status", {}).execute()
        data = getattr(res, "data", None)
        if isinstance(data, dict) and "enrolled" in data:
            return data
    except Exception:
        pass
    return None


def delete_face_profile_supabase(
    session_state: Any,
    is_default_db: bool = True,
) -> Tuple[Optional[bool], str]:
    """
    Confirms biometric template deletion in Supabase via `delete_own_face_profile` RPC.
    Returns `(True, msg)` only when deletion is confirmed (or row already absent/deleted),
    `(False, error)` on failure/unverified deletion, or `(None, reason)` if Supabase is inactive.
    """
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None, "Supabase disabled."

    client = restore_supabase_session(session_state, is_default_db=is_default_db)
    if client is None or not (session_state and session_state.get("supa_access_token")):
        return False, "No active authenticated Supabase session. Please sign in to confirm remote deletion."

    last_err = ""
    for attempt in range(2):
        try:
            res = client.rpc("delete_own_face_profile", {}).execute()
            if getattr(res, "data", None) is True:
                return True, "Confirmed remote biometric deletion in Supabase."
            # If RPC returned False (no row updated), verify whether any active template still exists
            status_res = get_face_status_supabase(session_state, is_default_db=is_default_db)
            if isinstance(status_res, dict) and not status_res.get("enrolled"):
                return True, "No active biometric template exists in Supabase."
            return False, "Remote biometric template still appears active in Supabase."
        except Exception as exc:
            last_err = str(exc)
            if attempt == 0 and is_connection_error(exc):
                continue
            return False, f"Supabase biometric deletion failed: {last_err}"
    return False, f"Supabase biometric deletion failed: {last_err}"


def get_own_encrypted_face_embedding_supabase(session_state: Any, is_default_db: bool = True) -> Optional[str]:
    """Server-side only: retrieves encrypted face payload for the currently authenticated student."""
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None
    client = restore_supabase_session(session_state, is_default_db=is_default_db)
    if client is None or not (session_state and session_state.get("supa_access_token")):
        return None
    try:
        res = client.rpc("get_own_encrypted_face_embedding", {}).execute()
        data = getattr(res, "data", None)
        if isinstance(data, dict) and data.get("found") and data.get("face_embedding"):
            return str(data["face_embedding"])
    except Exception:
        pass
    return None



def sync_admin_faculty_status_supabase(
    session_state: Any,
    faculty_id: str,
    new_status: str,
    is_default_db: bool = True,
) -> Optional[bool]:
    """Updates faculty approval using an authenticated Supabase Admin session.

    Supabase is authoritative when enabled: a local/demo session without a user
    JWT must never issue an anonymous write, and the update is successful only
    when PostgREST returns the requested row and status.
    """
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None

    client = (
        restore_supabase_session(session_state, is_default_db=is_default_db)
        if session_state
        else create_supabase_client()
    )

    if client is None:
        return False

    access_token = session_state.get("supa_access_token") if session_state else None
    if not access_token:
        demo_key = session_state.get("demo_admin_key") if session_state else None
        if not demo_key or session_state.get("role") != "admin":
            raise RuntimeError(
                "No authenticated Supabase Admin session or configured demo Admin capability is available."
            )
        try:
            response = client.rpc("demo_admin_set_faculty_status", {
                "p_demo_key": demo_key,
                "p_faculty_id": faculty_id,
                "p_status": new_status.upper(),
            }).execute()
            data = getattr(response, "data", None)
            if isinstance(data, list) and data:
                data = data[0]
            if not isinstance(data, dict) or str(data.get("id")) != str(faculty_id) or str(data.get("approval_status", "")).upper() != new_status.upper():
                raise RuntimeError("Demo Admin RPC returned no confirmed faculty status row.")
            return True
        except Exception as exc:
            raise RuntimeError(f"Supabase demo Admin faculty update failed: {exc}") from exc

    try:
        # Fail with a useful distinction between a missing admin role and an
        # RLS/update failure. The database policy remains the write authority.
        admin_res = client.rpc("is_admin", {}).execute()
        if getattr(admin_res, "data", None) is not True:
            raise RuntimeError(
                "The signed-in Supabase user is not recognized as an Admin. Verify that their auth.users UUID has role='admin' in public.user_roles."
            )

        response = (
            client.table("faculty")
            .update({"approval_status": new_status})
            .eq("id", faculty_id)
            .select("id, approval_status")
            .execute()
        )

        updated_rows = getattr(response, "data", None) or []
        confirmed = any(
            str(row.get("id")) == str(faculty_id)
            and str(row.get("approval_status", "")).upper() == new_status.upper()
            for row in updated_rows
        )
        if not confirmed:
            raise RuntimeError(
                "Supabase returned no confirmed faculty row. Check the faculty UUID and the Admin UPDATE/SELECT RLS policies."
            )
        return True

    except Exception as exc:
        # Preserve the PostgREST/RLS error for the Admin UI; do not claim
        # success or silently fall back to the SQLite cache.
        raise RuntimeError(f"Supabase faculty approval update failed: {exc}") from exc



def sync_admin_assignment_status_supabase(
    session_state: Any,
    assignment_id: str,
    new_status: str,
    is_default_db: bool = True,
) -> Optional[bool]:
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None
    client = restore_supabase_session(session_state, is_default_db=is_default_db) if session_state else create_supabase_client()
    if client is None:
        raise RuntimeError("Supabase client could not be initialized.")
    status_up = str(new_status or "").strip().upper()
    if status_up not in ("APPROVED", "REJECTED", "PENDING"):
        raise RuntimeError("Invalid assignment approval status.")

    access_token = session_state.get("supa_access_token") if session_state else None
    if not access_token:
        demo_key = session_state.get("demo_admin_key") if session_state else None
        if not demo_key or session_state.get("role") != "admin":
            raise RuntimeError("No authenticated Supabase Admin session or configured demo Admin capability is available.")
        try:
            response = client.rpc("demo_admin_set_assignment_status", {
                "p_demo_key": demo_key,
                "p_assignment_id": assignment_id,
                "p_status": status_up,
            }).execute()
            data = getattr(response, "data", None)
            if isinstance(data, list) and data:
                data = data[0]
            if not isinstance(data, dict) or str(data.get("id")) != str(assignment_id) or str(data.get("approval_status", "")).upper() != status_up:
                raise RuntimeError("Demo Admin RPC returned no confirmed assignment status row.")
            return True
        except Exception as exc:
            raise RuntimeError(f"Supabase demo Admin assignment update failed: {exc}") from exc

    try:
        admin_res = client.rpc("is_admin", {}).execute()
        if getattr(admin_res, "data", None) is not True:
            raise RuntimeError("The signed-in Supabase user is not recognized as an Admin.")
        response = (
            client.table("faculty_subjects")
            .update({"approval_status": status_up})
            .eq("id", assignment_id)
            .select("id, approval_status")
            .execute()
        )
        rows = getattr(response, "data", None) or []
        if not any(
            str(row.get("id")) == str(assignment_id)
            and str(row.get("approval_status", "")).upper() == status_up
            for row in rows
        ):
            raise RuntimeError("Supabase returned no confirmed assignment row. Check the assignment UUID and Admin RLS policies.")
        return True
    except Exception as exc:
        raise RuntimeError(f"Supabase assignment approval update failed: {exc}") from exc


def fetch_all_faculty_directory_supabase(
    session_state: Any,
    is_default_db: bool = True,
) -> Optional[List[Dict[str, Any]]]:
    """Fetches faculty & assignment rows from Supabase for Admin synchronization after restarts."""
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None
    client = restore_supabase_session(session_state, is_default_db=is_default_db) if session_state else create_supabase_client()
    if client is None:
        return None
    try:
        if not (session_state and session_state.get("supa_access_token")):
            demo_key = session_state.get("demo_admin_key") if session_state else None
            if not demo_key or session_state.get("role") != "admin":
                raise RuntimeError("Sign in with a Supabase Admin account or configured demo Admin key to load the faculty directory.")
            response = client.rpc("demo_admin_faculty_directory", {"p_demo_key": demo_key}).execute()
            data = getattr(response, "data", None)
            if not isinstance(data, list):
                raise RuntimeError("Supabase demo Admin directory RPC returned an invalid response.")
            return [dict(row) for row in data if isinstance(row, dict)]
        admin_res = client.rpc("is_admin", {}).execute()
        if getattr(admin_res, "data", None) is not True:
            raise RuntimeError("The signed-in Supabase user is not recognized as an Admin.")
        f_res = client.table("faculty").select("*").execute()
        facs = [dict(r) for r in (getattr(f_res, "data", None) or [])]
        if not facs:
            return []
        fs_res = client.table("faculty_subjects").select("*").execute()
        all_fs = [dict(r) for r in (getattr(fs_res, "data", None) or [])]
        sub_res = client.table("subjects").select("*").execute()
        subject_map = {
            str(row.get("id")): row
            for row in (getattr(sub_res, "data", None) or [])
        }
        ac_map: Dict[str, Dict[str, Any]] = {}
        try:
            ac_res = client.table("academic_classes").select("id, academic_year, branch, semester").execute()
            for r in (getattr(ac_res, "data", None) or []):
                ac_map[str(r["id"])] = r
        except Exception:
            pass
        by_fac: Dict[str, List[Dict[str, Any]]] = {}
        for item in all_fs:
            fid = str(item.get("faculty_id") or "")
            cid = str(item.get("academic_class_id") or "")
            sub = subject_map.get(str(item.get("subject_id") or ""), {})
            item.setdefault("subject_code", sub.get("subject_code") or sub.get("code"))
            item.setdefault("subject_name", sub.get("subject_name") or sub.get("name") or "Unknown subject")
            item.setdefault("subject_type", sub.get("subject_type") or "Theory")
            item.setdefault("location", sub.get("location") or sub.get("room"))
            item.setdefault("is_active", sub.get("is_active", True))
            if cid in ac_map:
                item.setdefault("academic_year", ac_map[cid].get("academic_year"))
                item.setdefault("branch", ac_map[cid].get("branch"))
                item.setdefault("semester", ac_map[cid].get("semester"))
            by_fac.setdefault(fid, []).append(item)
        for f in facs:
            f["assignments"] = by_fac.get(str(f["id"]), [])
        return facs
    except Exception as exc:
        raise RuntimeError(f"Could not load faculty directory from Supabase: {exc}") from exc


def get_authenticated_faculty_profile_supabase(
    session_state: Any,
    faculty_id: str,
    is_default_db: bool = True,
) -> Optional[Dict[str, Any]]:
    """Fetches the current faculty profile through the caller-bound Auth JWT."""
    if not is_supabase_enabled(is_default_db=is_default_db):
        return None
    if not session_state or not session_state.get("supa_access_token"):
        raise RuntimeError("No authenticated Supabase session is available. Please sign in again.")
    client = restore_supabase_session(session_state, is_default_db=is_default_db)
    if client is None:
        raise RuntimeError("Could not restore the authenticated Supabase session. Please sign in again.")
    try:
        response = client.rpc("get_my_auth_profile", {}).execute()
        profile = getattr(response, "data", None)
        if isinstance(profile, list) and profile:
            profile = profile[0]
        if not isinstance(profile, dict) or not profile.get("found"):
            return None
        if profile.get("role") != "faculty" or str(profile.get("id")) != str(faculty_id):
            raise RuntimeError("The authenticated Supabase profile does not match this faculty session.")
        profile["found"] = True
        return profile
    except Exception as exc:
        raise RuntimeError(f"Could not refresh faculty profile from Supabase: {exc}") from exc
