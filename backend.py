"""
AttendEase - Backend Services & Data Layer
Persistent SQLite + Supabase-compatible data layer handling:
  - Student & Faculty Registration with PBKDF2-HMAC-SHA256 password hashing
  - Multi-Subject Teaching Assignments with optional NULL Section (All Sections)
  - Admin Approval System, Academic Class & Subject Catalog Management (role-guarded)
  - Encrypted Face Profile Enrollment & Deletion (Fernet encrypted 128-D embeddings)
  - Dynamic 10s QR Attendance Sessions scoped to approved assignment & eligible students
  - Server-side Academic Wi-Fi / Campus Network Verification
  - Server-side QR + Live Face Biometric Verification & Anti-Duplicate Enforcement
  - Faculty, Admin & Student Attendance Reports
"""

from datetime import datetime, timedelta, timezone
import json
import os
import random
import re
import sqlite3
import uuid
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import streamlit as st

import services.crypto_service as crypto_service
import services.curriculum_data as curriculum_data
import services.face_service as face_service
import services.network_service as network_service
import services.qr_service as qr_service
import services.supabase_auth_service as supabase_auth_service
import services.supabase_subject_catalogue as supabase_subject_catalogue

_DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), "attendance.db")
DB_PATH = _DEFAULT_DB_PATH
_DEMO_SEED_EMAILS = {
    "alex.rivera@university.edu",
    "maya.chen@university.edu",
    "devin.c@university.edu",
    "amina.z@university.edu",
    "lucas.r@university.edu",
    "m.vance@university.edu",
    "admin@university.edu",
}

ACADEMIC_YEARS = ["1st Year", "2nd Year", "3rd Year", "4th Year"]
BRANCHES = ["CSE", "ECE", "DSAI"]
SUBJECT_TYPES = ["Theory", "Lab", "Elective", "Practical", "Minor", "Open Elective", "Project", "Optional"]
SUBJECT_CATEGORIES = ["Compulsory", "Elective", "Open Elective", "Minor", "Project", "Optional"]
YEAR_TO_SEMESTERS = {
    "1st Year": ["1", "2"],
    "2nd Year": ["3", "4"],
    "3rd Year": ["5", "6"],
    "4th Year": ["7", "8"],
}
SEMESTER_TO_YEAR = {
    "1": "1st Year",
    "2": "1st Year",
    "3": "2nd Year",
    "4": "2nd Year",
    "5": "3rd Year",
    "6": "3rd Year",
    "7": "4th Year",
    "8": "4th Year",
}

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def normalize_branch(branch: Optional[str]) -> str:
    b = (branch or "").strip()
    upper = b.upper()
    if upper in ("CSE", "ECE", "DSAI"):
        return upper
    low = b.lower()
    if "computer" in low or "cs" == low or "it" in low:
        return "CSE"
    if "data" in low or "ai" in low or "ml" in low:
        return "DSAI"
    if "electron" in low or "ece" in low or "electrical" in low:
        return "ECE"
    return upper or "CSE"


def normalize_section(section: Optional[str]) -> Optional[str]:
    """
    Normalizes section input. Returns None (SQL NULL) when left blank or set to All Sections,
    meaning the assignment applies to ALL sections of the selected academic class.
    """
    if section is None:
        return None
    s = str(section).strip()
    if not s or s.lower() in ("optional (all sections)", "all sections", "all", "none", "null", ""):
        return None
    # Allow "Section A" -> "A" or custom section names
    if s.lower().startswith("section "):
        s = s[8:].strip()
    return s.upper() if s else None


def format_section_label(section: Optional[str]) -> str:
    return f"Section {section}" if section else "All Sections"


def get_db_connection() -> sqlite3.Connection:
    """Returns a SQLite connection with foreign keys enabled and dict-like rows."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column(cur: sqlite3.Cursor, table: str, col_name: str, col_def: str):
    cur.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cur.fetchall()}
    if col_name not in existing:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def init_database():
    """Creates/migrates schema tables, indexes, constraints, and seeds initial academic & demo data."""
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        name TEXT,
        email TEXT UNIQUE,
        password_hash TEXT,
        role TEXT,
        department TEXT,
        roll_no TEXT,
        created_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS faculty (
        id TEXT PRIMARY KEY,
        auth_user_id TEXT UNIQUE,
        full_name TEXT NOT NULL,
        employee_id TEXT UNIQUE NOT NULL,
        email TEXT UNIQUE NOT NULL,
        phone TEXT,
        department TEXT NOT NULL,
        approval_status TEXT NOT NULL DEFAULT 'PENDING',
        created_at TEXT NOT NULL
    )
    """)
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_faculty_email_unique ON faculty(lower(email))")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_faculty_emp_unique ON faculty(lower(employee_id))")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS academic_classes (
        id TEXT PRIMARY KEY,
        academic_year TEXT NOT NULL,
        branch TEXT NOT NULL,
        semester TEXT NOT NULL,
        section TEXT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(academic_year, branch, semester)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS configured_sections (
        section_name TEXT PRIMARY KEY,
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS schema_migrations (
        name TEXT PRIMARY KEY,
        applied_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS branches (
        id TEXT PRIMARY KEY,
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS curriculum_versions (
        id TEXT PRIMARY KEY,
        version_code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        effective_from TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS minor_streams (
        id TEXT PRIMARY KEY,
        stream_name TEXT UNIQUE NOT NULL,
        description TEXT,
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS subjects (
        id TEXT PRIMARY KEY,
        code TEXT,
        name TEXT,
        faculty_id TEXT,
        faculty_name TEXT,
        department TEXT,
        room TEXT,
        total_held INTEGER DEFAULT 20
    )
    """)
    _ensure_column(cur, "subjects", "subject_code", "TEXT")
    _ensure_column(cur, "subjects", "subject_name", "TEXT")
    _ensure_column(cur, "subjects", "academic_class_id", "TEXT")
    _ensure_column(cur, "subjects", "branch", "TEXT")
    _ensure_column(cur, "subjects", "academic_year", "TEXT")
    _ensure_column(cur, "subjects", "semester", "TEXT")
    _ensure_column(cur, "subjects", "subject_type", "TEXT DEFAULT 'Theory'")
    _ensure_column(cur, "subjects", "location", "TEXT")
    _ensure_column(cur, "subjects", "is_active", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(cur, "subjects", "created_at", "TEXT")
    _ensure_column(cur, "subjects", "credits", "REAL")
    _ensure_column(cur, "subjects", "subject_category", "TEXT NOT NULL DEFAULT 'Compulsory'")
    _ensure_column(cur, "subjects", "is_compulsory", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(cur, "subjects", "minor_stream", "TEXT")
    _ensure_column(cur, "subjects", "curriculum_version", "TEXT NOT NULL DEFAULT 'IIITNR-BTech-v1'")
    _ensure_column(cur, "subjects", "needs_admin_verification", "INTEGER NOT NULL DEFAULT 0")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS student_subjects (
        id TEXT PRIMARY KEY,
        student_id TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        academic_class_id TEXT NOT NULL,
        approval_status TEXT NOT NULL DEFAULT 'APPROVED',
        created_at TEXT NOT NULL,
        UNIQUE(student_id, subject_id, academic_class_id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS subject_requests (
        id TEXT PRIMARY KEY,
        student_id TEXT NOT NULL,
        suggested_subject_name TEXT NOT NULL,
        suggested_subject_code TEXT,
        branch TEXT NOT NULL,
        academic_year TEXT NOT NULL,
        semester TEXT NOT NULL,
        section TEXT NULL,
        subject_type TEXT NOT NULL DEFAULT 'Theory',
        additional_information TEXT,
        status TEXT NOT NULL DEFAULT 'PENDING',
        approved_subject_id TEXT NULL,
        rejection_reason TEXT NULL,
        reviewed_by TEXT NULL,
        reviewed_at TEXT NULL,
        created_at TEXT NOT NULL
    )
    """)
    cur.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS uq_subject_requests_pending
    ON subject_requests(student_id, lower(suggested_subject_name), branch, academic_year, semester)
    WHERE status = 'PENDING'
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS faculty_subjects (
        id TEXT PRIMARY KEY,
        faculty_id TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        academic_class_id TEXT NOT NULL,
        section TEXT NULL,
        approval_status TEXT NOT NULL DEFAULT 'PENDING',
        created_at TEXT NOT NULL
    )
    """)
    cur.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS uq_faculty_subject_assignment
    ON faculty_subjects(faculty_id, subject_id, academic_class_id, COALESCE(section, '__ALL__'))
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS students (
        id TEXT PRIMARY KEY,
        name TEXT,
        roll_no TEXT,
        email TEXT,
        overall_pct INTEGER DEFAULT 100,
        photo_path TEXT
    )
    """)
    _ensure_column(cur, "students", "auth_user_id", "TEXT")
    _ensure_column(cur, "students", "full_name", "TEXT")
    _ensure_column(cur, "students", "roll_number", "TEXT")
    _ensure_column(cur, "students", "phone", "TEXT")
    _ensure_column(cur, "students", "department", "TEXT")
    _ensure_column(cur, "students", "branch", "TEXT")
    _ensure_column(cur, "students", "academic_year", "TEXT")
    _ensure_column(cur, "students", "semester", "TEXT")
    _ensure_column(cur, "students", "section", "TEXT DEFAULT 'A'")
    _ensure_column(cur, "students", "created_at", "TEXT")
    _ensure_column(cur, "students", "curriculum_version", "TEXT DEFAULT 'IIITNR-BTech-v1'")
    _ensure_column(cur, "students", "selected_minor_stream", "TEXT")

    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_students_roll_unique ON students(lower(roll_number)) WHERE roll_number IS NOT NULL AND roll_number != ''")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_students_email_unique ON students(lower(email)) WHERE email IS NOT NULL AND email != ''")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS student_enrollments (
        id TEXT PRIMARY KEY,
        student_id TEXT NOT NULL,
        academic_class_id TEXT NOT NULL,
        section TEXT NOT NULL DEFAULT 'A',
        created_at TEXT NOT NULL,
        UNIQUE(student_id, academic_class_id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS face_profiles (
        id TEXT PRIMARY KEY,
        student_id TEXT UNIQUE NOT NULL,
        face_embedding TEXT NOT NULL,
        model_version TEXT NOT NULL,
        sample_count INTEGER DEFAULT 3,
        enrolled_at TEXT NOT NULL,
        consent_status TEXT NOT NULL,
        consent_timestamp TEXT NOT NULL,
        deletion_requested_at TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY,
        subject_id TEXT,
        subject_name TEXT,
        faculty_id TEXT,
        faculty_name TEXT,
        topic TEXT,
        passcode TEXT,
        status TEXT,
        allowed_methods TEXT,
        duration_minutes INTEGER,
        classroom_lat REAL,
        classroom_lon REAL,
        geofence_radius INTEGER,
        created_at TEXT,
        ended_at TEXT
    )
    """)
    _ensure_column(cur, "sessions", "class_section", "TEXT DEFAULT 'All Sections'")
    _ensure_column(cur, "sessions", "session_token_hash", "TEXT")
    _ensure_column(cur, "sessions", "expiry_time", "TEXT")
    _ensure_column(cur, "sessions", "qr_interval_seconds", "INTEGER DEFAULT 10")
    _ensure_column(cur, "sessions", "academic_class_id", "TEXT")
    _ensure_column(cur, "sessions", "section", "TEXT NULL")
    _ensure_column(cur, "sessions", "faculty_subject_id", "TEXT")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance_sessions (
        id TEXT PRIMARY KEY,
        faculty_id TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        subject_name TEXT NOT NULL,
        faculty_name TEXT,
        class_section TEXT NOT NULL DEFAULT 'All Sections',
        topic TEXT,
        session_token_hash TEXT NOT NULL,
        qr_interval_seconds INTEGER NOT NULL DEFAULT 10,
        start_time TEXT NOT NULL,
        expiry_time TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active'
    )
    """)
    _ensure_column(cur, "attendance_sessions", "academic_class_id", "TEXT")
    _ensure_column(cur, "attendance_sessions", "section", "TEXT NULL")
    _ensure_column(cur, "attendance_sessions", "faculty_subject_id", "TEXT")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance (
        id TEXT PRIMARY KEY,
        student_id TEXT,
        student_name TEXT,
        session_id TEXT,
        subject_id TEXT,
        subject_name TEXT,
        status TEXT,
        verification_method TEXT,
        marked_at TEXT,
        capture_photo_path TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance_records (
        id TEXT PRIMARY KEY,
        student_id TEXT NOT NULL,
        student_name TEXT,
        session_id TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        subject_name TEXT,
        faculty_id TEXT NOT NULL,
        attendance_status TEXT NOT NULL,
        verification_status TEXT NOT NULL,
        verification_method TEXT,
        confidence_score REAL,
        liveness_score REAL,
        network_ip TEXT,
        timestamp TEXT NOT NULL,
        UNIQUE(student_id, session_id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS qr_token_usage (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        student_id TEXT NOT NULL,
        token_hash TEXT NOT NULL,
        used_at TEXT NOT NULL,
        UNIQUE(student_id, token_hash)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS network_config (
        id INTEGER PRIMARY KEY,
        campus_name TEXT NOT NULL,
        allowed_cidrs TEXT NOT NULL,
        allowed_gateways TEXT NOT NULL,
        enforce_campus_network INTEGER NOT NULL DEFAULT 1,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS manual_verification_requests (
        id TEXT PRIMARY KEY,
        student_id TEXT NOT NULL,
        student_name TEXT NOT NULL,
        session_id TEXT NOT NULL,
        reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        resolved_by TEXT,
        resolved_at TEXT
    )
    """)
    conn.commit()

    now_iso = datetime.now(timezone.utc).isoformat()

    # Seed default campus network config
    cur.execute("SELECT COUNT(*) FROM network_config")
    if cur.fetchone()[0] == 0:
        cur.execute("""
        INSERT INTO network_config (id, campus_name, allowed_cidrs, allowed_gateways, enforce_campus_network, updated_by, updated_at)
        VALUES (1, 'University Academic Wi-Fi', ?, ?, 1, 'system', ?)
        """, (network_service.DEFAULT_ALLOWED_CIDRS, network_service.DEFAULT_ALLOWED_GATEWAYS, now_iso))

    # Seed configured sections
    for sec in ("A", "B", "C"):
        cur.execute("INSERT OR IGNORE INTO configured_sections (section_name, created_at) VALUES (?, ?)", (sec, now_iso))

    # One-time safe migration: classify pre-004 legacy/ad-hoc `subjects` rows as Legacy-Sample (non-compulsory)
    # without deleting them or their historical attendance, and without touching future Admin additions.
    cur.execute("SELECT 1 FROM schema_migrations WHERE name = '004_legacy_subject_split'")
    if not cur.fetchone():
        cur.execute("""
        UPDATE subjects
        SET curriculum_version = 'Legacy-Sample',
            subject_category = 'Optional',
            is_compulsory = 0
        WHERE id NOT LIKE 'curr_%'
        """)
        cur.execute(
            "INSERT OR IGNORE INTO schema_migrations (name, applied_at) VALUES ('004_legacy_subject_split', ?)",
            (now_iso,),
        )

    # Seed official branches, curriculum versions, and multidisciplinary minor streams
    for b in curriculum_data.OFFICIAL_BRANCHES:
        cur.execute("""
        INSERT OR IGNORE INTO branches (id, code, name, is_active, created_at)
        VALUES (?, ?, ?, 1, ?)
        """, (f"br_{b['code'].lower()}", b["code"], b["name"], now_iso))

    cur.execute("""
    INSERT OR IGNORE INTO curriculum_versions (id, version_code, name, effective_from, is_active, created_at)
    VALUES ('cv_iiitnr_v1', 'IIITNR-BTech-v1', 'IIIT Naya Raipur B.Tech Curriculum', '2024', 1, ?)
    """, (now_iso,))
    cur.execute("""
    INSERT OR IGNORE INTO curriculum_versions (id, version_code, name, effective_from, is_active, created_at)
    VALUES ('cv_legacy', 'Legacy-Sample', 'Legacy Demo & Compatibility Courses', '2023', 1, ?)
    """, (now_iso,))

    for idx_ms, (ms_name, _ms_courses) in enumerate(curriculum_data.MINOR_STREAMS.items(), start=1):
        cur.execute("""
        INSERT OR IGNORE INTO minor_streams (id, stream_name, description, is_active, created_at)
        VALUES (?, ?, ?, 1, ?)
        """, (f"ms_{idx_ms:02d}", ms_name, f"Multidisciplinary Minor in {ms_name} (5 courses across Sem 3–7)", now_iso))

    # Seed deduplicated academic classes for (1st..4th Year) x (CSE, ECE, DSAI) x valid semesters
    class_id_map = {}
    for yr, sems in YEAR_TO_SEMESTERS.items():
        for br in BRANCHES:
            for sem in sems:
                cid = f"cls_{yr[0]}y_{br.lower()}_s{sem}"
                cur.execute("""
                INSERT OR IGNORE INTO academic_classes (id, academic_year, branch, semester, section, created_at)
                VALUES (?, ?, ?, ?, NULL, ?)
                """, (cid, yr, br, sem, now_iso))
                cur.execute(
                    "SELECT id FROM academic_classes WHERE academic_year = ? AND branch = ? AND semester = ?",
                    (yr, br, sem),
                )
                class_id_map[(yr, br, sem)] = cur.fetchone()["id"]
    conn.commit()

    # Seed canonical subjects catalog across academic classes (preserving existing sub_cs301..sub_mat205)
    seed_subjects = [
        # Prompt's exact example classes & subjects + comprehensive catalog
        ("sub_os_cse_s2", "CS201", "Operating Systems", "1st Year", "CSE", "2", "Lab 1A"),
        ("sub_dsa_cse_s2", "CS202", "Data Structures & Algorithms", "1st Year", "CSE", "2", "Room 104"),
        ("sub_math_ece_s1", "MA101", "Mathematics", "1st Year", "ECE", "1", "Hall 101"),
        ("sub_be_ece_s1", "EC102", "Basic Electronics", "1st Year", "ECE", "1", "ECE Lab 1"),
        ("sub_dsai_s3", "DS301", "Data Science and AI", "2nd Year", "DSAI", "3", "AI Lab 2"),
        ("sub_prob_dsai_s3", "DS302", "Probability & Statistics", "2nd Year", "DSAI", "3", "Room 204"),
        # Remaining 1st..4th year coverage
        ("sub_c_cse_s1", "CS101", "Programming Fundamentals", "1st Year", "CSE", "1", "Lab 1A"),
        ("sub_math_cse_s1", "MA101C", "Engineering Mathematics I", "1st Year", "CSE", "1", "Hall 102"),
        ("sub_py_dsai_s1", "DS101", "Python for Data Science", "1st Year", "DSAI", "1", "AI Lab 1"),
        ("sub_calc_dsai_s2", "DS102", "Linear Algebra & Calculus", "1st Year", "DSAI", "2", "Room 106"),
        ("sub_sig_ece_s2", "EC201", "Signals & Systems", "1st Year", "ECE", "2", "ECE Lab 2"),
        ("sub_dbms_cse_s3", "CS302", "Database Management Systems", "2nd Year", "CSE", "3", "Lab 2B"),
        ("sub_mat205", "MAT205", "Discrete Mathematics & Graph Theory", "2nd Year", "CSE", "4", "Room 303"),
        ("sub_cn_cse_s4", "CS401", "Computer Networks", "2nd Year", "CSE", "4", "Lab 3A"),
        ("sub_ml_dsai_s4", "DS401", "Machine Learning Foundations", "2nd Year", "DSAI", "4", "AI Lab 2"),
        ("sub_dsp_ece_s3", "EC301", "Digital Signal Processing", "2nd Year", "ECE", "3", "ECE Lab 3"),
        ("sub_vlsi_ece_s4", "EC401", "VLSI Design", "2nd Year", "ECE", "4", "ECE Lab 4"),
        # 3rd Year CSE Sem 5 (keeps existing demo courses aligned!)
        ("sub_cs301", "CS301", "Artificial Intelligence & Computer Vision", "3rd Year", "CSE", "5", "Lab 4B"),
        ("sub_cs304", "CS304", "Cloud Infrastructure & Distributed Systems", "3rd Year", "CSE", "5", "Hall 201"),
        ("sub_cs308", "CS308", "Deep Learning & Neural Networks", "3rd Year", "CSE", "6", "Seminar Hall A"),
        ("sub_nlp_dsai_s5", "DS501", "Natural Language Processing", "3rd Year", "DSAI", "5", "AI Lab 3"),
        ("sub_cv_dsai_s6", "DS601", "Computer Vision Systems", "3rd Year", "DSAI", "6", "AI Lab 3"),
        ("sub_emb_ece_s5", "EC501", "Embedded Systems & IoT", "3rd Year", "ECE", "5", "ECE Lab 5"),
        ("sub_rf_ece_s6", "EC601", "Wireless Communication", "3rd Year", "ECE", "6", "Room 402"),
        ("sub_sec_cse_s7", "CS701", "Cybersecurity & Cryptography", "4th Year", "CSE", "7", "Lab 5A"),
        ("sub_cap_cse_s8", "CS801", "Distributed Systems Capstone", "4th Year", "CSE", "8", "Seminar Hall B"),
        ("sub_gen_dsai_s7", "DS701", "Generative AI & LLMs", "4th Year", "DSAI", "7", "AI Lab 4"),
        ("sub_rl_dsai_s8", "DS801", "Reinforcement Learning", "4th Year", "DSAI", "8", "AI Lab 4"),
        ("sub_sat_ece_s7", "EC701", "Satellite & Optical Networks", "4th Year", "ECE", "7", "Room 501"),
        ("sub_rob_ece_s8", "EC801", "Robotics & Control Engineering", "4th Year", "ECE", "8", "ECE Lab 6"),
    ]
    for sid, scode, sname, yr, br, sem, room in seed_subjects:
        cid = class_id_map[(yr, br, sem)]
        stype = "Lab" if "lab" in room.lower() else "Theory"
        cur.execute("SELECT id FROM subjects WHERE id = ?", (sid,))
        if cur.fetchone():
            cur.execute("""
            UPDATE subjects
            SET subject_code = COALESCE(subject_code, code, ?),
                subject_name = COALESCE(subject_name, name, ?),
                code = COALESCE(code, ?),
                name = COALESCE(name, ?),
                academic_class_id = COALESCE(academic_class_id, ?),
                branch = COALESCE(branch, ?),
                academic_year = COALESCE(academic_year, ?),
                semester = COALESCE(semester, ?),
                subject_type = COALESCE(subject_type, ?),
                location = COALESCE(location, room, ?),
                room = COALESCE(room, ?),
                department = COALESCE(department, ?),
                is_active = COALESCE(is_active, 1),
                subject_category = 'Optional',
                is_compulsory = 0,
                curriculum_version = 'Legacy-Sample',
                created_at = COALESCE(created_at, ?)
            WHERE id = ?
            """, (scode, sname, scode, sname, cid, br, yr, sem, stype, room, room, br, now_iso, sid))
        else:
            cur.execute("""
            INSERT INTO subjects (
                id, code, name, faculty_id, faculty_name, department, room, total_held,
                subject_code, subject_name, academic_class_id, branch, academic_year, semester,
                subject_type, location, is_active, subject_category, is_compulsory,
                curriculum_version, needs_admin_verification, created_at
            ) VALUES (?, ?, ?, 'fac_01', 'Dr. Marcus Vance', ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'Optional', 0, 'Legacy-Sample', 0, ?)
            """, (sid, scode, sname, br, room, scode, sname, cid, br, yr, sem, stype, room, now_iso))

    # Seed Official IIIT Naya Raipur B.Tech Curriculum + 6 Multidisciplinary Minor Streams
    cur.execute("""
    SELECT id, lower(COALESCE(subject_name, name, '')) as lname,
           COALESCE(academic_class_id, '') as cid,
           COALESCE(minor_stream, '') as ms,
           COALESCE(curriculum_version, '') as cv
    FROM subjects
    WHERE COALESCE(curriculum_version, '') = 'IIITNR-BTech-v1'
    """)
    existing_curr_keys = {(r["lname"], r["cid"], r["ms"], r["cv"]): r["id"] for r in cur.fetchall()}

    for entry in curriculum_data.iter_curriculum_entries():
        cid = class_id_map[(entry["academic_year"], entry["branch"], entry["semester"])]
        key = (
            entry["subject_name"].lower(),
            cid,
            entry["minor_stream"] or "",
            entry["curriculum_version"],
        )
        if key in existing_curr_keys:
            continue
        sub_uid = f"curr_{uuid.uuid5(uuid.NAMESPACE_DNS, f'{key[0]}|{key[1]}|{key[2]}|{key[3]}').hex[:10]}"
        cur.execute("""
        INSERT OR IGNORE INTO subjects (
            id, code, name, faculty_id, faculty_name, department, room, total_held,
            subject_code, subject_name, academic_class_id, branch, academic_year, semester,
            subject_type, location, is_active, credits, subject_category, is_compulsory,
            minor_stream, curriculum_version, needs_admin_verification, created_at
        ) VALUES (?, NULL, ?, '', '', ?, '', 0, NULL, ?, ?, ?, ?, ?, ?, '', 1, ?, ?, ?, ?, ?, ?, ?)
        """, (
            sub_uid,
            entry["subject_name"],
            entry["branch"],
            entry["subject_name"],
            cid,
            entry["branch"],
            entry["academic_year"],
            entry["semester"],
            entry["subject_type"],
            entry["credits"],
            entry["subject_category"],
            1 if entry["is_compulsory"] else 0,
            entry["minor_stream"],
            entry["curriculum_version"],
            1 if entry["needs_admin_verification"] else 0,
            now_iso,
        ))
        existing_curr_keys[key] = sub_uid

    # Deactivate/clean any orphan NULL-named legacy subjects so official catalogue stays clean
    cur.execute("""
    UPDATE subjects SET is_active = 0
    WHERE (subject_name IS NULL AND name IS NULL) OR academic_class_id IS NULL
    """)
    conn.commit()

    # Seed Admin user & Demo Faculty accounts
    seed_users = [
        ("admin_01", "University Administrator", "admin@university.edu", "admin123", "admin", "Administration", ""),
        ("fac_01", "Dr. Marcus Vance", "m.vance@university.edu", "faculty123", "faculty", "CSE", "EMP1001"),
    ]
    for uid, uname, uemail, upwd, urole, udept, uroll in seed_users:
        cur.execute("SELECT id FROM users WHERE lower(email) = ?", (uemail.lower(),))
        if not cur.fetchone():
            cur.execute("""
            INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (uid, uname, uemail, crypto_service.hash_password(upwd), urole, udept, uroll, now_iso))

    # Ensure existing faculty users in `users` have `faculty` profiles (demo fac_01/fac_8168 approved)
    cur.execute("SELECT * FROM users WHERE role = 'faculty'")
    for fuser in cur.fetchall():
        fid = fuser["id"]
        cur.execute("SELECT id FROM faculty WHERE id = ?", (fid,))
        if not cur.fetchone():
            emp = fuser["roll_no"] or f"EMP{abs(hash(fid)) % 9000 + 1000}"
            cur.execute("""
            INSERT OR IGNORE INTO faculty (id, auth_user_id, full_name, employee_id, email, phone, department, approval_status, created_at)
            VALUES (?, ?, ?, ?, ?, '9876500001', ?, 'APPROVED', ?)
            """, (fid, fid, fuser["name"], emp, fuser["email"].lower(), fuser["department"] or "CSE", fuser["created_at"] or now_iso))

    # Ensure fac_01 has approved sample teaching assignments
    fac01_assigns = [
        ("fs_demo_1", "fac_01", "sub_cs301", class_id_map[("3rd Year", "CSE", "5")], "A"),
        ("fs_demo_2", "fac_01", "sub_cs304", class_id_map[("3rd Year", "CSE", "5")], None),
    ]
    for fsid, fid, sid, cid, sec in fac01_assigns:
        cur.execute("""
        INSERT OR IGNORE INTO faculty_subjects (id, faculty_id, subject_id, academic_class_id, section, approval_status, created_at)
        VALUES (?, ?, ?, ?, ?, 'APPROVED', ?)
        """, (fsid, fid, sid, cid, sec, now_iso))

    # Seed 5 demo students if empty, and backfill academic enrollments for all students
    cur.execute("SELECT COUNT(*) FROM students")
    if cur.fetchone()[0] == 0:
        demo_students = [
            ("stu_01", "Alex Rivera", "2024CS042", "alex.rivera@university.edu", 82, None, "stu_01", "Alex Rivera", "2024CS042", "9876543201", "CSE", "CSE", "3rd Year", "5", "A", now_iso),
            ("stu_02", "Maya Chen", "2024CS015", "maya.chen@university.edu", 94, None, "stu_02", "Maya Chen", "2024CS015", "9876543202", "CSE", "CSE", "3rd Year", "5", "A", now_iso),
            ("stu_03", "Devin Cooper", "2024CS063", "devin.c@university.edu", 68, None, "stu_03", "Devin Cooper", "2024CS063", "9876543203", "CSE", "CSE", "3rd Year", "5", "B", now_iso),
            ("stu_04", "Amina Zahra", "2024CS008", "amina.z@university.edu", 91, None, "stu_04", "Amina Zahra", "2024CS008", "9876543204", "CSE", "CSE", "3rd Year", "5", "A", now_iso),
            ("stu_05", "Lucas Rossi", "2024CS089", "lucas.r@university.edu", 62, None, "stu_05", "Lucas Rossi", "2024CS089", "9876543205", "DSAI", "DSAI", "2nd Year", "3", "B", now_iso),
        ]
        cur.executemany("""
        INSERT INTO students (
            id, name, roll_no, email, overall_pct, photo_path,
            auth_user_id, full_name, roll_number, phone, department, branch, academic_year, semester, section, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, demo_students)
        conn.commit()

    # Ensure demo student users exist in users table
    demo_stu_users = [
        ("stu_01", "Alex Rivera", "alex.rivera@university.edu", "alex123", "CSE", "2024CS042"),
        ("stu_02", "Maya Chen", "maya.chen@university.edu", "maya123", "CSE", "2024CS015"),
        ("stu_03", "Devin Cooper", "devin.c@university.edu", "devin123", "CSE", "2024CS063"),
        ("stu_04", "Amina Zahra", "amina.z@university.edu", "amina123", "CSE", "2024CS008"),
        ("stu_05", "Lucas Rossi", "lucas.r@university.edu", "lucas123", "DSAI", "2024CS089"),
    ]
    for uid, uname, uemail, upwd, udept, uroll in demo_stu_users:
        cur.execute("SELECT id FROM users WHERE id = ? OR lower(email) = ?", (uid, uemail.lower()))
        if not cur.fetchone():
            cur.execute("""
            INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
            VALUES (?, ?, ?, ?, 'student', ?, ?, ?)
            """, (uid, uname, uemail, crypto_service.hash_password(upwd), udept, uroll, now_iso))

    # Backfill student academic_year, normalized branch, and student_enrollments
    cur.execute("SELECT * FROM students")
    for s in cur.fetchall():
        sem = str(s["semester"] or "5").strip()
        if sem not in SEMESTER_TO_YEAR:
            sem = "5"
        yr = s["academic_year"] if s["academic_year"] in ACADEMIC_YEARS else SEMESTER_TO_YEAR[sem]
        br = normalize_branch(s["branch"] or s["department"] or "CSE")
        sec = (s["section"] or "A").strip().upper()
        cur.execute("""
        UPDATE students
        SET full_name = COALESCE(full_name, name),
            roll_number = COALESCE(roll_number, roll_no),
            auth_user_id = COALESCE(auth_user_id, id),
            branch = ?, academic_year = ?, semester = ?, section = ?
        WHERE id = ?
        """, (br, yr, sem, sec, s["id"]))

        cid = class_id_map.get((yr, br, sem))
        if cid:
            cur.execute("""
            INSERT OR IGNORE INTO student_enrollments (id, student_id, academic_class_id, section, created_at)
            VALUES (?, ?, ?, ?, ?)
            """, (f"enr_{s['id']}_{cid}", s["id"], cid, sec, now_iso))

            # Ensure curriculum_version is set & automatically backfill compulsory IIITNR subjects
            cur_ver = s["curriculum_version"] if "curriculum_version" in s.keys() and s["curriculum_version"] else curriculum_data.CURRICULUM_VERSION
            sel_minor = s["selected_minor_stream"] if "selected_minor_stream" in s.keys() else None
            cur.execute("""
            UPDATE students SET curriculum_version = COALESCE(curriculum_version, ?) WHERE id = ?
            """, (cur_ver, s["id"]))
            cur.execute("""
            SELECT id, subject_category FROM subjects
            WHERE academic_class_id = ?
              AND COALESCE(is_active, 1) = 1
              AND COALESCE(is_compulsory, 1) = 1
              AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?
            """, (cid, cur_ver))
            for sub_row in cur.fetchall():
                cur.execute("""
                INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
                VALUES (?, ?, ?, ?, 'APPROVED', ?)
                """, (f"ss_{s['id']}_{sub_row['id']}", s["id"], sub_row["id"], cid, now_iso))

            if sel_minor:
                cur.execute("""
                SELECT id FROM subjects
                WHERE academic_class_id = ?
                  AND COALESCE(is_active, 1) = 1
                  AND minor_stream = ?
                  AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?
                """, (cid, sel_minor, cur_ver))
                for m_row in cur.fetchall():
                    cur.execute("""
                    INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
                    VALUES (?, ?, ?, ?, 'APPROVED', ?)
                    """, (f"ss_{s['id']}_{m_row['id']}", s["id"], m_row["id"], cid, now_iso))

    # Backfill existing active demo sessions to align with academic_class_id
    cur.execute("SELECT * FROM sessions WHERE status = 'active'")
    for r in cur.fetchall():
        sid = r["id"]
        fid = r["faculty_id"] or "fac_01"
        sub_id = r["subject_id"] or "sub_cs301"
        cur.execute("SELECT academic_class_id FROM subjects WHERE id = ?", (sub_id,))
        sub_r = cur.fetchone()
        cid = sub_r["academic_class_id"] if sub_r else class_id_map[("3rd Year", "CSE", "5")]
        tok_hash = r["session_token_hash"] or qr_service.compute_session_token_hash(sid, fid, r["created_at"] or now_iso)
        exp = r["expiry_time"] or (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        raw_sec = r["section"]
        if raw_sec is None and r["class_section"] and str(r["class_section"]).lower() not in ("all", "all sections", ""):
            raw_sec = normalize_section(r["class_section"])
        cur.execute("""
        UPDATE sessions SET academic_class_id = COALESCE(academic_class_id, ?), section = ?, session_token_hash = ?, expiry_time = ?, qr_interval_seconds = 10
        WHERE id = ?
        """, (cid, raw_sec, tok_hash, exp, sid))
        cur.execute("""
        INSERT OR IGNORE INTO attendance_sessions (
            id, faculty_id, subject_id, subject_name, faculty_name, class_section, topic,
            session_token_hash, qr_interval_seconds, start_time, expiry_time, status, academic_class_id, section
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 10, ?, ?, 'active', ?, ?)
        """, (sid, fid, sub_id, r["subject_name"], r["faculty_name"], format_section_label(raw_sec), r["topic"], tok_hash, r["created_at"] or now_iso, exp, cid, raw_sec))

    conn.commit()
    conn.close()


init_database()


# ---------------- SUPABASE CLIENT HELPERS ----------------

def is_supabase_active() -> bool:
    """True when Supabase Auth/DB should be used (configured for main DB or mocked in tests)."""
    return supabase_auth_service.is_supabase_enabled(is_default_db=(DB_PATH == _DEFAULT_DB_PATH))


def get_supabase_client():
    """Initializes and returns the Supabase client safely if configured."""
    if not is_supabase_active():
        return None
    return supabase_auth_service.create_supabase_client()


def _get_authenticated_subject_client():
    """Return the current user's authenticated client; never use anon access for writes."""
    if not is_supabase_active():
        raise supabase_subject_catalogue.SubjectCatalogueError("Supabase subject storage is not enabled.")
    try:
        state = st.session_state
        client = supabase_auth_service.restore_supabase_session(
            state, is_default_db=(DB_PATH == _DEFAULT_DB_PATH)
        )
    except Exception as exc:
        raise supabase_subject_catalogue.SubjectCatalogueError(
            "An authenticated Supabase session is required for subject operations."
        ) from exc
    if client is None or not state.get("supa_access_token"):
        raise supabase_subject_catalogue.SubjectCatalogueError(
            "An authenticated Supabase session is required for subject operations."
        )
    return client


def _get_subject_catalogue_read_client():
    """Return a client for subject reads, including public registration reads.

    Faculty registration happens before the applicant has a Supabase Auth
    session. Migrations 002/003 intentionally allow public reads of academic
    classes and active subjects, with RLS restricting the catalogue rows.
    Keep authenticated sessions when present; otherwise use a fresh anon-key
    client for this read-only catalogue path. Never use this client for writes.
    """
    if not is_supabase_active():
        raise supabase_subject_catalogue.SubjectCatalogueError("Supabase subject storage is not enabled.")
    try:
        if st.session_state.get("supa_access_token"):
            return _get_authenticated_subject_client()
    except supabase_subject_catalogue.SubjectCatalogueError:
        raise
    except Exception as exc:
        raise supabase_subject_catalogue.SubjectCatalogueError(
            "Could not access the Supabase subject catalogue. Please retry."
        ) from exc

    # Registration precedes Auth sign-up. This is a read-only anon-key client;
    # existing database RLS permits public reads of active official subjects.
    client = supabase_auth_service.create_supabase_client()
    if client is None:
        raise supabase_subject_catalogue.SubjectCatalogueError(
            "Could not initialize the Supabase subject catalogue. Please retry."
        )
    return client


def restore_supabase_session(session_state=None):
    """Restores or refreshes an authenticated Supabase client on Streamlit reruns."""
    target = session_state
    if target is None:
        try:
            target = st.session_state
        except Exception:
            return None
    return supabase_auth_service.restore_supabase_session(
        target,
        is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
    )


def _upsert_local_student_cache(profile: Dict[str, Any]) -> None:
    """Mirrors Supabase-authenticated student metadata into local SQLite (never stores plaintext password)."""
    sid = str(profile.get("id") or "")
    email_clean = str(profile.get("email") or "").strip().lower()
    if not sid or not email_clean:
        return
    name_clean = str(profile.get("full_name") or profile.get("name") or "Student").strip()
    roll_clean = str(profile.get("roll_number") or profile.get("roll_no") or "").strip().upper()
    branch_clean = normalize_branch(profile.get("branch") or profile.get("department") or "CSE")
    sem_clean = str(profile.get("semester") or "5").strip()
    if sem_clean not in SEMESTER_TO_YEAR:
        sem_clean = "5"
    yr_raw = profile.get("academic_year")
    acad_year = yr_raw if yr_raw in ACADEMIC_YEARS and sem_clean in YEAR_TO_SEMESTERS[yr_raw] else SEMESTER_TO_YEAR[sem_clean]
    sec_clean = (normalize_section(profile.get("section")) or "A").upper()
    phone_clean = str(profile.get("phone") or "").strip()
    cur_ver = str(profile.get("curriculum_version") or curriculum_data.CURRICULUM_VERSION)
    minor_clean = profile.get("selected_minor_stream")
    auth_uid = str(profile.get("auth_user_id") or sid)
    now_iso = datetime.now(timezone.utc).isoformat()

    _, local_cid, _ = get_or_create_academic_class(acad_year, branch_clean, sem_clean)
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        # Keep non-loginable marker for Supabase-managed passwords
        cur.execute("""
        INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
        VALUES (?, ?, ?, '__SUPABASE_AUTH_MANAGED__', 'student', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            email = excluded.email,
            department = excluded.department,
            roll_no = excluded.roll_no
        """, (sid, name_clean, email_clean, branch_clean, roll_clean, now_iso))

        cur.execute("""
        INSERT INTO students (
            id, name, roll_no, email, overall_pct, photo_path,
            auth_user_id, full_name, roll_number, phone, department, branch,
            academic_year, semester, section, curriculum_version, selected_minor_stream, created_at
        ) VALUES (?, ?, ?, ?, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            roll_no = excluded.roll_no,
            email = excluded.email,
            auth_user_id = excluded.auth_user_id,
            full_name = excluded.full_name,
            roll_number = excluded.roll_number,
            phone = excluded.phone,
            department = excluded.department,
            branch = excluded.branch,
            academic_year = excluded.academic_year,
            semester = excluded.semester,
            section = excluded.section,
            curriculum_version = excluded.curriculum_version,
            selected_minor_stream = excluded.selected_minor_stream
        """, (
            sid, name_clean, roll_clean, email_clean,
            auth_uid, name_clean, roll_clean, phone_clean, branch_clean, branch_clean,
            acad_year, sem_clean, sec_clean, cur_ver, minor_clean, now_iso,
        ))
        if local_cid:
            cur.execute("DELETE FROM student_enrollments WHERE student_id = ? AND academic_class_id != ?", (sid, local_cid))
            cur.execute("""
            INSERT INTO student_enrollments (id, student_id, academic_class_id, section, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(student_id, academic_class_id) DO UPDATE SET section = excluded.section
            """, (f"enr_{sid}_{local_cid}", sid, local_cid, sec_clean, now_iso))
        conn.commit()
    finally:
        conn.close()


def _upsert_local_faculty_cache(profile: Dict[str, Any]) -> None:
    """Mirrors Supabase-authenticated faculty metadata and assignments into local SQLite."""
    fid = str(profile.get("id") or "")
    email_clean = str(profile.get("email") or "").strip().lower()
    if not fid or not email_clean:
        return
    name_clean = str(profile.get("full_name") or profile.get("name") or "Faculty").strip()
    emp_clean = str(profile.get("employee_id") or "").strip().upper()
    dept_clean = str(profile.get("department") or "CSE").strip()
    phone_clean = str(profile.get("phone") or "").strip()
    status_clean = str(profile.get("approval_status") or "PENDING").strip().upper()
    auth_uid = str(profile.get("auth_user_id") or fid)
    now_iso = datetime.now(timezone.utc).isoformat()

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
        INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
        VALUES (?, ?, ?, '__SUPABASE_AUTH_MANAGED__', 'faculty', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            email = excluded.email,
            department = excluded.department,
            roll_no = excluded.roll_no
        """, (fid, name_clean, email_clean, dept_clean, emp_clean, now_iso))

        cur.execute("""
        INSERT INTO faculty (
            id, auth_user_id, full_name, employee_id, email, phone, department, approval_status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            auth_user_id = excluded.auth_user_id,
            full_name = excluded.full_name,
            employee_id = excluded.employee_id,
            email = excluded.email,
            phone = excluded.phone,
            department = excluded.department,
            approval_status = excluded.approval_status
        """, (fid, auth_uid, name_clean, emp_clean, email_clean, phone_clean, dept_clean, status_clean, now_iso))

        for a in (profile.get("assignments") or []):
            sub_id = a.get("subject_id")
            if not sub_id:
                continue
            yr = a.get("academic_year")
            br = a.get("branch")
            sem = str(a.get("semester") or "")
            local_cid = None
            if yr in ACADEMIC_YEARS and sem in YEAR_TO_SEMESTERS.get(yr, []):
                ok_c, resolved_cid, _ = get_or_create_academic_class(yr, br or dept_clean, sem)
                if ok_c:
                    local_cid = resolved_cid
            if not local_cid:
                cur.execute("SELECT academic_class_id FROM subjects WHERE id = ?", (sub_id,))
                sr = cur.fetchone()
                if sr:
                    local_cid = sr["academic_class_id"]
            if not local_cid:
                continue
            # Supabase may contain Admin-created subjects that are absent from
            # this process's SQLite cache. Mirror the assignment's subject
            # metadata so the existing local attendance/session queries can
            # render and launch the approved class.
            sub_name = str(a.get("subject_name") or "Unknown subject").strip()
            sub_code = a.get("subject_code") or a.get("code")
            cur.execute("""
                INSERT INTO subjects (
                    id, code, name, faculty_id, faculty_name, department, room,
                    total_held, subject_code, subject_name, academic_class_id,
                    branch, academic_year, semester, subject_type, location,
                    is_active, created_at
                ) VALUES (?, ?, ?, NULL, NULL, ?, ?, 20, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    code = COALESCE(excluded.code, subjects.code),
                    name = excluded.name,
                    subject_code = COALESCE(excluded.subject_code, subjects.subject_code),
                    subject_name = excluded.subject_name,
                    academic_class_id = excluded.academic_class_id,
                    branch = excluded.branch,
                    academic_year = excluded.academic_year,
                    semester = excluded.semester,
                    subject_type = excluded.subject_type,
                    location = excluded.location,
                    is_active = excluded.is_active
            """, (
                sub_id, sub_code, sub_name, dept_clean, a.get("location") or a.get("room"),
                sub_code, sub_name, local_cid, normalize_branch(br or dept_clean), yr, sem,
                a.get("subject_type") or "Theory", a.get("location") or a.get("room"),
                1 if a.get("is_active", True) else 0, a.get("created_at") or now_iso,
            ))
            fs_id = str(a.get("id") or f"fs_{uuid.uuid4().hex[:10]}")
            sec_val = normalize_section(a.get("section"))
            asg_stat = str(a.get("approval_status") or "PENDING").strip().upper()
            cur.execute("""
            INSERT INTO faculty_subjects (id, faculty_id, subject_id, academic_class_id, section, approval_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                approval_status = excluded.approval_status,
                section = excluded.section
            """, (fs_id, fid, sub_id, local_cid, sec_val, asg_stat, a.get("created_at") or now_iso))
        conn.commit()
    finally:
        conn.close()


def check_faculty_registration_duplicates(email: str, employee_id: str) -> Optional[str]:
    """Checks both Supabase (if active) and local DB for duplicate faculty email or Employee ID."""
    email_clean = (email or "").strip().lower()
    emp_clean = (employee_id or "").strip().upper()
    if is_supabase_active():
        client = get_supabase_client()
        if client is not None:
            rem_err = supabase_auth_service.check_remote_faculty_uniqueness(client, email_clean, emp_clean)
            if rem_err:
                return rem_err
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE lower(email) = ?", (email_clean,))
        if cur.fetchone():
            return "A user account with this Faculty Email already exists."
        cur.execute("SELECT id FROM faculty WHERE lower(employee_id) = ?", (emp_clean.lower(),))
        if cur.fetchone():
            return f"Employee ID '{emp_clean}' is already registered."
    finally:
        conn.close()
    return None


# ---------------- ACADEMIC CATALOG & SECTIONS ----------------

def get_configured_sections() -> List[str]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT section_name FROM configured_sections ORDER BY section_name ASC")
    rows = [r["section_name"] for r in cur.fetchall()]
    conn.close()
    return rows or ["A", "B", "C"]


def admin_add_section(actor_role: str, section_name: str) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can configure sections."
    sec = normalize_section(section_name)
    if not sec:
        return False, "Please enter a valid section label (e.g. D, AI-1)."
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO configured_sections (section_name, created_at) VALUES (?, ?)", (sec, datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    return True, f"Section '{sec}' added."


def admin_remove_section(actor_role: str, section_name: str) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can remove sections."
    sec = normalize_section(section_name)
    if not sec:
        return False, "Invalid section."
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM configured_sections WHERE section_name = ?", (sec,))
    conn.commit()
    conn.close()
    return True, f"Section '{sec}' removed."


def get_or_create_academic_class(academic_year: str, branch: str, semester: str) -> Tuple[bool, Optional[str], str]:
    """
    Finds or creates a unique academic_classes row without duplicates.
    Validates that semester matches academic_year.
    """
    if academic_year not in ACADEMIC_YEARS:
        return False, None, f"Invalid Academic Year '{academic_year}'."
    sem_clean = str(semester).strip()
    valid_sems = YEAR_TO_SEMESTERS[academic_year]
    if sem_clean not in valid_sems:
        return False, None, f"Semester '{sem_clean}' is not valid for {academic_year} (allowed: {', '.join(valid_sems)})."
    br_clean = normalize_branch(branch)

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id FROM academic_classes WHERE academic_year = ? AND branch = ? AND semester = ?",
        (academic_year, br_clean, sem_clean),
    )
    row = cur.fetchone()
    if row:
        cid = row["id"]
        conn.close()
        return True, cid, "OK"

    cid = f"cls_{uuid.uuid4().hex[:8]}"
    cur.execute("""
    INSERT INTO academic_classes (id, academic_year, branch, semester, section, created_at)
    VALUES (?, ?, ?, ?, NULL, ?)
    """, (cid, academic_year, br_clean, sem_clean, datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    return True, cid, "Created academic class."


def _auto_generate_subject_code(cur: sqlite3.Cursor, branch: str, semester: str, subject_name: str) -> str:
    prefix = normalize_branch(branch)[:2].upper()
    base_num = int(semester) * 100 + 10
    for offset in range(1, 90):
        candidate = f"{prefix}{base_num + offset}"
        cur.execute("SELECT id FROM subjects WHERE lower(COALESCE(subject_code, code)) = ?", (candidate.lower(),))
        if not cur.fetchone():
            return candidate
    return f"{prefix}{semester}{random.randint(10, 99)}"


def get_branches(active_only: bool = True) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    sql = "SELECT * FROM branches"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY CASE code WHEN 'CSE' THEN 0 WHEN 'DSAI' THEN 1 WHEN 'ECE' THEN 2 ELSE 3 END, code ASC"
    cur.execute(sql)
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
    conn.close()
    return rows


def get_active_branch_codes() -> List[str]:
    rows = get_branches(active_only=True)
    return [r["code"] for r in rows] or list(BRANCHES)


def admin_add_branch(actor_role: str, code: str, name: str) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can add branches."
    code_clean = re.sub(r"[^A-Za-z0-9_-]", "", (code or "").strip().upper())
    name_clean = (name or "").strip()
    if len(code_clean) < 2 or len(name_clean) < 3:
        return False, "Please provide both a valid branch code (e.g. ME, CE) and full branch name."
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM branches WHERE upper(code) = ?", (code_clean,))
    if cur.fetchone():
        conn.close()
        return False, f"Branch '{code_clean}' already exists."
    cur.execute("""
    INSERT INTO branches (id, code, name, is_active, created_at)
    VALUES (?, ?, ?, 1, ?)
    """, (f"br_{uuid.uuid4().hex[:8]}", code_clean, name_clean, now_iso))
    for yr, sems in YEAR_TO_SEMESTERS.items():
        for sem in sems:
            cur.execute("""
            INSERT OR IGNORE INTO academic_classes (id, academic_year, branch, semester, section, created_at)
            VALUES (?, ?, ?, ?, NULL, ?)
            """, (f"cls_{yr[0]}y_{code_clean.lower()}_s{sem}", yr, code_clean, sem, now_iso))
    conn.commit()
    conn.close()
    return True, f"Official branch '{code_clean} — {name_clean}' added across all 8 semesters."


def admin_toggle_branch(actor_role: str, code: str, is_active: bool) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can update branches."
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE branches SET is_active = ? WHERE upper(code) = ?", (1 if is_active else 0, (code or "").strip().upper()))
    affected = cur.rowcount
    conn.commit()
    conn.close()
    return (affected > 0), ("Branch status updated." if affected else "Branch not found.")


def get_curriculum_versions(active_only: bool = False) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    sql = "SELECT * FROM curriculum_versions"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY created_at ASC"
    cur.execute(sql)
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
    conn.close()
    return rows


def admin_add_curriculum_version(actor_role: str, version_code: str, name: str, effective_from: str = "") -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can configure curriculum versions."
    vcode = (version_code or "").strip()
    vname = (name or "").strip()
    if not vcode or not vname:
        return False, "Version code and name are required."
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM curriculum_versions WHERE lower(version_code) = ?", (vcode.lower(),))
    if cur.fetchone():
        conn.close()
        return False, f"Curriculum version '{vcode}' already exists."
    cur.execute("""
    INSERT INTO curriculum_versions (id, version_code, name, effective_from, is_active, created_at)
    VALUES (?, ?, ?, ?, 1, ?)
    """, (f"cv_{uuid.uuid4().hex[:8]}", vcode, vname, (effective_from or "").strip(), datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    return True, f"Curriculum version '{vcode}' created."


def get_minor_streams(active_only: bool = True) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    sql = "SELECT * FROM minor_streams"
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY id ASC"
    cur.execute(sql)
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
    conn.close()
    return rows


def admin_add_minor_stream(actor_role: str, stream_name: str, description: str = "") -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can add minor streams."
    sname = (stream_name or "").strip()
    if len(sname) < 3:
        return False, "Please provide a valid minor stream name."
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM minor_streams WHERE lower(stream_name) = ?", (sname.lower(),))
    if cur.fetchone():
        conn.close()
        return False, f"Minor stream '{sname}' already exists."
    cur.execute("""
    INSERT INTO minor_streams (id, stream_name, description, is_active, created_at)
    VALUES (?, ?, ?, 1, ?)
    """, (f"ms_{uuid.uuid4().hex[:8]}", sname, (description or "").strip(), datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    return True, f"Multidisciplinary minor stream '{sname}' added."


def get_minor_stream_courses(
    minor_stream: Optional[str] = None,
    branch: Optional[str] = None,
    semester: Optional[str] = None,
    active_only: bool = True,
) -> List[Dict[str, Any]]:
    """Returns minor courses separately from compulsory branch curricula."""
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT s.id, COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           COALESCE(s.subject_type, 'Theory') as subject_type,
           COALESCE(s.subject_category, 'Minor') as subject_category,
           s.minor_stream, s.credits,
           COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') as curriculum_version,
           COALESCE(s.needs_admin_verification, 0) as needs_admin_verification,
           COALESCE(s.is_active, 1) as is_active,
           s.academic_class_id, s.branch, s.academic_year, s.semester
    FROM subjects s
    WHERE s.minor_stream IS NOT NULL AND s.minor_stream != ''
    """
    params: List[Any] = []
    if active_only:
        sql += " AND COALESCE(s.is_active, 1) = 1"
    if minor_stream and minor_stream != "All":
        sql += " AND s.minor_stream = ?"
        params.append(minor_stream)
    if branch and branch != "All":
        sql += " AND s.branch = ?"
        params.append(normalize_branch(branch))
    if semester and semester != "All":
        sql += " AND s.semester = ?"
        params.append(str(semester).strip())
    sql += " ORDER BY s.minor_stream ASC, CAST(s.semester AS INTEGER) ASC, subject_name ASC"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
        r["needs_admin_verification"] = bool(r.get("needs_admin_verification", 0))
    conn.close()
    return rows


def get_subjects_for_class(
    academic_year: str,
    branch: str,
    semester: str,
    active_only: bool = True,
    include_minor_courses: bool = False,
    curriculum_version: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Dynamically fetches official subjects from database matching (Year, Branch, Semester)."""
    br_clean = normalize_branch(branch)
    sem_clean = str(semester).strip()
    if is_supabase_active():
        return supabase_subject_catalogue.list_for_class(
            _get_subject_catalogue_read_client(), academic_year, br_clean, sem_clean,
            active_only=active_only, include_minor_courses=include_minor_courses,
            curriculum_version=curriculum_version,
        )
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT s.id, COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           COALESCE(s.subject_type, 'Theory') as subject_type,
           COALESCE(s.subject_category, 'Compulsory') as subject_category,
           COALESCE(s.is_compulsory, 1) as is_compulsory,
           s.minor_stream, s.credits,
           COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') as curriculum_version,
           COALESCE(s.needs_admin_verification, 0) as needs_admin_verification,
           COALESCE(s.location, s.room, '') as location,
           COALESCE(s.is_active, 1) as is_active,
           s.academic_class_id, s.room, s.total_held,
           ac.academic_year, ac.branch, ac.semester
    FROM subjects s
    JOIN academic_classes ac ON s.academic_class_id = ac.id
    WHERE ac.academic_year = ? AND ac.branch = ? AND ac.semester = ?
    """
    params: List[Any] = [academic_year, br_clean, sem_clean]
    if active_only:
        sql += " AND COALESCE(s.is_active, 1) = 1"
    if not include_minor_courses:
        sql += " AND (s.minor_stream IS NULL OR s.minor_stream = '')"
    if curriculum_version:
        sql += " AND COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') = ?"
        params.append(curriculum_version)
    sql += " ORDER BY COALESCE(s.is_compulsory, 1) DESC, CASE COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') WHEN 'IIITNR-BTech-v1' THEN 0 ELSE 1 END, COALESCE(s.subject_name, s.name) ASC"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
        r["is_compulsory"] = bool(r.get("is_compulsory", 1))
        r["needs_admin_verification"] = bool(r.get("needs_admin_verification", 0))
    conn.close()
    return rows


def get_curriculum_preview_for_class(
    academic_year: str,
    branch: str,
    semester: str,
    curriculum_version: str = "IIITNR-BTech-v1",
) -> Dict[str, List[Dict[str, Any]]]:
    """Returns compulsory vs optional/elective subjects for registration preview without manual student entry."""
    all_subs = get_subjects_for_class(
        academic_year, branch, semester,
        active_only=True, include_minor_courses=False, curriculum_version=curriculum_version,
    )
    compulsory = [s for s in all_subs if s.get("is_compulsory")]
    optional = [s for s in all_subs if not s.get("is_compulsory")]
    return {"compulsory": compulsory, "optional": optional}


def get_all_subjects_catalog(
    search_query: str = "",
    branch: Optional[str] = None,
    academic_year: Optional[str] = None,
    semester: Optional[str] = None,
    active_only: bool = False,
    subject_category: Optional[str] = None,
    curriculum_version: Optional[str] = None,
    include_minor_courses: bool = True,
) -> List[Dict[str, Any]]:
    """Returns official subjects catalog with optional search & curriculum filters."""
    if is_supabase_active():
        clean_branch = normalize_branch(branch) if branch and branch != "All" else branch
        return supabase_subject_catalogue.list_catalog(
            _get_authenticated_subject_client(), search_query=search_query, branch=clean_branch,
            academic_year=academic_year, semester=semester, active_only=active_only,
            subject_category=subject_category,
            curriculum_version=curriculum_version, include_minor_courses=include_minor_courses,
        )
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT s.id, COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           COALESCE(s.subject_type, 'Theory') as subject_type,
           COALESCE(s.subject_category, 'Compulsory') as subject_category,
           COALESCE(s.is_compulsory, 1) as is_compulsory,
           s.minor_stream, s.credits,
           COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') as curriculum_version,
           COALESCE(s.needs_admin_verification, 0) as needs_admin_verification,
           COALESCE(s.location, s.room, '') as location,
           COALESCE(s.is_active, 1) as is_active,
           s.academic_class_id, s.room, s.total_held, s.created_at,
           COALESCE(ac.academic_year, s.academic_year) as academic_year,
           COALESCE(ac.branch, s.branch) as branch,
           COALESCE(ac.semester, s.semester) as semester
    FROM subjects s
    LEFT JOIN academic_classes ac ON s.academic_class_id = ac.id
    WHERE COALESCE(s.subject_name, s.name) IS NOT NULL
    """
    params: List[Any] = []
    if active_only:
        sql += " AND COALESCE(s.is_active, 1) = 1"
    if not include_minor_courses:
        sql += " AND (s.minor_stream IS NULL OR s.minor_stream = '')"
    if academic_year and academic_year != "All":
        sql += " AND COALESCE(ac.academic_year, s.academic_year) = ?"
        params.append(academic_year)
    if branch and branch != "All":
        sql += " AND COALESCE(ac.branch, s.branch) = ?"
        params.append(normalize_branch(branch))
    if semester and semester != "All":
        sql += " AND COALESCE(ac.semester, s.semester) = ?"
        params.append(str(semester).strip())
    if subject_category and subject_category != "All":
        sql += " AND COALESCE(s.subject_category, 'Compulsory') = ?"
        params.append(subject_category)
    if curriculum_version and curriculum_version != "All":
        sql += " AND COALESCE(s.curriculum_version, 'IIITNR-BTech-v1') = ?"
        params.append(curriculum_version)
    if search_query and search_query.strip():
        q = f"%{search_query.strip().lower()}%"
        sql += " AND (lower(COALESCE(s.subject_name, s.name)) LIKE ? OR lower(COALESCE(s.subject_code, s.code, '')) LIKE ? OR lower(COALESCE(s.minor_stream, '')) LIKE ?)"
        params.extend([q, q, q])

    sql += " ORDER BY COALESCE(s.curriculum_version, 'IIITNR-BTech-v1'), COALESCE(ac.academic_year, s.academic_year), COALESCE(ac.branch, s.branch), CAST(COALESCE(ac.semester, s.semester, '1') AS INTEGER), COALESCE(s.is_compulsory, 1) DESC, COALESCE(s.subject_name, s.name)"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["is_active"] = bool(r.get("is_active", 1))
        r["is_compulsory"] = bool(r.get("is_compulsory", 1))
        r["needs_admin_verification"] = bool(r.get("needs_admin_verification", 0))
    conn.close()
    return rows


def admin_add_subject(
    actor_role: str,
    subject_code: str,
    subject_name: str,
    academic_year: str,
    branch: str,
    semester: str,
    room: str = "Room 101",
    location: Optional[str] = None,
    subject_type: str = "Theory",
    is_active: bool = True,
    credits: Optional[float] = None,
    subject_category: str = "Compulsory",
    is_compulsory: bool = True,
    minor_stream: Optional[str] = None,
    curriculum_version: str = "IIITNR-BTech-v1",
    allow_blank_code: bool = False,
) -> Tuple[bool, Optional[str], str]:
    if actor_role != "admin":
        return False, None, "Unauthorized: Only administrators can add subjects."
    if not subject_name.strip():
        return False, None, "Subject name is required."
    if is_supabase_active():
        try:
            sid = supabase_subject_catalogue.add_subject(
                _get_authenticated_subject_client(), subject_code=subject_code,
                subject_name=subject_name, academic_year=academic_year,
                branch=normalize_branch(branch), semester=str(semester).strip(), room=room,
                location=location, subject_type=subject_type if subject_type in SUBJECT_TYPES else "Theory",
                is_active=is_active, credits=credits,
                subject_category=subject_category if subject_category in SUBJECT_CATEGORIES else "Compulsory",
                is_compulsory=is_compulsory, minor_stream=minor_stream,
                curriculum_version=(curriculum_version or curriculum_data.CURRICULUM_VERSION).strip(),
            )
            return True, sid, f"Official subject '{(subject_code or '').strip().upper() or 'TBD'} — {subject_name.strip()}' added to {academic_year} {normalize_branch(branch)} Sem {semester}."
        except Exception as exc:
            return False, None, str(exc)
    if subject_type not in SUBJECT_TYPES:
        subject_type = "Theory"
    cat_clean = subject_category if subject_category in SUBJECT_CATEGORIES else ("Minor" if minor_stream else ("Compulsory" if is_compulsory else "Elective"))
    ok_c, cid, c_msg = get_or_create_academic_class(academic_year, branch, semester)
    if not ok_c:
        return False, None, c_msg

    br_clean = normalize_branch(branch)
    loc_clean = (location or room or "Room 101").strip() or "Room 101"
    ms_clean = (minor_stream or "").strip() or None
    if ms_clean:
        is_compulsory = False
        cat_clean = "Minor"
    cv_clean = (curriculum_version or curriculum_data.CURRICULUM_VERSION).strip()
    conn = get_db_connection()
    cur = conn.cursor()

    raw_code = (subject_code or "").strip().upper()
    if raw_code:
        code_clean: Optional[str] = raw_code
    elif allow_blank_code:
        code_clean = None
    else:
        code_clean = _auto_generate_subject_code(cur, br_clean, semester, subject_name)

    if code_clean:
        cur.execute(
            "SELECT id FROM subjects WHERE academic_class_id = ? AND (lower(COALESCE(subject_code, code, '')) = ? OR (lower(COALESCE(subject_name, name)) = ? AND COALESCE(minor_stream, '') = ? AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?))",
            (cid, code_clean.lower(), subject_name.strip().lower(), ms_clean or "", cv_clean),
        )
    else:
        cur.execute(
            "SELECT id FROM subjects WHERE academic_class_id = ? AND lower(COALESCE(subject_name, name)) = ? AND COALESCE(minor_stream, '') = ? AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?",
            (cid, subject_name.strip().lower(), ms_clean or "", cv_clean),
        )
    if cur.fetchone():
        conn.close()
        return False, None, f"Subject '{subject_name.strip()}' already exists for {academic_year} {br_clean} Sem {semester}."

    sid = f"sub_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    needs_verif = 1 if (code_clean is None or credits is None) else 0
    cur.execute("""
    INSERT INTO subjects (
        id, code, name, faculty_id, faculty_name, department, room, total_held,
        subject_code, subject_name, academic_class_id, branch, academic_year, semester,
        subject_type, location, is_active, credits, subject_category, is_compulsory,
        minor_stream, curriculum_version, needs_admin_verification, created_at
    ) VALUES (?, ?, ?, '', '', ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        sid, code_clean, subject_name.strip(),
        br_clean, loc_clean,
        code_clean, subject_name.strip(), cid, br_clean, academic_year, str(semester).strip(),
        subject_type, loc_clean, 1 if is_active else 0, credits, cat_clean,
        1 if is_compulsory else 0, ms_clean, cv_clean, needs_verif, now_iso,
    ))
    conn.commit()
    conn.close()
    code_disp = code_clean or "TBD"
    return True, sid, f"Official subject '{code_disp} — {subject_name.strip()}' added to {academic_year} {br_clean} Sem {semester}."


def admin_update_subject(
    actor_role: str,
    subject_id: str,
    subject_code: str,
    subject_name: str,
    academic_year: str,
    branch: str,
    semester: str,
    subject_type: str = "Theory",
    location: str = "Room 101",
    is_active: bool = True,
    credits: Optional[float] = None,
    subject_category: Optional[str] = None,
    is_compulsory: Optional[bool] = None,
    minor_stream: Optional[str] = None,
    curriculum_version: Optional[str] = None,
    allow_blank_code: bool = False,
) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can edit subjects."
    if not subject_name.strip():
        return False, "Subject name is required."
    if is_supabase_active():
        try:
            client = _get_authenticated_subject_client()
            current = next((s for s in supabase_subject_catalogue.list_catalog(client)
                            if str(s.get("id")) == str(subject_id)), None)
            if current is None:
                return False, "Subject not found or not visible to this account."
            supabase_subject_catalogue.update_subject(
                client, subject_id, subject_code=subject_code, subject_name=subject_name,
                academic_year=academic_year, branch=normalize_branch(branch), semester=str(semester).strip(),
                subject_type=subject_type if subject_type in SUBJECT_TYPES else "Theory",
                location=location, is_active=is_active, credits=credits,
                subject_category=subject_category if subject_category in SUBJECT_CATEGORIES else current.get("subject_category", "Compulsory"),
                is_compulsory=is_compulsory if is_compulsory is not None else current.get("is_compulsory", True),
            )
            return True, "Official subject updated."
        except Exception as exc:
            return False, str(exc)
    code_val = (subject_code or "").strip().upper() or None
    if code_val is None and not allow_blank_code:
        return False, "Subject code and name are required."
    ok_c, cid, c_msg = get_or_create_academic_class(academic_year, branch, semester)
    if not ok_c:
        return False, c_msg
    br_clean = normalize_branch(branch)
    loc_clean = (location or "").strip() or ""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT credits, subject_category, is_compulsory, minor_stream, curriculum_version FROM subjects WHERE id = ?", (subject_id,))
    existing = cur.fetchone()
    if not existing:
        conn.close()
        return False, "Subject not found."
    final_credits = credits if credits is not None else existing["credits"]
    final_cat = subject_category if subject_category in SUBJECT_CATEGORIES else (existing["subject_category"] or "Compulsory")
    final_comp = (1 if is_compulsory else 0) if is_compulsory is not None else existing["is_compulsory"]
    final_ms = ((minor_stream or "").strip() or None) if minor_stream is not None else existing["minor_stream"]
    final_cv = ((curriculum_version or "").strip() or existing["curriculum_version"] or curriculum_data.CURRICULUM_VERSION)
    needs_verif = 1 if (code_val is None or final_credits is None) else 0

    cur.execute("""
    UPDATE subjects
    SET code = ?, name = ?, subject_code = ?, subject_name = ?, academic_class_id = ?,
        department = ?, branch = ?, academic_year = ?, semester = ?,
        subject_type = ?, location = ?, room = ?, is_active = ?,
        credits = ?, subject_category = ?, is_compulsory = ?, minor_stream = ?,
        curriculum_version = ?, needs_admin_verification = ?
    WHERE id = ?
    """, (
        code_val, subject_name.strip(),
        code_val, subject_name.strip(), cid,
        br_clean, br_clean, academic_year, str(semester).strip(),
        subject_type if subject_type in SUBJECT_TYPES else "Theory",
        loc_clean, loc_clean, 1 if is_active else 0,
        final_credits, final_cat, final_comp, final_ms, final_cv, needs_verif, subject_id,
    ))
    affected = cur.rowcount
    conn.commit()
    conn.close()
    return (affected > 0), ("Official subject updated." if affected else "Subject not found.")


def admin_toggle_subject_active(actor_role: str, subject_id: str, is_active: bool) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can activate/deactivate subjects."
    if is_supabase_active():
        try:
            supabase_subject_catalogue.set_active(_get_authenticated_subject_client(), subject_id, is_active)
            return True, f"Subject {'activated' if is_active else 'deactivated'} successfully."
        except Exception as exc:
            return False, str(exc)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE subjects SET is_active = ? WHERE id = ?", (1 if is_active else 0, subject_id))
    affected = cur.rowcount
    conn.commit()
    conn.close()
    if not affected:
        return False, "Subject not found."
    return True, f"Subject {'activated' if is_active else 'deactivated'} successfully."


def admin_delete_subject(actor_role: str, subject_id: str) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can delete subjects."
    if is_supabase_active():
        try:
            client = _get_authenticated_subject_client()
            for table in ("attendance_records", "attendance_sessions", "faculty_subjects", "student_subjects", "subject_requests"):
                refs = supabase_subject_catalogue._run(client.table(table).select("id").eq("subject_id", subject_id).limit(1))
                if refs:
                    return False, "Cannot delete a subject with existing assignments, enrollments, sessions, or records. Deactivate it instead to preserve historical integrity."
            deleted = supabase_subject_catalogue._run(client.table("subjects").delete().eq("id", subject_id).select("id"))
            if not deleted:
                return False, "Subject not found or not visible to this account."
            return True, "Subject deleted successfully."
        except Exception as exc:
            return False, str(exc)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM attendance_records WHERE subject_id = ?", (subject_id,))
    rec_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM attendance WHERE subject_id = ?", (subject_id,))
    legacy_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM sessions WHERE subject_id = ?", (subject_id,))
    sess_cnt = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM attendance_sessions WHERE subject_id = ?", (subject_id,))
    sess_cnt += cur.fetchone()[0]
    if rec_cnt > 0 or legacy_cnt > 0 or sess_cnt > 0:
        conn.close()
        return False, "Cannot delete a subject with existing attendance sessions or records. Deactivate it instead to preserve historical integrity."

    cur.execute("UPDATE subject_requests SET approved_subject_id = NULL WHERE approved_subject_id = ?", (subject_id,))
    cur.execute("DELETE FROM student_subjects WHERE subject_id = ?", (subject_id,))
    cur.execute("DELETE FROM faculty_subjects WHERE subject_id = ?", (subject_id,))
    cur.execute("DELETE FROM subjects WHERE id = ?", (subject_id,))
    conn.commit()
    conn.close()
    return True, "Official subject safely removed from catalogue."


# ---------------- STUDENT REGISTRATION ----------------

def validate_student_registration(
    full_name: str,
    roll_number: str,
    email: str,
    phone: str,
    department: str,
    branch: str,
    semester: str,
    section: str,
    password: str,
    confirm_password: str,
    academic_year: Optional[str] = None,
) -> Tuple[bool, str]:
    if not full_name or len(full_name.strip()) < 2:
        return False, "Please enter your full name (at least 2 characters)."
    if not roll_number or len(roll_number.strip()) < 3:
        return False, "Please enter a valid College Roll Number / Student ID."
    if not email or not EMAIL_REGEX.match(email.strip()):
        return False, "Please enter a valid email address."
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10 or len(digits) > 15:
        return False, "Please enter a valid phone number (10 to 15 digits)."
    if not department or not department.strip():
        return False, "Please select your Department."
    active_branches = get_active_branch_codes()
    br_norm = normalize_branch(branch)
    if not branch or not branch.strip() or (active_branches and br_norm not in active_branches):
        return False, f"Please select a valid active Branch ({', '.join(active_branches)})."
    sem_clean = str(semester or "").strip()
    if sem_clean not in SEMESTER_TO_YEAR:
        return False, "Please select a valid Semester (1-8)."
    if academic_year is not None and str(academic_year).strip():
        ay_clean = str(academic_year).strip()
        if ay_clean not in YEAR_TO_SEMESTERS:
            return False, f"Invalid Academic Year '{ay_clean}'."
        if sem_clean not in YEAR_TO_SEMESTERS[ay_clean]:
            return False, f"Semester {sem_clean} is not valid for {ay_clean} (expected Semester {' or '.join(YEAR_TO_SEMESTERS[ay_clean])})."
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if not (any(c.isalpha() for c in password) and any(c.isdigit() for c in password)):
        return False, "Password must include at least one letter and one number."
    if password != confirm_password:
        return False, "Password and Confirm Password do not match."
    return True, "Valid registration input."


def register_student(
    full_name: str,
    roll_number: str,
    email: str,
    phone: str,
    department: str,
    branch: str,
    semester: str,
    section: str,
    password: str,
    confirm_password: str,
    academic_year: Optional[str] = None,
    selected_subject_ids: Optional[List[str]] = None,
    selected_minor_stream: Optional[str] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    valid, val_msg = validate_student_registration(
        full_name, roll_number, email, phone, department, branch, semester, section, password, confirm_password,
        academic_year=academic_year,
    )
    if not valid:
        return False, None, val_msg

    name_clean = full_name.strip()
    roll_clean = roll_number.strip().upper()
    email_clean = email.strip().lower()
    phone_clean = phone.strip()
    sem_clean = str(semester).strip()
    acad_year = academic_year if academic_year in ACADEMIC_YEARS else SEMESTER_TO_YEAR[sem_clean]
    branch_clean = normalize_branch(branch)
    section_clean = (normalize_section(section) or "A").upper()
    minor_clean = (selected_minor_stream or "").strip() or None

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT id FROM users WHERE lower(email) = ?", (email_clean,))
    if cur.fetchone():
        conn.close()
        return False, None, "An account with this email address already exists."

    cur.execute("SELECT id FROM students WHERE lower(email) = ?", (email_clean,))
    if cur.fetchone():
        conn.close()
        return False, None, "A student profile with this email address already exists."

    cur.execute(
        "SELECT id FROM students WHERE lower(roll_number) = ? OR lower(roll_no) = ?",
        (roll_clean.lower(), roll_clean.lower()),
    )
    if cur.fetchone():
        conn.close()
        return False, None, f"Roll Number '{roll_clean}' is already registered. Roll numbers must be unique."

    cur.execute("SELECT id FROM users WHERE lower(roll_no) = ?", (roll_clean.lower(),))
    if cur.fetchone():
        conn.close()
        return False, None, f"Roll Number '{roll_clean}' is already registered."

    ok_c, class_id, c_msg = get_or_create_academic_class(acad_year, branch_clean, sem_clean)
    if not ok_c:
        conn.close()
        return False, None, c_msg

    pwd_hash = crypto_service.hash_password(password)
    now_iso = datetime.now(timezone.utc).isoformat()

    if is_supabase_active():
        conn.close()
        ok_sb, sb_profile, sb_msg = supabase_auth_service.register_student_supabase(
            full_name=name_clean,
            roll_number=roll_clean,
            email=email_clean,
            phone=phone_clean,
            department=branch_clean,
            branch=branch_clean,
            academic_year=acad_year,
            semester=sem_clean,
            section=section_clean,
            password=password,
            curriculum_version=curriculum_data.CURRICULUM_VERSION,
            selected_minor_stream=minor_clean,
        )
        if not ok_sb or not sb_profile:
            return False, None, sb_msg

        student_id = sb_profile["id"]
        auth_user_id = sb_profile["auth_user_id"]
        _upsert_local_student_cache(sb_profile)
        # Supabase registration already synchronizes the compulsory curriculum
        # inside complete_student_registration (or its authenticated fallback).
        # Do not issue a second authenticated-only RPC before the signup session
        # has been restored, and do not derive the remote count from SQLite.
        if selected_subject_ids:
            add_student_subjects_incremental(student_id, selected_subject_ids)

        return True, {
            **sb_profile,
            "academic_class_id": sb_profile.get("academic_class_id") or class_id,
            "synced_subjects_count": int(sb_profile.get("synced_subjects_count") or 0),
            "face_enrolled": False,
        }, sb_msg

    student_id = f"stu_{uuid.uuid4().hex[:10]}"
    auth_user_id = student_id

    try:
        cur.execute("""
        INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
        VALUES (?, ?, ?, ?, 'student', ?, ?, ?)
        """, (student_id, name_clean, email_clean, pwd_hash, branch_clean, roll_clean, now_iso))

        cur.execute("""
        INSERT INTO students (
            id, name, roll_no, email, overall_pct, photo_path,
            auth_user_id, full_name, roll_number, phone, department, branch, academic_year, semester, section,
            curriculum_version, selected_minor_stream, created_at
        ) VALUES (?, ?, ?, ?, 0, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            student_id, name_clean, roll_clean, email_clean,
            auth_user_id, name_clean, roll_clean, phone_clean,
            branch_clean, branch_clean, acad_year, sem_clean, section_clean,
            curriculum_data.CURRICULUM_VERSION, minor_clean, now_iso,
        ))

        cur.execute("""
        INSERT INTO student_enrollments (id, student_id, academic_class_id, section, created_at)
        VALUES (?, ?, ?, ?, ?)
        """, (f"enr_{uuid.uuid4().hex[:10]}", student_id, class_id, section_clean, now_iso))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        conn.close()
        return False, None, f"Registration conflict: {str(e)}"

    conn.close()

    # Automatically assign official compulsory curriculum subjects for (branch, academic_year, semester)
    sync_res = sync_student_curriculum_subjects(student_id)

    # Also enroll any optional/elective subjects explicitly supplied by registration/caller without wiping synced compulsory ones
    if selected_subject_ids:
        add_student_subjects_incremental(student_id, selected_subject_ids)

    return True, {
        "id": student_id,
        "auth_user_id": auth_user_id,
        "name": name_clean,
        "full_name": name_clean,
        "email": email_clean,
        "phone": phone_clean,
        "role": "student",
        "department": branch_clean,
        "branch": branch_clean,
        "academic_year": acad_year,
        "academic_class_id": class_id,
        "semester": sem_clean,
        "section": section_clean,
        "roll_no": roll_clean,
        "roll_number": roll_clean,
        "curriculum_version": curriculum_data.CURRICULUM_VERSION,
        "selected_minor_stream": minor_clean,
        "synced_subjects_count": sync_res.get("total_compulsory_enrolled", 0),
        "face_enrolled": False,
    }, "Student registration completed! Curriculum subjects assigned automatically. Please enroll your face to continue."


# ---------------- AUTOMATIC CURRICULUM SYNC & SUBJECT MANAGEMENT ----------------

def sync_student_curriculum_subjects(student_id: str) -> Dict[str, Any]:
    """
    Automatically identifies a student's (branch, academic_year, semester, curriculum_version),
    fetches active compulsory official curriculum subjects for that exact class, and creates
    any missing `student_subjects` links idempotently without duplicating enrollments or
    deleting previous attendance history.
    """
    if not student_id:
        return {"synced_added": 0, "total_compulsory_enrolled": 0, "has_curriculum": False}

    if is_supabase_active():
        client = _get_authenticated_subject_client()
        profile_response = client.table("students").select(
            "id,branch,department,academic_year,semester,section,curriculum_version,selected_minor_stream"
        ).eq("id", student_id).execute()
        profiles = getattr(profile_response, "data", None) or []
        if not profiles:
            raise RuntimeError("Student profile is not visible in the authenticated Supabase session.")
        profile = profiles[0]
        sem = str(profile.get("semester") or "").strip()
        if sem not in SEMESTER_TO_YEAR:
            return {"synced_added": 0, "total_compulsory_enrolled": 0, "has_curriculum": False}
        yr = profile.get("academic_year")
        if yr not in ACADEMIC_YEARS or sem not in YEAR_TO_SEMESTERS[yr]:
            yr = SEMESTER_TO_YEAR[sem]
        br = normalize_branch(profile.get("branch") or profile.get("department") or "CSE")
        cur_ver = profile.get("curriculum_version") or curriculum_data.CURRICULUM_VERSION

        enrollment_response = client.table("student_enrollments").select(
            "academic_class_id,section"
        ).eq("student_id", student_id).execute()
        enrollments = getattr(enrollment_response, "data", None) or []
        class_id = next((str(row.get("academic_class_id")) for row in enrollments
                         if row.get("academic_class_id")), None)
        if not class_id:
            raise RuntimeError("Student academic class enrollment is missing in Supabase.")

        sync_response = client.rpc("sync_student_curriculum_subjects", {
            "p_student_id": student_id,
        }).execute()
        sync_data = getattr(sync_response, "data", 0)
        if isinstance(sync_data, list) and sync_data:
            sync_data = sync_data[0]
        if isinstance(sync_data, dict):
            sync_data = sync_data.get("sync_student_curriculum_subjects", 0)
        synced_added = int(sync_data or 0)

        remote_subjects = supabase_subject_catalogue.list_for_class(
            client, yr, br, sem, active_only=True, include_minor_courses=True,
            curriculum_version=cur_ver,
        )
        compulsory_ids = {
            str(row["id"]) for row in remote_subjects
            if row.get("is_compulsory", True) and not row.get("minor_stream")
        }
        selected_minor = (profile.get("selected_minor_stream") or "").strip()
        if selected_minor:
            minor_ids = [
                str(row["id"]) for row in remote_subjects
                if str(row.get("minor_stream") or "").strip() == selected_minor
            ]
            if minor_ids:
                client.table("student_subjects").upsert(
                    [{"student_id": student_id, "subject_id": sid,
                      "academic_class_id": class_id, "approval_status": "APPROVED"}
                     for sid in minor_ids],
                    on_conflict="student_id,subject_id,academic_class_id",
                    ignore_duplicates=True,
                ).execute()

        enrolled_response = client.table("student_subjects").select(
            "subject_id,approval_status"
        ).eq("student_id", student_id).eq("academic_class_id", class_id).execute()
        enrolled_rows = getattr(enrolled_response, "data", None) or []
        total_enrolled = sum(
            1 for row in enrolled_rows if str(row.get("approval_status", "")).upper() == "APPROVED"
        )
        return {
            "synced_added": synced_added,
            "total_compulsory_enrolled": total_enrolled,
            "has_curriculum": bool(compulsory_ids),
            "class_id": class_id,
            "branch": br,
            "academic_year": yr,
            "semester": sem,
        }

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT id, branch, department, academic_year, semester, section,
           COALESCE(curriculum_version, 'IIITNR-BTech-v1') as curriculum_version,
           selected_minor_stream
    FROM students
    WHERE id = ?
    """, (student_id,))
    srow = cur.fetchone()
    if not srow:
        conn.close()
        return {"synced_added": 0, "total_compulsory_enrolled": 0, "has_curriculum": False}

    sem = str(srow["semester"] or "").strip()
    if sem not in SEMESTER_TO_YEAR:
        conn.close()
        return {"synced_added": 0, "total_compulsory_enrolled": 0, "has_curriculum": False}

    yr = srow["academic_year"] if srow["academic_year"] in ACADEMIC_YEARS and sem in YEAR_TO_SEMESTERS[srow["academic_year"]] else SEMESTER_TO_YEAR[sem]
    br = normalize_branch(srow["branch"] or srow["department"] or "CSE")
    sec = (normalize_section(srow["section"]) or "A").upper()
    cur_ver = srow["curriculum_version"] or curriculum_data.CURRICULUM_VERSION
    sel_minor = (srow["selected_minor_stream"] or "").strip() or None
    conn.close()

    ok_c, cid, _ = get_or_create_academic_class(yr, br, sem)
    if not ok_c or not cid:
        return {"synced_added": 0, "total_compulsory_enrolled": 0, "has_curriculum": False}

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    cur = conn.cursor()
    # Ensure normalized student enrollment row points to current academic_class_id
    cur.execute("SELECT id FROM student_enrollments WHERE student_id = ? AND academic_class_id = ?", (student_id, cid))
    if not cur.fetchone():
        cur.execute("DELETE FROM student_enrollments WHERE student_id = ?", (student_id,))
        cur.execute("""
        INSERT INTO student_enrollments (id, student_id, academic_class_id, section, created_at)
        VALUES (?, ?, ?, ?, ?)
        """, (f"enr_{uuid.uuid4().hex[:10]}", student_id, cid, sec, now_iso))

    # Fetch active compulsory subjects for this exact branch + academic_year + semester + curriculum_version
    cur.execute("""
    SELECT id FROM subjects
    WHERE academic_class_id = ?
      AND COALESCE(is_active, 1) = 1
      AND COALESCE(is_compulsory, 1) = 1
      AND (minor_stream IS NULL OR minor_stream = '')
      AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?
    """, (cid, cur_ver))
    compulsory_rows = cur.fetchall()

    added = 0
    for r in compulsory_rows:
        cur.execute("""
        INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
        VALUES (?, ?, ?, ?, 'APPROVED', ?)
        """, (f"ss_{uuid.uuid4().hex[:10]}", student_id, r["id"], cid, now_iso))
        if cur.rowcount > 0:
            added += 1

    # Also auto-enroll chosen minor stream course for this semester if student has selected_minor_stream
    if sel_minor:
        cur.execute("""
        SELECT id FROM subjects
        WHERE academic_class_id = ?
          AND COALESCE(is_active, 1) = 1
          AND minor_stream = ?
          AND COALESCE(curriculum_version, 'IIITNR-BTech-v1') = ?
        """, (cid, sel_minor, cur_ver))
        for mr in cur.fetchall():
            cur.execute("""
            INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
            VALUES (?, ?, ?, ?, 'APPROVED', ?)
            """, (f"ss_{uuid.uuid4().hex[:10]}", student_id, mr["id"], cid, now_iso))
            if cur.rowcount > 0:
                added += 1

    cur.execute("""
    SELECT COUNT(*) FROM student_subjects
    WHERE student_id = ? AND academic_class_id = ? AND approval_status = 'APPROVED'
    """, (student_id, cid))
    total_enrolled = cur.fetchone()[0]

    conn.commit()
    conn.close()
    return {
        "synced_added": added,
        "total_compulsory_enrolled": total_enrolled,
        "has_curriculum": len(compulsory_rows) > 0,
        "class_id": cid,
        "branch": br,
        "academic_year": yr,
        "semester": sem,
    }


def add_student_subjects_incremental(student_id: str, subject_ids: List[str]) -> Tuple[bool, str]:
    """Incrementally links validated active class subjects without removing auto-enrolled compulsory ones."""
    prof = get_student_profile(student_id)
    class_id = prof.get("academic_class_id")
    if not class_id:
        return False, "Student academic class enrollment not found."
    unique_ids = list(dict.fromkeys([str(sid).strip() for sid in (subject_ids or []) if str(sid).strip()]))
    if not unique_ids:
        return True, "No extra subjects to add."

    conn = get_db_connection()
    cur = conn.cursor()
    placeholders = ",".join("?" for _ in unique_ids)
    cur.execute(f"""
    SELECT id, academic_class_id, COALESCE(is_active, 1) as is_active, COALESCE(subject_name, name) as subject_name
    FROM subjects
    WHERE id IN ({placeholders})
    """, tuple(unique_ids))
    found = {r["id"]: dict(r) for r in cur.fetchall()}
    now_iso = datetime.now(timezone.utc).isoformat()
    added = 0
    for sid in unique_ids:
        if sid not in found:
            conn.close()
            return False, f"Subject '{sid}' does not exist in the official catalogue."
        sinfo = found[sid]
        if not bool(sinfo["is_active"]) or str(sinfo["academic_class_id"]) != str(class_id):
            conn.close()
            return False, f"Subject '{sinfo['subject_name']}' is not active for your class."
        cur.execute("""
        INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
        VALUES (?, ?, ?, ?, 'APPROVED', ?)
        """, (f"ss_{uuid.uuid4().hex[:10]}", student_id, sid, class_id, now_iso))
        if cur.rowcount > 0:
            added += 1
    conn.commit()
    conn.close()
    return True, f"Linked {added} subject(s) to your profile."


def set_student_minor_stream(student_id: str, minor_stream: Optional[str]) -> Tuple[bool, str]:
    """Updates a student's selected Multidisciplinary Minor Stream and syncs matching course."""
    ms_clean = (minor_stream or "").strip() or None
    conn = get_db_connection()
    cur = conn.cursor()
    if ms_clean:
        cur.execute("SELECT stream_name FROM minor_streams WHERE stream_name = ? AND is_active = 1", (ms_clean,))
        if not cur.fetchone():
            conn.close()
            return False, f"Minor stream '{ms_clean}' is not active or does not exist."

    # Remove previously selected specific minor-stream courses for student's current enrollment so switching minors stays clean
    cur.execute("""
    DELETE FROM student_subjects
    WHERE student_id = ?
      AND subject_id IN (SELECT id FROM subjects WHERE minor_stream IS NOT NULL AND minor_stream != '')
    """, (student_id,))
    cur.execute("UPDATE students SET selected_minor_stream = ? WHERE id = ?", (ms_clean, student_id))
    conn.commit()
    conn.close()
    sync_student_curriculum_subjects(student_id)
    if ms_clean:
        return True, f"Minor stream set to '{ms_clean}'."
    return True, "Minor stream preference cleared."


def admin_assign_student_minor_stream(actor_role: str, student_id: str, minor_stream: Optional[str]) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can assign minor streams here."
    return set_student_minor_stream(student_id, minor_stream)


def save_student_electives_and_minor(
    student_id: str,
    optional_subject_ids: List[str],
    minor_stream: Optional[str] = None,
) -> Tuple[bool, str]:
    """Saves optional/elective subjects + minor stream while preserving all compulsory curriculum subjects."""
    if is_supabase_active():
        return False, (
            "Optional subject replacement is unavailable in Supabase mode because the required atomic "
            "replacement RPC is not installed. No subjects were changed."
        )
    if minor_stream is not None:
        ok_m, m_msg = set_student_minor_stream(student_id, minor_stream)
        if not ok_m:
            return False, m_msg
    sync_student_curriculum_subjects(student_id)

    prof = get_student_profile(student_id)
    class_id = prof.get("academic_class_id")
    if not class_id:
        return False, "Student academic class not found."

    unique_opt = list(dict.fromkeys([str(sid).strip() for sid in (optional_subject_ids or []) if str(sid).strip()]))
    conn = get_db_connection()
    cur = conn.cursor()
    # Replace only non-compulsory, non-minor-stream optional selections in current class
    cur.execute("""
    DELETE FROM student_subjects
    WHERE student_id = ? AND academic_class_id = ?
      AND subject_id IN (
          SELECT id FROM subjects
          WHERE COALESCE(is_compulsory, 1) = 0 AND (minor_stream IS NULL OR minor_stream = '')
      )
    """, (student_id, class_id))
    now_iso = datetime.now(timezone.utc).isoformat()
    for sid in unique_opt:
        cur.execute("SELECT academic_class_id, COALESCE(is_active, 1) as is_active FROM subjects WHERE id = ?", (sid,))
        sr = cur.fetchone()
        if sr and bool(sr["is_active"]) and str(sr["academic_class_id"]) == str(class_id):
            cur.execute("""
            INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
            VALUES (?, ?, ?, ?, 'APPROVED', ?)
            """, (f"ss_{uuid.uuid4().hex[:10]}", student_id, sid, class_id, now_iso))
    conn.commit()
    conn.close()
    return True, f"Saved {len(unique_opt)} optional/elective subject(s) alongside your compulsory curriculum."


def update_student_academic_class(
    student_id: str,
    branch: str,
    semester: str,
    section: str,
    academic_year: Optional[str] = None,
) -> Tuple[bool, str]:
    """
    Updates student's Branch / Academic Year / Semester / Section, re-syncs official
    compulsory curriculum subjects for the new class, and preserves all prior attendance history.
    """
    if is_supabase_active():
        return False, (
            "Academic class changes are unavailable in Supabase mode because no existing transaction "
            "can update the student profile and enrollment together. No remote or SQLite data was changed."
        )
    sem_clean = str(semester).strip()
    if sem_clean not in SEMESTER_TO_YEAR:
        return False, "Invalid semester (1-8)."
    yr = SEMESTER_TO_YEAR[sem_clean]
    if academic_year is not None and str(academic_year).strip():
        ay = str(academic_year).strip()
        if ay not in YEAR_TO_SEMESTERS or sem_clean not in YEAR_TO_SEMESTERS[ay]:
            return False, f"Semester {sem_clean} does not belong to {ay}."
        yr = ay
    active_branches = get_active_branch_codes()
    br = normalize_branch(branch)
    if active_branches and br not in active_branches:
        return False, f"Invalid branch '{br}'."
    sec = (normalize_section(section) or "A").upper()
    ok_c, cid, c_msg = get_or_create_academic_class(yr, br, sem_clean)
    if not ok_c:
        return False, c_msg

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    UPDATE students SET branch = ?, department = ?, academic_year = ?, semester = ?, section = ? WHERE id = ?
    """, (br, br, yr, sem_clean, sec, student_id))
    cur.execute("DELETE FROM student_enrollments WHERE student_id = ?", (student_id,))
    cur.execute("""
    INSERT INTO student_enrollments (id, student_id, academic_class_id, section, created_at)
    VALUES (?, ?, ?, ?, ?)
    """, (f"enr_{uuid.uuid4().hex[:10]}", student_id, cid, sec, now_iso))
    conn.commit()
    conn.close()

    sync_res = sync_student_curriculum_subjects(student_id)
    return True, (
        f"Academic class updated to {yr} {br} Sem {sem_clean} (Section {sec}). "
        f"Enrolled {sync_res.get('total_compulsory_enrolled', 0)} curriculum subject(s); prior attendance history preserved."
    )


def get_student_matching_official_subjects(student_id: str) -> List[Dict[str, Any]]:
    """
    Returns active official subjects strictly matching the student's (academic_year, branch, semester),
    annotated with `selected=True/False` based on `student_subjects`.
    """
    prof = get_student_profile(student_id)
    yr = prof.get("academic_year") or SEMESTER_TO_YEAR.get(str(prof.get("semester", "5")), "3rd Year")
    br = normalize_branch(prof.get("branch") or prof.get("department") or "CSE")
    sem = str(prof.get("semester") or "5").strip()

    official = get_subjects_for_class(yr, br, sem, active_only=True, include_minor_courses=False)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT subject_id FROM student_subjects WHERE student_id = ? AND approval_status = 'APPROVED'",
        (student_id,),
    )
    selected_ids = {r["subject_id"] for r in cur.fetchall()}
    conn.close()

    for sub in official:
        sub["selected"] = sub["id"] in selected_ids
    return official


def save_student_subjects(student_id: str, subject_ids: List[str]) -> Tuple[bool, str]:
    """
    Saves explicit official subject selections in `student_subjects` for the student's class.
    Validates that every subject is active AND belongs to the student's exact `academic_class_id`.
    Prevents duplicate enrollments.
    """
    prof = get_student_profile(student_id)
    class_id = prof.get("academic_class_id")
    if not class_id:
        return False, "Student academic class enrollment not found."

    unique_ids = list(dict.fromkeys([str(sid).strip() for sid in (subject_ids or []) if str(sid).strip()]))
    conn = get_db_connection()
    cur = conn.cursor()

    if unique_ids:
        placeholders = ",".join("?" for _ in unique_ids)
        cur.execute(f"""
        SELECT id, academic_class_id, COALESCE(is_active, 1) as is_active, COALESCE(subject_name, name) as subject_name
        FROM subjects
        WHERE id IN ({placeholders})
        """, tuple(unique_ids))
        found = {r["id"]: dict(r) for r in cur.fetchall()}

        for sid in unique_ids:
            if sid not in found:
                conn.close()
                return False, f"Subject '{sid}' does not exist in the official catalogue."
            sinfo = found[sid]
            if not bool(sinfo["is_active"]):
                conn.close()
                return False, f"Subject '{sinfo['subject_name']}' is currently inactive."
            if str(sinfo["academic_class_id"]) != str(class_id):
                conn.close()
                return False, f"Subject '{sinfo['subject_name']}' does not belong to your branch/year/semester."

    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        # Remove deselected subjects for this academic class
        cur.execute("DELETE FROM student_subjects WHERE student_id = ? AND academic_class_id = ?", (student_id, class_id))
        for sid in unique_ids:
            cur.execute("""
            INSERT INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
            VALUES (?, ?, ?, ?, 'APPROVED', ?)
            """, (f"ss_{uuid.uuid4().hex[:10]}", student_id, sid, class_id, now_iso))
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        conn.close()
        return False, f"Duplicate subject enrollment prevented: {str(e)}"

    conn.close()
    return True, f"Saved {len(unique_ids)} official subject(s) to your profile."


def get_student_enrolled_subjects_with_stats(student_id: str) -> List[Dict[str, Any]]:
    """
    Returns the student's actual enrolled active official subjects for their current academic class
    from `student_subjects`, with real held-session counts and attendance percentages.
    Never returns 100% when classes_held == 0 (`percentage` is None -> 'No attendance records yet').
    """
    if is_supabase_active():
        client = _get_authenticated_subject_client()
        profile_response = client.table("students").select(
            "id,branch,department,academic_year,semester,section,curriculum_version,selected_minor_stream"
        ).eq("id", student_id).execute()
        profiles = getattr(profile_response, "data", None) or []
        if not profiles:
            raise RuntimeError("Student profile is not visible in the authenticated Supabase session.")
        profile = profiles[0]
        sem = str(profile.get("semester") or "").strip()
        year = profile.get("academic_year")
        branch = normalize_branch(profile.get("branch") or profile.get("department") or "CSE")
        if sem not in SEMESTER_TO_YEAR:
            return []
        if year not in ACADEMIC_YEARS or sem not in YEAR_TO_SEMESTERS[year]:
            year = SEMESTER_TO_YEAR[sem]

        enrollment_response = client.table("student_enrollments").select(
            "academic_class_id,section"
        ).eq("student_id", student_id).execute()
        enrollments = getattr(enrollment_response, "data", None) or []
        class_response = client.table("academic_classes").select(
            "id,academic_year,branch,semester"
        ).execute()
        classes = {str(row.get("id")): row for row in (getattr(class_response, "data", None) or [])}
        current_enrollment = None
        for row in enrollments:
            class_row = classes.get(str(row.get("academic_class_id")))
            if (class_row and class_row.get("academic_year") == year
                    and normalize_branch(class_row.get("branch")) == branch
                    and str(class_row.get("semester")) == sem):
                current_enrollment = row
                break
        if current_enrollment is None:
            raise RuntimeError("Student's current academic class enrollment is not visible in Supabase.")
        class_id = str(current_enrollment["academic_class_id"])
        class_row = classes[class_id]

        enrollment_response = client.table("student_subjects").select(
            "id,subject_id,academic_class_id,approval_status"
        ).eq("student_id", student_id).eq("academic_class_id", class_id).eq(
            "approval_status", "APPROVED"
        ).execute()
        enrolled_rows = getattr(enrollment_response, "data", None) or []
        if not enrolled_rows:
            return []

        catalogue = supabase_subject_catalogue.list_for_class(
            client, year, branch, sem, active_only=True, include_minor_courses=True,
        )
        subjects_by_id = {str(row.get("id")): dict(row) for row in catalogue}
        # Student RLS exposes only active catalogue rows. Keep an enrolled inactive
        # subject's history visible with its ID as the label when its metadata is hidden.
        for enrollment in enrolled_rows:
            sid = str(enrollment.get("subject_id") or "")
            if sid and sid not in subjects_by_id:
                subjects_by_id[sid] = {
                    "id": sid, "subject_code": None, "subject_name": sid,
                    "subject_type": "Theory", "subject_category": "Compulsory",
                    "is_compulsory": True, "is_active": False,
                    "needs_admin_verification": False, "minor_stream": None,
                    "credits": None, "curriculum_version": profile.get("curriculum_version")
                    or curriculum_data.CURRICULUM_VERSION,
                    "location": "", "academic_class_id": class_id,
                    "academic_year": class_row.get("academic_year"),
                    "branch": class_row.get("branch"), "semester": class_row.get("semester"),
                }

        totals_response = client.rpc("get_my_subject_attendance_totals", {
            "p_student_id": student_id,
        }).execute()
        totals_data = getattr(totals_response, "data", None)
        if totals_data is None:
            raise RuntimeError("Supabase attendance totals RPC returned no result; apply Migration 009.")
        if isinstance(totals_data, dict):
            totals_data = [totals_data]
        totals_by_subject = {}
        for total in totals_data:
            if not isinstance(total, dict) or not {"subject_id", "total_held", "attended"}.issubset(total):
                raise RuntimeError("Supabase attendance totals RPC returned an incompatible result; check Migration 009.")
            totals_by_subject[str(total["subject_id"])] = total

        selected_ids = {str(row.get("subject_id")) for row in enrolled_rows}
        raw_subjects = [subjects_by_id[sid] for sid in selected_ids if sid in subjects_by_id]
        selected_minor = (profile.get("selected_minor_stream") or "").strip()
        has_specific_minor = any(bool(row.get("minor_stream")) for row in raw_subjects) if selected_minor else False
        subjects = []
        for subject in raw_subjects:
            if (has_specific_minor and str(subject.get("subject_name") or "").lower().startswith(
                    "multidisciplinary minor -") and not subject.get("minor_stream")):
                continue
            subject["academic_class_id"] = class_id
            subject["is_compulsory"] = bool(subject.get("is_compulsory", True))
            subject["needs_admin_verification"] = bool(subject.get("needs_admin_verification", False))
            total = totals_by_subject.get(str(subject.get("id")), {})
            held = int(total.get("total_held") or 0)
            attended = int(total.get("attended") or 0)
            pct = round(attended / held * 100.0, 1) if held else None
            subject.update({
                "total_held": held, "attended": attended, "percentage": pct,
                "attendance_status": "No Records" if pct is None else ("Safe" if pct >= 75.0 else "Warning"),
            })
            match = next((row for row in enrolled_rows
                          if str(row.get("subject_id")) == str(subject.get("id"))), None)
            subject["enrollment_id"] = match.get("id") if match else None
            subject["approval_status"] = match.get("approval_status") if match else "APPROVED"
            subjects.append(subject)
        return sorted(subjects, key=lambda row: (
            not row.get("is_compulsory", True), str(row.get("subject_name") or "").lower()
        ))

    prof = get_student_profile(student_id)
    stu_sec = str(prof.get("section") or "A").upper()
    cur_class_id = prof.get("academic_class_id")
    sel_minor = (prof.get("selected_minor_stream") or "").strip() or None

    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT ss.id as enrollment_id, ss.academic_class_id, ss.approval_status,
           sub.id, COALESCE(sub.subject_code, sub.code) as subject_code,
           COALESCE(sub.subject_name, sub.name) as subject_name,
           COALESCE(sub.subject_type, 'Theory') as subject_type,
           COALESCE(sub.subject_category, 'Compulsory') as subject_category,
           COALESCE(sub.is_compulsory, 1) as is_compulsory,
           sub.minor_stream, sub.credits,
           COALESCE(sub.curriculum_version, 'IIITNR-BTech-v1') as curriculum_version,
           COALESCE(sub.needs_admin_verification, 0) as needs_admin_verification,
           COALESCE(sub.location, sub.room, '') as location,
           ac.academic_year, ac.branch, ac.semester
    FROM student_subjects ss
    JOIN subjects sub ON ss.subject_id = sub.id
    JOIN academic_classes ac ON ss.academic_class_id = ac.id
    WHERE ss.student_id = ? AND ss.approval_status = 'APPROVED' AND COALESCE(sub.is_active, 1) = 1
    """
    params: List[Any] = [student_id]
    if cur_class_id:
        sql += " AND ss.academic_class_id = ?"
        params.append(cur_class_id)
    sql += " ORDER BY COALESCE(sub.is_compulsory, 1) DESC, COALESCE(sub.subject_name, sub.name) ASC"
    cur.execute(sql, tuple(params))
    raw_subjects = [dict(r) for r in cur.fetchall()]

    # If the student has selected a specific minor stream course in this class, suppress generic "Multidisciplinary Minor - *" placeholder unless it has records
    has_specific_minor = any(bool(s.get("minor_stream")) for s in raw_subjects) if sel_minor else False
    subjects = []
    for sub in raw_subjects:
        sname = sub.get("subject_name") or ""
        if has_specific_minor and sname.lower().startswith("multidisciplinary minor -") and not sub.get("minor_stream"):
            continue
        sub["is_compulsory"] = bool(sub.get("is_compulsory", 1))
        sub["needs_admin_verification"] = bool(sub.get("needs_admin_verification", 0))
        subjects.append(sub)

    for sub in subjects:
        # Count actual sessions held for this subject + student's class & section
        cur.execute("""
        SELECT id FROM sessions
        WHERE subject_id = ?
          AND (academic_class_id = ? OR academic_class_id IS NULL)
          AND (section IS NULL OR section = '' OR upper(section) = ?)
          AND status IN ('active', 'completed', 'expired')
        """, (sub["id"], sub["academic_class_id"], stu_sec))
        held_sessions = {r["id"] for r in cur.fetchall()}

        # Include attendance_records for this student & subject
        cur.execute("""
        SELECT session_id, upper(attendance_status) as att_stat
        FROM attendance_records
        WHERE student_id = ? AND subject_id = ?
        """, (student_id, sub["id"]))
        rec_rows = cur.fetchall()
        attended_sessions = set()
        for rr in rec_rows:
            held_sessions.add(rr["session_id"])
            if rr["att_stat"] in ("PRESENT", "LATE"):
                attended_sessions.add(rr["session_id"])

        # Include legacy `attendance` table rows (avoiding double counting any session_id already in attendance_records)
        cur.execute("""
        SELECT COALESCE(session_id, id) as sess_key, upper(COALESCE(status, '')) as att_stat
        FROM attendance
        WHERE student_id = ? AND subject_id = ?
        """, (student_id, sub["id"]))
        for lr in cur.fetchall():
            sk = lr["sess_key"]
            held_sessions.add(sk)
            if lr["att_stat"] in ("PRESENT", "LATE"):
                attended_sessions.add(sk)

        total_held = len(held_sessions)
        attended = len(attended_sessions)
        pct = round((attended / total_held) * 100.0, 1) if total_held > 0 else None
        sub["total_held"] = total_held
        sub["attended"] = attended
        sub["percentage"] = pct
        if total_held == 0 or pct is None:
            sub["attendance_status"] = "No Records"
        elif pct >= 75.0:
            sub["attendance_status"] = "Safe"
        else:
            sub["attendance_status"] = "Warning"

    conn.close()
    return subjects


def submit_subject_request(
    student_id: str,
    suggested_subject_name: str,
    suggested_subject_code: str,
    subject_type: str,
    branch: str,
    academic_year: str,
    semester: str,
    section: Optional[str] = None,
    additional_information: str = "",
) -> Tuple[bool, Optional[str], str]:
    """
    Submits a missing subject suggestion as PENDING for Admin verification.
    Never adds directly to official subjects or allows attendance before Admin approval.
    """
    name_clean = (suggested_subject_name or "").strip()
    if len(name_clean) < 2:
        return False, None, "Subject name is required (at least 2 characters)."
    if academic_year not in ACADEMIC_YEARS:
        return False, None, f"Invalid academic year '{academic_year}'."
    sem_clean = str(semester).strip()
    if sem_clean not in YEAR_TO_SEMESTERS[academic_year]:
        return False, None, f"Semester '{sem_clean}' does not belong to {academic_year}."
    br_clean = normalize_branch(branch)
    stype_clean = subject_type if subject_type in SUBJECT_TYPES else "Theory"
    code_clean = (suggested_subject_code or "").strip().upper() or None
    sec_clean = normalize_section(section)

    if is_supabase_active():
        try:
            client = _get_authenticated_subject_client()
            existing_requests = client.table("subject_requests").select(
                "id,suggested_subject_name"
            ).eq("student_id", student_id).eq("branch", br_clean).eq(
                "academic_year", academic_year
            ).eq("semester", sem_clean).eq("status", "PENDING").execute()
            pending_rows = getattr(existing_requests, "data", None) or []
            if any(str(row.get("suggested_subject_name") or "").strip().lower() == name_clean.lower()
                   for row in pending_rows):
                return False, None, "You already have a PENDING request for this subject in your class."

            class_subjects = supabase_subject_catalogue.list_for_class(
                client, academic_year, br_clean, sem_clean,
                active_only=True, include_minor_courses=True,
            )
            existing_subject = next((row for row in class_subjects
                                     if str(row.get("subject_name") or row.get("name") or "").strip().lower()
                                     == name_clean.lower()), None)
            if existing_subject:
                code = existing_subject.get("subject_code") or existing_subject.get("code") or "TBD"
                title = existing_subject.get("subject_name") or existing_subject.get("name") or name_clean
                return False, None, (
                    f"'{code} — {title}' is already available in the official catalogue for this class. "
                    "You can select it directly!"
                )

            result = client.table("subject_requests").insert({
                "student_id": student_id,
                "suggested_subject_name": name_clean,
                "suggested_subject_code": code_clean,
                "branch": br_clean,
                "academic_year": academic_year,
                "semester": sem_clean,
                "section": sec_clean,
                "subject_type": stype_clean,
                "additional_information": (additional_information or "").strip(),
                "status": "PENDING",
            }).select("id").execute()
            inserted = getattr(result, "data", None) or []
            if isinstance(inserted, dict):
                inserted = [inserted]
            if not inserted or not inserted[0].get("id"):
                return False, None, "Supabase did not confirm that the subject request was saved."
            return True, str(inserted[0]["id"]), "Your subject suggestion has been submitted for Admin verification."
        except Exception as exc:
            if "23505" in str(getattr(exc, "code", "")) or "23505" in str(exc):
                return False, None, "You already have a PENDING request for this subject in your class."
            return False, None, f"Could not submit subject request to Supabase: {exc}"

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT id FROM students WHERE id = ?", (student_id,))
    if not cur.fetchone():
        conn.close()
        return False, None, "Authenticated student profile not found."

    # Prevent duplicate pending suggestion by same student for same subject & class
    cur.execute("""
    SELECT id FROM subject_requests
    WHERE student_id = ? AND lower(suggested_subject_name) = ? AND branch = ? AND academic_year = ? AND semester = ? AND status = 'PENDING'
    """, (student_id, name_clean.lower(), br_clean, academic_year, sem_clean))
    if cur.fetchone():
        conn.close()
        return False, None, "You already have a PENDING request for this subject in your class."

    # Check if an identical active official subject already exists in that exact class
    cur.execute("""
    SELECT COALESCE(s.subject_code, s.code) as code, COALESCE(s.subject_name, s.name) as name
    FROM subjects s
    JOIN academic_classes ac ON s.academic_class_id = ac.id
    WHERE ac.academic_year = ? AND ac.branch = ? AND ac.semester = ? AND COALESCE(s.is_active, 1) = 1
      AND lower(COALESCE(s.subject_name, s.name)) = ?
    """, (academic_year, br_clean, sem_clean, name_clean.lower()))
    existing = cur.fetchone()
    if existing:
        conn.close()
        return False, None, f"'{existing['code']} — {existing['name']}' is already available in the official catalogue for this class. You can select it directly!"

    req_id = f"sreq_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    cur.execute("""
    INSERT INTO subject_requests (
        id, student_id, suggested_subject_name, suggested_subject_code,
        branch, academic_year, semester, section, subject_type,
        additional_information, status, approved_subject_id, rejection_reason,
        reviewed_by, reviewed_at, created_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', NULL, NULL, NULL, NULL, ?)
    """, (
        req_id, student_id, name_clean, code_clean,
        br_clean, academic_year, sem_clean, sec_clean, stype_clean,
        (additional_information or "").strip(), now_iso,
    ))
    conn.commit()
    conn.close()
    return True, req_id, "Your subject suggestion has been submitted for Admin verification."


def get_student_subject_requests(student_id: str) -> List[Dict[str, Any]]:
    if is_supabase_active():
        client = _get_authenticated_subject_client()
        response = client.table("subject_requests").select(
            "*,approved_subject:subjects(subject_code,subject_name,code,name)"
        ).eq("student_id", student_id).order("created_at", desc=True).execute()
        rows = getattr(response, "data", None) or []
        normalized = []
        for item in rows:
            row = dict(item)
            approved = row.get("approved_subject") or {}
            if isinstance(approved, list):
                approved = approved[0] if approved else {}
            row["approved_subject_code"] = approved.get("subject_code") or approved.get("code")
            row["approved_subject_name"] = approved.get("subject_name") or approved.get("name")
            normalized.append(row)
        return normalized

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT sr.*, COALESCE(s.subject_code, s.code) as approved_subject_code,
           COALESCE(s.subject_name, s.name) as approved_subject_name
    FROM subject_requests sr
    LEFT JOIN subjects s ON sr.approved_subject_id = s.id
    WHERE sr.student_id = ?
    ORDER BY sr.created_at DESC
    """, (student_id,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def admin_get_subject_requests(
    status_filter: Optional[str] = None,
    branch: Optional[str] = None,
    academic_year: Optional[str] = None,
    semester: Optional[str] = None,
) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT sr.*,
           COALESCE(st.full_name, st.name) as student_name,
           COALESCE(st.roll_number, st.roll_no, '') as roll_number,
           COALESCE(sub.subject_code, sub.code) as approved_subject_code,
           COALESCE(sub.subject_name, sub.name) as approved_subject_name
    FROM subject_requests sr
    JOIN students st ON sr.student_id = st.id
    LEFT JOIN subjects sub ON sr.approved_subject_id = sub.id
    WHERE 1=1
    """
    params: List[Any] = []
    if status_filter and status_filter != "All":
        sql += " AND sr.status = ?"
        params.append(status_filter.upper())
    if branch and branch != "All":
        sql += " AND sr.branch = ?"
        params.append(normalize_branch(branch))
    if academic_year and academic_year != "All":
        sql += " AND sr.academic_year = ?"
        params.append(academic_year)
    if semester and semester != "All":
        sql += " AND sr.semester = ?"
        params.append(str(semester).strip())

    sql += " ORDER BY CASE sr.status WHEN 'PENDING' THEN 0 WHEN 'APPROVED' THEN 1 ELSE 2 END, sr.created_at DESC"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def admin_approve_request_as_new_subject(
    actor_role: str,
    request_id: str,
    subject_code: str = "",
    subject_name: Optional[str] = None,
    subject_type: Optional[str] = None,
    location: str = "Room 101",
    reviewer_email: str = "admin@university.edu",
) -> Tuple[bool, Optional[str], str]:
    """
    Transactional Admin Action A:
      Creates a new official active subject in `subjects`, links it to the student
      in `student_subjects`, and marks the `subject_requests` row APPROVED.
    """
    if actor_role != "admin":
        return False, None, "Security Violation: Only administrators can approve subject requests."

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        cur.execute("SELECT * FROM subject_requests WHERE id = ?", (request_id,))
        req = cur.fetchone()
        if not req:
            conn.rollback()
            conn.close()
            return False, None, "Subject request not found."
        if req["status"] != "PENDING":
            conn.rollback()
            conn.close()
            return False, None, f"Request has already been reviewed ({req['status']})."

        yr = req["academic_year"]
        br = normalize_branch(req["branch"])
        sem = str(req["semester"]).strip()
        final_name = (subject_name or req["suggested_subject_name"]).strip()
        final_type = subject_type if subject_type in SUBJECT_TYPES else (req["subject_type"] if req["subject_type"] in SUBJECT_TYPES else "Theory")
        loc_clean = (location or "").strip() or "Room 101"

        # Ensure academic class row exists atomically
        cur.execute("SELECT id FROM academic_classes WHERE academic_year = ? AND branch = ? AND semester = ?", (yr, br, sem))
        cls_row = cur.fetchone()
        now_iso = datetime.now(timezone.utc).isoformat()
        if cls_row:
            cid = cls_row["id"]
        else:
            cid = f"cls_{uuid.uuid4().hex[:8]}"
            cur.execute("INSERT INTO academic_classes (id, academic_year, branch, semester, section, created_at) VALUES (?, ?, ?, ?, NULL, ?)", (cid, yr, br, sem, now_iso))

        # Validate or auto-generate unique subject code
        raw_code = (subject_code or req["suggested_subject_code"] or "").strip().upper()
        if raw_code:
            cur.execute("SELECT id FROM subjects WHERE academic_class_id = ? AND lower(COALESCE(subject_code, code)) = ?", (cid, raw_code.lower()))
            if cur.fetchone():
                conn.rollback()
                conn.close()
                return False, None, f"Subject code '{raw_code}' already exists in {yr} {br} Sem {sem}. Match it with the existing subject or choose a new code."
            final_code = raw_code
        else:
            final_code = _auto_generate_subject_code(cur, br, sem, final_name)

        new_sub_id = f"sub_{uuid.uuid4().hex[:8]}"
        cur.execute("""
        INSERT INTO subjects (
            id, code, name, faculty_id, faculty_name, department, room, total_held,
            subject_code, subject_name, academic_class_id, branch, academic_year, semester,
            subject_type, location, is_active, created_at
        ) VALUES (?, ?, ?, '', '', ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """, (
            new_sub_id, final_code, final_name, br, loc_clean,
            final_code, final_name, cid, br, yr, sem, final_type, loc_clean, now_iso,
        ))

        cur.execute("""
        INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
        VALUES (?, ?, ?, ?, 'APPROVED', ?)
        """, (f"ss_{uuid.uuid4().hex[:10]}", req["student_id"], new_sub_id, cid, now_iso))

        cur.execute("""
        UPDATE subject_requests
        SET status = 'APPROVED', approved_subject_id = ?, reviewed_by = ?, reviewed_at = ?
        WHERE id = ?
        """, (new_sub_id, reviewer_email, now_iso, request_id))

        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        return False, None, f"Transaction failed: {str(e)}"

    conn.close()
    return True, new_sub_id, f"Approved as new official subject '{final_code} — {final_name}' and linked to student."


def admin_match_request_to_existing_subject(
    actor_role: str,
    request_id: str,
    existing_subject_id: str,
    reviewer_email: str = "admin@university.edu",
) -> Tuple[bool, str]:
    """
    Transactional Admin Action B:
      Links an existing official subject to the student's `student_subjects`
      without creating duplicates, and marks the request APPROVED.
    """
    if actor_role != "admin":
        return False, "Security Violation: Only administrators can review subject requests."

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("BEGIN IMMEDIATE")
        cur.execute("SELECT * FROM subject_requests WHERE id = ?", (request_id,))
        req = cur.fetchone()
        if not req or req["status"] != "PENDING":
            conn.rollback()
            conn.close()
            return False, "Pending subject request not found."

        cur.execute("SELECT id, academic_class_id, COALESCE(subject_code, code) as code, COALESCE(subject_name, name) as name, COALESCE(is_active, 1) as is_active FROM subjects WHERE id = ?", (existing_subject_id,))
        sub = cur.fetchone()
        if not sub or not bool(sub["is_active"]):
            conn.rollback()
            conn.close()
            return False, "Selected official subject does not exist or is inactive."

        cur.execute(
            "SELECT id FROM academic_classes WHERE academic_year = ? AND branch = ? AND semester = ?",
            (req["academic_year"], normalize_branch(req["branch"]), str(req["semester"]).strip()),
        )
        req_class = cur.fetchone()
        if not req_class or str(req_class["id"]) != str(sub["academic_class_id"]):
            conn.rollback()
            conn.close()
            return False, "That official subject belongs to a different year, branch, or semester than this request."

        now_iso = datetime.now(timezone.utc).isoformat()
        cur.execute("""
        INSERT OR IGNORE INTO student_subjects (id, student_id, subject_id, academic_class_id, approval_status, created_at)
        VALUES (?, ?, ?, ?, 'APPROVED', ?)
        """, (f"ss_{uuid.uuid4().hex[:10]}", req["student_id"], existing_subject_id, sub["academic_class_id"], now_iso))

        cur.execute("""
        UPDATE subject_requests
        SET status = 'APPROVED', approved_subject_id = ?, reviewed_by = ?, reviewed_at = ?
        WHERE id = ?
        """, (existing_subject_id, reviewer_email, now_iso, request_id))
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.close()
        return False, f"Transaction failed: {str(e)}"

    conn.close()
    return True, f"Matched request to '{sub['code']} — {sub['name']}' and enrolled student."


def admin_reject_subject_request(
    actor_role: str,
    request_id: str,
    rejection_reason: str,
    reviewer_email: str = "admin@university.edu",
) -> Tuple[bool, str]:
    """Admin Action C: Rejects suggestion with a visible reason."""
    if actor_role != "admin":
        return False, "Security Violation: Only administrators can reject subject requests."
    reason_clean = (rejection_reason or "").strip()
    if len(reason_clean) < 3:
        return False, "Please provide a clear rejection reason for the student."

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    UPDATE subject_requests
    SET status = 'REJECTED', rejection_reason = ?, reviewed_by = ?, reviewed_at = ?
    WHERE id = ? AND status = 'PENDING'
    """, (reason_clean, reviewer_email, datetime.now(timezone.utc).isoformat(), request_id))
    affected = cur.rowcount
    conn.commit()
    conn.close()
    return (affected > 0), ("Request rejected with feedback." if affected else "Pending request not found.")


# ---------------- FACULTY REGISTRATION & MULTIPLE TEACHING ASSIGNMENTS ----------------

def validate_faculty_registration(
    full_name: str,
    email: str,
    employee_id: str,
    phone: str,
    department: str,
    password: str,
    confirm_password: str,
) -> Tuple[bool, str]:
    if not full_name or len(full_name.strip()) < 2:
        return False, "Please enter your Full Name (at least 2 characters)."
    if not email or not EMAIL_REGEX.match(email.strip()):
        return False, "Please enter a valid Faculty Email address."
    if not employee_id or len(employee_id.strip()) < 3:
        return False, "Please enter a valid Employee ID (at least 3 characters)."
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10 or len(digits) > 15:
        return False, "Please enter a valid Phone Number (10 to 15 digits)."
    if not department or not department.strip():
        return False, "Please select your Department."
    if not password or len(password) < 6:
        return False, "Password must be at least 6 characters long."
    if not (any(c.isalpha() for c in password) and any(c.isdigit() for c in password)):
        return False, "Password must include at least one letter and one number."
    if password != confirm_password:
        return False, "Password and Confirm Password do not match."
    return True, "Faculty details valid."


def validate_teaching_assignment(assignment: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Validates one teaching assignment:
      - Academic Year in ACADEMIC_YEARS
      - Semester valid for Academic Year
      - Branch normalized
      - Subject exists in DB AND belongs to exact (Year, Branch, Semester)
      - Optional Section normalized to None (NULL) when blank / All Sections
    """
    yr = str(assignment.get("academic_year") or "").strip()
    br = normalize_branch(assignment.get("branch"))
    sem = str(assignment.get("semester") or "").strip()
    subject_id = str(assignment.get("subject_id") or "").strip()
    sec_norm = normalize_section(assignment.get("section"))  # None if blank -> NULL in DB

    if yr not in ACADEMIC_YEARS:
        return False, None, f"Invalid Academic Year: '{yr}'."
    if sem not in YEAR_TO_SEMESTERS[yr]:
        return False, None, f"Semester '{sem}' does not belong to {yr}."
    if not subject_id:
        return False, None, "Please select a Subject for every assignment."

    if is_supabase_active():
        # Faculty submit these assignments before their Auth session exists.
        # Validate through the public, read-only Supabase catalogue policy;
        # never accept a local SQLite copy as evidence of a remote subject.
        try:
            client = _get_subject_catalogue_read_client()
            class_response = (
                client.table("academic_classes").select("id")
                .eq("academic_year", yr).eq("branch", br).eq("semester", sem)
                .execute()
            )
            class_rows = getattr(class_response, "data", None) or []
            if isinstance(class_rows, dict):
                class_rows = [class_rows]
            if len(class_rows) != 1 or not class_rows[0].get("id"):
                return False, None, f"Academic class '{yr} {br} Sem {sem}' was not found in the Supabase catalog."
            class_id = str(class_rows[0]["id"])

            remote_subjects = supabase_subject_catalogue.list_for_class(
                client, yr, br, sem, active_only=True, include_minor_courses=True,
            )
        except Exception as exc:
            return False, None, f"Could not validate the assignment against Supabase: {exc}"

        srow = next((row for row in remote_subjects if str(row.get("id")) == subject_id), None)
        if not srow:
            return False, None, f"Selected subject '{subject_id}' is not active in the Supabase catalog for this class."
        if str(srow.get("academic_class_id") or "") != class_id:
            return False, None, (
                f"Invalid subject/class combination: '{srow.get('subject_name') or srow.get('name') or subject_id}' "
                "does not belong to the selected Supabase academic class."
            )

        normalized = {
            "academic_year": yr,
            "branch": br,
            "semester": sem,
            "academic_class_id": class_id,
            "subject_id": str(srow["id"]),
            "subject_code": srow.get("subject_code") or srow.get("code"),
            "subject_name": srow.get("subject_name") or srow.get("name"),
            "section": sec_norm,
        }
        return True, normalized, "Valid teaching assignment."

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT s.id, COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           s.academic_class_id, ac.academic_year, ac.branch, ac.semester
    FROM subjects s
    JOIN academic_classes ac ON s.academic_class_id = ac.id
    WHERE s.id = ?
    """, (subject_id,))
    srow = cur.fetchone()
    conn.close()

    if not srow:
        return False, None, f"Selected subject '{subject_id}' does not exist in the academic catalog."

    if srow["academic_year"] != yr or srow["branch"] != br or srow["semester"] != sem:
        return False, None, (
            f"Invalid subject/class combination: '{srow['subject_name']}' belongs to "
            f"{srow['academic_year']} {srow['branch']} Sem {srow['semester']}, not {yr} {br} Sem {sem}."
        )

    normalized = {
        "academic_year": yr,
        "branch": br,
        "semester": sem,
        "academic_class_id": srow["academic_class_id"],
        "subject_id": srow["id"],
        "subject_code": srow["subject_code"],
        "subject_name": srow["subject_name"],
        "section": sec_norm,  # None -> NULL in DB
    }
    return True, normalized, "Valid teaching assignment."


def register_faculty_with_assignments(
    full_name: str,
    email: str,
    employee_id: str,
    phone: str,
    department: str,
    password: str,
    confirm_password: str,
    assignments: List[Dict[str, Any]],
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Registers a faculty member with PENDING approval status and saves all validated
    teaching assignments (also PENDING). Section may be None (NULL = All Sections).
    Prevents duplicate faculty email/employee_id and duplicate teaching assignments.
    """
    ok_p, p_msg = validate_faculty_registration(
        full_name, email, employee_id, phone, department, password, confirm_password
    )
    if not ok_p:
        return False, None, p_msg

    if not assignments or len(assignments) == 0:
        return False, None, "Please add at least one Teaching Assignment before submitting registration."

    validated_assigns = []
    seen_keys = set()
    for idx, raw_a in enumerate(assignments, start=1):
        ok_a, norm_a, a_msg = validate_teaching_assignment(raw_a)
        if not ok_a:
            return False, None, f"Assignment #{idx}: {a_msg}"
        dedup_key = (norm_a["subject_id"], norm_a["academic_class_id"], norm_a["section"] or "__ALL__")
        if dedup_key in seen_keys:
            sec_disp = format_section_label(norm_a["section"])
            return False, None, (
                f"Duplicate assignment detected: {norm_a['subject_name']} "
                f"({norm_a['academic_year']} {norm_a['branch']} Sem {norm_a['semester']} — {sec_disp})."
            )
        seen_keys.add(dedup_key)
        validated_assigns.append(norm_a)

    name_clean = full_name.strip()
    email_clean = email.strip().lower()
    emp_clean = employee_id.strip().upper()
    phone_clean = phone.strip()
    dept_clean = department.strip()

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT id FROM users WHERE lower(email) = ?", (email_clean,))
    if cur.fetchone():
        conn.close()
        return False, None, "An account with this Faculty Email already exists."

    cur.execute("SELECT id FROM faculty WHERE lower(email) = ?", (email_clean,))
    if cur.fetchone():
        conn.close()
        return False, None, "A faculty profile with this Email already exists."

    cur.execute("SELECT id FROM faculty WHERE lower(employee_id) = ?", (emp_clean.lower(),))
    if cur.fetchone():
        conn.close()
        return False, None, f"Employee ID '{emp_clean}' is already registered. Employee IDs must be unique."

    pwd_hash = crypto_service.hash_password(password)
    now_iso = datetime.now(timezone.utc).isoformat()

    if is_supabase_active():
        conn.close()
        ok_sb, sb_fac, sb_msg = supabase_auth_service.register_faculty_supabase(
            full_name=name_clean,
            email=email_clean,
            employee_id=emp_clean,
            phone=phone_clean,
            department=dept_clean,
            password=password,
            assignments=validated_assigns,
        )
        if not ok_sb or not sb_fac:
            return False, None, sb_msg

        saved_assigns = sb_fac.get("saved_assignments") or []
        if not saved_assigns:
            saved_assigns = [
                {**a, "id": f"fs_{uuid.uuid4().hex[:10]}", "faculty_id": sb_fac["id"], "approval_status": "APPROVED"}
                for a in validated_assigns
            ]
        _upsert_local_faculty_cache({**sb_fac, "assignments": saved_assigns})
        sb_fac.pop("saved_assignments", None)
        return True, sb_fac, sb_msg

    faculty_id = f"fac_{uuid.uuid4().hex[:10]}"
    auth_user_id = faculty_id

    try:
        cur.execute("""
        INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
        VALUES (?, ?, ?, ?, 'faculty', ?, ?, ?)
        """, (faculty_id, name_clean, email_clean, pwd_hash, dept_clean, emp_clean, now_iso))

        cur.execute("""
        INSERT INTO faculty (
            id, auth_user_id, full_name, employee_id, email, phone, department, approval_status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
        """, (faculty_id, auth_user_id, name_clean, emp_clean, email_clean, phone_clean, dept_clean, now_iso))

        for a in validated_assigns:
            cur.execute("""
            INSERT INTO faculty_subjects (
                id, faculty_id, subject_id, academic_class_id, section, approval_status, created_at
            ) VALUES (?, ?, ?, ?, ?, 'PENDING', ?)
            """, (
                f"fs_{uuid.uuid4().hex[:10]}",
                faculty_id,
                a["subject_id"],
                a["academic_class_id"],
                a["section"],  # None -> SQL NULL
                now_iso,
            ))

        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        conn.close()
        return False, None, f"Faculty registration error: {str(e)}"

    conn.close()
    return True, {
        "id": faculty_id,
        "auth_user_id": auth_user_id,
        "name": name_clean,
        "full_name": name_clean,
        "employee_id": emp_clean,
        "email": email_clean,
        "phone": phone_clean,
        "department": dept_clean,
        "role": "faculty",
        "approval_status": "PENDING",
        "assignments_count": len(validated_assigns),
    }, "Faculty registration submitted! Account and assignments are PENDING administrator approval."


def register_user(name: str, email: str, password: str, role: str, department: str, roll_no: str = None) -> tuple:
    """Quick registration compatibility helper (faculty created as PENDING)."""
    if role == "faculty":
        emp_id = roll_no or f"EMP{random.randint(1000, 9999)}"
        subjects = get_subjects_for_class("1st Year", "CSE", "2")
        default_assigns = []
        if subjects:
            default_assigns = [{
                "academic_year": "1st Year",
                "branch": "CSE",
                "semester": "2",
                "subject_id": subjects[0]["id"],
                "section": None,
            }]
        return register_faculty_with_assignments(
            full_name=name,
            email=email,
            employee_id=emp_id,
            phone="9876543210",
            department=department,
            password=password if len(password) >= 6 and any(c.isdigit() for c in password) and any(c.isalpha() for c in password) else password + "1a",
            confirm_password=password if len(password) >= 6 and any(c.isdigit() for c in password) and any(c.isalpha() for c in password) else password + "1a",
            assignments=default_assigns,
        )

    conn = get_db_connection()
    cur = conn.cursor()
    email_clean = email.strip().lower()
    if not EMAIL_REGEX.match(email_clean):
        conn.close()
        return False, None, "Please enter a valid email address."
    cur.execute("SELECT id FROM users WHERE lower(email) = ?", (email_clean,))
    if cur.fetchone():
        conn.close()
        return False, None, "An account with this email address already exists."

    user_id = f"stu_{uuid.uuid4().hex[:8]}"
    roll_no = roll_no or f"2026CS{random.randint(100, 999)}"
    pwd_hash = crypto_service.hash_password(password)
    now_iso = datetime.now(timezone.utc).isoformat()
    _, cid, _ = get_or_create_academic_class("3rd Year", "CSE", "5")
    cur.execute("""
    INSERT INTO users (id, name, email, password_hash, role, department, roll_no, created_at)
    VALUES (?, ?, ?, ?, 'student', ?, ?, ?)
    """, (user_id, name.strip(), email_clean, pwd_hash, department, roll_no, now_iso))
    cur.execute("""
    INSERT INTO students (
        id, name, roll_no, email, overall_pct, auth_user_id, full_name, roll_number, department, branch, academic_year, semester, section, curriculum_version, created_at
    ) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 'CSE', '3rd Year', '5', 'A', ?, ?)
    """, (user_id, name.strip(), roll_no, email_clean, user_id, name.strip(), roll_no, department, curriculum_data.CURRICULUM_VERSION, now_iso))
    cur.execute("INSERT INTO student_enrollments (id, student_id, academic_class_id, section, created_at) VALUES (?, ?, ?, 'A', ?)",
                (f"enr_{uuid.uuid4().hex[:8]}", user_id, cid, now_iso))
    conn.commit()
    conn.close()
    sync_student_curriculum_subjects(user_id)
    return True, {"id": user_id, "name": name.strip(), "email": email_clean, "role": "student", "department": department, "roll_no": roll_no}, "Account created successfully!"


def authenticate_user(email: str, password: str) -> tuple:
    """
    Authenticates student, faculty, or admin.
    When Supabase is active, calls `sign_in_with_password` (never creating accounts)
    and hydrates the persisted profile from Supabase PostgreSQL into the session.
    """
    email_clean = (email or "").strip().lower()
    if not email_clean or not password:
        return False, None, "Please enter your email address and password."

    if is_supabase_active():
        demo_admin = supabase_auth_service.authenticate_demo_admin_password(email_clean, password)
        if demo_admin is not None:
            return True, demo_admin, "Demo Admin authenticated."

        ok_sb, sb_user, sb_msg, failure_kind = supabase_auth_service.authenticate_with_supabase(email_clean, password)
        if ok_sb and sb_user:
            role = sb_user.get("role")
            if role == "student":
                # Sync uses the authenticated database RPC. Restore the token
                # from the successful sign-in response before making that call.
                if sb_user.get("supa_access_token"):
                    st.session_state["supa_access_token"] = sb_user["supa_access_token"]
                if sb_user.get("supa_refresh_token"):
                    st.session_state["supa_refresh_token"] = sb_user["supa_refresh_token"]
                restore_supabase_session(st.session_state)
                _upsert_local_student_cache(sb_user)
                sync_student_curriculum_subjects(sb_user["id"])
                local_prof = get_student_profile(sb_user["id"])
                sb_user["academic_class_id"] = local_prof.get("academic_class_id") or sb_user.get("academic_class_id")
                sb_user["face_enrolled"] = bool(sb_user.get("face_enrolled") or local_prof.get("face_enrolled"))
            elif role == "faculty":
                _upsert_local_faculty_cache(sb_user)
            return True, sb_user, sb_msg

        # Report connection, unconfirmed email, or missing-profile failures directly
        if failure_kind in ("CONNECTION_ERROR", "EMAIL_NOT_CONFIRMED", "MISSING_PROFILE", "AUTH_ERROR"):
            return False, None, sb_msg

        if email_clean == "admin@university.edu":
            return False, None, (
                "Demo Admin key was not accepted. In Streamlit Cloud, set "
                "ATTENDEASE_DEMO_ADMIN_KEY to the exact private key you entered, then provision its "
                "SHA-256 digest using SETUP.md. Otherwise, sign in with the Supabase Auth Admin credentials."
            )

        # Only built-in seeded demo accounts may fall back to local PBKDF2 when Supabase doesn't store demos
        if email_clean not in _DEMO_SEED_EMAILS:
            return False, None, "Invalid email or password. Please verify your credentials."

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT * FROM users WHERE lower(email) = ?", (email_clean,))
    row = cur.fetchone()

    if not row or not crypto_service.verify_password(password, row["password_hash"]):
        conn.close()
        return False, None, "Invalid email or password. Please verify your credentials."

    user_data = dict(row)
    user_data.pop("password_hash", None)

    if user_data.get("role") == "student":
        conn.close()
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
        SELECT s.*, se.academic_class_id
        FROM students s
        LEFT JOIN student_enrollments se ON s.id = se.student_id
        WHERE s.id = ? OR lower(s.email) = ?
        """, (user_data["id"], email_clean))
        srow = cur.fetchone()
        if not srow:
            conn.close()
            return False, None, "Student profile was not found. Please complete registration or contact Administrator."
        sd = dict(srow)
        conn.close()
        sync_student_curriculum_subjects(sd["id"])
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
        SELECT s.*, se.academic_class_id
        FROM students s
        LEFT JOIN student_enrollments se ON s.id = se.student_id
        WHERE s.id = ?
        """, (sd["id"],))
        srow = cur.fetchone() or srow
        sd = dict(srow)
        user_data["id"] = sd["id"]
        user_data["roll_no"] = sd.get("roll_number") or sd.get("roll_no") or ""
        user_data["roll_number"] = user_data["roll_no"]
        user_data["branch"] = sd.get("branch", "CSE")
        user_data["academic_year"] = sd.get("academic_year", "3rd Year")
        user_data["semester"] = sd.get("semester", "5")
        user_data["section"] = sd.get("section", "A")
        user_data["academic_class_id"] = sd.get("academic_class_id")
        user_data["phone"] = sd.get("phone", "")
        user_data["curriculum_version"] = sd.get("curriculum_version") or curriculum_data.CURRICULUM_VERSION
        user_data["selected_minor_stream"] = sd.get("selected_minor_stream")
        cur.execute("SELECT consent_status FROM face_profiles WHERE student_id = ? AND consent_status = 'granted'", (user_data["id"],))
        user_data["face_enrolled"] = cur.fetchone() is not None

    elif user_data.get("role") == "faculty":
        cur.execute("SELECT * FROM faculty WHERE id = ? OR lower(email) = ?", (user_data["id"], email_clean))
        frow = cur.fetchone()
        if not frow:
            conn.close()
            return False, None, "Faculty profile was not found. Please complete faculty registration or contact Administrator."
        fd = dict(frow)
        user_data["id"] = fd["id"]
        user_data["employee_id"] = fd.get("employee_id", "")
        user_data["approval_status"] = fd.get("approval_status", "PENDING")
        user_data["phone"] = fd.get("phone", "")
        user_data["department"] = fd.get("department", user_data.get("department", "CSE"))

    conn.close()
    return True, user_data, f"Welcome back, {user_data['name']}!"


# ---------------- ADMIN APPROVAL SYSTEM (ROLE-GUARDED) ----------------

def get_all_faculty_with_assignments(status_filter: Optional[str] = None) -> List[Dict[str, Any]]:
    if is_supabase_active():
        try:
            remote_facs = supabase_auth_service.fetch_all_faculty_directory_supabase(
                getattr(st, "session_state", None),
                is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
            )
            if remote_facs is None:
                st.error("Supabase is enabled, but the faculty directory could not be confirmed. Check the Admin Supabase session and connection.")
                return []
            for rf in remote_facs:
                _upsert_local_faculty_cache(rf)
            # Supabase is authoritative while enabled. Never show stale SQLite
            # rows as if they were the current remote faculty directory.
            return [
                dict(remote)
                for remote in remote_facs
                if not status_filter
                or str(remote.get("approval_status", "")).upper() == status_filter.upper()
            ]
        except Exception as exc:
            st.error(f"Could not load faculty from Supabase: {exc}")
            return []
    conn = get_db_connection()
    cur = conn.cursor()
    if status_filter:
        cur.execute("SELECT * FROM faculty WHERE approval_status = ? ORDER BY created_at DESC", (status_filter.upper(),))
    else:
        cur.execute("SELECT * FROM faculty ORDER BY CASE approval_status WHEN 'PENDING' THEN 0 WHEN 'APPROVED' THEN 1 ELSE 2 END, created_at DESC")
    fac_list = [dict(r) for r in cur.fetchall()]

    for f in fac_list:
        cur.execute("""
        SELECT fs.id, fs.faculty_id, fs.subject_id, fs.academic_class_id, fs.section, fs.approval_status, fs.created_at,
               COALESCE(s.subject_code, s.code) as subject_code,
               COALESCE(s.subject_name, s.name) as subject_name,
               ac.academic_year, ac.branch, ac.semester
        FROM faculty_subjects fs
        JOIN subjects s ON fs.subject_id = s.id
        JOIN academic_classes ac ON fs.academic_class_id = ac.id
        WHERE fs.faculty_id = ?
        ORDER BY ac.academic_year, ac.branch, ac.semester
        """, (f["id"],))
        f["assignments"] = [dict(a) for a in cur.fetchall()]
    conn.close()
    return fac_list


def admin_set_faculty_status(
    actor_role: str,
    faculty_id: str,
    new_status: str
) -> Tuple[bool, str]:

    if actor_role != "admin":
        return False, "Only an administrator can approve or reject faculty accounts."

    status_up = new_status.strip().upper()

    if status_up not in ("APPROVED", "REJECTED", "PENDING"):
        return False, "Invalid approval status."

    if is_supabase_active():
        try:
            synced = supabase_auth_service.sync_admin_faculty_status_supabase(
                getattr(st, "session_state", None),
                faculty_id,
                status_up,
                is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
            )

            if synced is not True:
                return False, (
                    "Supabase approval update failed. Check admin permissions "
                    "and faculty record ID."
                )

        except Exception as exc:
            return False, f"Supabase approval failed: {exc}"

    conn = get_db_connection()

    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE faculty SET approval_status = ? WHERE id = ?",
            (status_up, faculty_id),
        )

        affected = cur.rowcount

        if not affected and not is_supabase_active():
            conn.rollback()
            return False, "Faculty account not found."

        conn.commit()

    finally:
        conn.close()

    return True, f"Faculty account marked as {status_up}."


def admin_set_assignment_status(actor_role: str, assignment_id: str, new_status: str) -> Tuple[bool, str]:
    """Server-side guarded: only Admin may approve or reject teaching assignments."""
    if actor_role != "admin":
        return False, "Security Violation: Only an administrator can approve or reject teaching assignments."
    status_up = new_status.strip().upper()
    if status_up not in ("APPROVED", "REJECTED", "PENDING"):
        return False, "Invalid approval status."

    if is_supabase_active():
        try:
            synced = supabase_auth_service.sync_admin_assignment_status_supabase(
                getattr(st, "session_state", None),
                assignment_id,
                status_up,
                is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
            )
            if synced is not True:
                return False, "Supabase did not confirm the assignment status update."
        except Exception as exc:
            return False, f"Supabase assignment approval failed: {exc}"

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE faculty_subjects SET approval_status = ? WHERE id = ?", (status_up, assignment_id))
    affected = cur.rowcount
    conn.commit()
    conn.close()
    if not affected and not is_supabase_active():
        return False, "Teaching assignment not found."
    return True, f"Assignment marked as {status_up}."


def admin_edit_assignment(
    actor_role: str,
    assignment_id: str,
    academic_year: str,
    branch: str,
    semester: str,
    subject_id: str,
    section: Optional[str],
) -> Tuple[bool, str]:
    """Allows Admin to correct a requested teaching assignment before/after approval."""
    if actor_role != "admin":
        return False, "Security Violation: Only an administrator can edit teaching assignments."

    ok_a, norm_a, a_msg = validate_teaching_assignment({
        "academic_year": academic_year,
        "branch": branch,
        "semester": semester,
        "subject_id": subject_id,
        "section": section,
    })
    if not ok_a:
        return False, a_msg

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT faculty_id FROM faculty_subjects WHERE id = ?", (assignment_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return False, "Assignment not found."

    try:
        cur.execute("""
        UPDATE faculty_subjects
        SET subject_id = ?, academic_class_id = ?, section = ?
        WHERE id = ?
        """, (norm_a["subject_id"], norm_a["academic_class_id"], norm_a["section"], assignment_id))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        conn.close()
        return False, "Duplicate assignment exists for this faculty, subject, class, and section."
    conn.close()
    return True, "Teaching assignment updated."


# ---------------- FACULTY DASHBOARD & SECTION-BASED ELIGIBILITY ----------------

def get_faculty_profile(faculty_id: str) -> Dict[str, Any]:
    if is_supabase_active():
        try:
            remote_profile = supabase_auth_service.get_authenticated_faculty_profile_supabase(
                getattr(st, "session_state", None),
                faculty_id,
                is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
            )
            if remote_profile:
                return remote_profile
            return {
                "id": faculty_id,
                "found": False,
                "full_name": "Faculty",
                "approval_status": "PENDING",
                "error": "No matching faculty profile was returned by Supabase.",
            }
        except Exception as exc:
            return {
                "id": faculty_id,
                "found": False,
                "full_name": "Faculty",
                "approval_status": "PENDING",
                "error": str(exc),
            }

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM faculty WHERE id = ?", (faculty_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        d = dict(row)
        d["found"] = True
        return d
    return {"id": faculty_id, "found": False, "full_name": "Faculty", "approval_status": "PENDING"}


def student_enrolled_in_official_subject(student_id: str, subject_id: str, academic_class_id: Optional[str] = None) -> bool:
    """True only when the student has an APPROVED link to an active official subject."""
    if not student_id or not subject_id:
        return False
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT 1
    FROM student_subjects ss
    JOIN subjects sub ON sub.id = ss.subject_id
    WHERE ss.student_id = ? AND ss.subject_id = ?
      AND ss.approval_status = 'APPROVED'
      AND COALESCE(sub.is_active, 1) = 1
    """
    params: List[Any] = [student_id, subject_id]
    if academic_class_id:
        sql += " AND ss.academic_class_id = ?"
        params.append(academic_class_id)
    cur.execute(sql, tuple(params))
    found = cur.fetchone() is not None
    conn.close()
    return found


def get_eligible_students_for_assignment(
    academic_class_id: str,
    section: Optional[str] = None,
    subject_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Fetches strictly eligible students for an assignment:
      - If `section` is specified (non-null): ONLY students enrolled in `academic_class_id` with matching `section`.
      - If `section` is NULL (`None`): ALL students enrolled across any section of that exact `academic_class_id`.
      - If `subject_id` is provided: ONLY students with an APPROVED `student_subjects` row for that official subject.
      - Never includes students from other branches, academic years, or semesters.
    """
    sec_norm = normalize_section(section)
    conn = get_db_connection()
    cur = conn.cursor()
    subject_join = ""
    params: List[Any] = []
    if subject_id:
        subject_join = """
        JOIN student_subjects ss
          ON ss.student_id = s.id
         AND ss.subject_id = ?
         AND ss.academic_class_id = se.academic_class_id
         AND ss.approval_status = 'APPROVED'
        JOIN subjects subj ON subj.id = ss.subject_id AND COALESCE(subj.is_active, 1) = 1
        """
        params.append(subject_id)
    if sec_norm is not None:
        cur.execute(f"""
        SELECT s.id, COALESCE(s.full_name, s.name) as name,
               COALESCE(s.roll_number, s.roll_no) as roll_no,
               s.email, s.branch, s.academic_year, s.semester, se.section, s.overall_pct,
               CASE WHEN fp.consent_status = 'granted' THEN 1 ELSE 0 END as face_enrolled
        FROM student_enrollments se
        JOIN students s ON se.student_id = s.id
        {subject_join}
        LEFT JOIN face_profiles fp ON s.id = fp.student_id
        WHERE se.academic_class_id = ? AND upper(se.section) = upper(?)
        ORDER BY roll_no ASC
        """, tuple(params + [academic_class_id, sec_norm]))
    else:
        cur.execute(f"""
        SELECT s.id, COALESCE(s.full_name, s.name) as name,
               COALESCE(s.roll_number, s.roll_no) as roll_no,
               s.email, s.branch, s.academic_year, s.semester, se.section, s.overall_pct,
               CASE WHEN fp.consent_status = 'granted' THEN 1 ELSE 0 END as face_enrolled
        FROM student_enrollments se
        JOIN students s ON se.student_id = s.id
        {subject_join}
        LEFT JOIN face_profiles fp ON s.id = fp.student_id
        WHERE se.academic_class_id = ?
        ORDER BY se.section ASC, roll_no ASC
        """, tuple(params + [academic_class_id]))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def _supabase_attendance_unavailable_message() -> str:
    return (
        "Supabase attendance is unavailable: atomic attendance persistence and a trusted, "
        "server-verifiable face-proof operation are not configured. No SQLite write was made."
    )


def get_faculty_assignments(faculty_id: str, approved_only: bool = True) -> List[Dict[str, Any]]:
    """
    Returns teaching assignments for a faculty member.
    When `approved_only=True`, returns ONLY APPROVED assignments (and only if faculty is APPROVED).
    """
    fprof = get_faculty_profile(faculty_id)
    if approved_only and fprof.get("approval_status") != "APPROVED":
        return []

    if is_supabase_active():
        # The authenticated profile RPC is authoritative in Supabase mode.
        # SQLite is only a cache and may be stale when Admin reviews
        # assignments on another Streamlit instance.
        remote_assignments = fprof.get("assignments") or []
        rows = []
        for assignment in remote_assignments:
            row = dict(assignment)
            if approved_only and str(row.get("approval_status") or "").upper() != "APPROVED":
                continue
            row.setdefault("subject_code", row.get("code"))
            row.setdefault("subject_name", row.get("name") or "Unknown subject")
            row.setdefault("section_label", format_section_label(row.get("section")))
            # Keep the existing roster count display; it does not decide
            # assignment visibility or approval state.
            local_class_id = row.get("academic_class_id")
            if row.get("academic_year") and row.get("branch") and row.get("semester"):
                ok_class, resolved_class_id, _ = get_or_create_academic_class(
                    row["academic_year"], row["branch"], str(row["semester"])
                )
                if ok_class and resolved_class_id:
                    local_class_id = resolved_class_id
            row.setdefault("eligible_student_count", len(get_eligible_students_for_assignment(
                local_class_id, row.get("section"), row.get("subject_id")
            )))
            rows.append(row)
        return rows

    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT fs.id, fs.faculty_id, fs.subject_id, fs.academic_class_id, fs.section, fs.approval_status, fs.created_at,
           COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           s.room, ac.academic_year, ac.branch, ac.semester
    FROM faculty_subjects fs
    JOIN subjects s ON fs.subject_id = s.id
    JOIN academic_classes ac ON fs.academic_class_id = ac.id
    WHERE fs.faculty_id = ?
    """
    params = [faculty_id]
    if approved_only:
        sql += " AND fs.approval_status = 'APPROVED'"
    sql += " ORDER BY ac.academic_year, ac.branch, ac.semester, COALESCE(s.subject_name, s.name)"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    for r in rows:
        eligible = get_eligible_students_for_assignment(r["academic_class_id"], r["section"], r["subject_id"])
        r["eligible_student_count"] = len(eligible)
        r["section_label"] = format_section_label(r["section"])
    return rows


def start_assignment_attendance_session(
    faculty_id: str,
    assignment_id: str,
    topic: str = "",
    duration_minutes: int = 15,
    qr_interval_seconds: int = 10,
) -> Tuple[bool, Optional[Dict[str, Any]], List[Dict[str, Any]], str]:
    """
    Starts an attendance session for a specific approved teaching assignment.
    Enforces:
      1. Faculty approval_status == 'APPROVED'
      2. Assignment belongs to faculty_id and approval_status == 'APPROVED'
      3. Loads exact eligible students (specific section vs NULL all sections of that class)
      4. Generates dynamic 10s QR session bound to academic_class_id & section
    """
    if is_supabase_active():
        return False, None, [], _supabase_attendance_unavailable_message()

    fprof = get_faculty_profile(faculty_id)
    if fprof.get("approval_status") != "APPROVED":
        return False, None, [], f"Faculty account status is '{fprof.get('approval_status', 'PENDING')}'. Admin approval is required before starting attendance."

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT fs.*, COALESCE(s.subject_code, s.code) as subject_code,
           COALESCE(s.subject_name, s.name) as subject_name,
           COALESCE(s.is_active, 1) as is_active,
           ac.academic_year, ac.branch, ac.semester
    FROM faculty_subjects fs
    JOIN subjects s ON fs.subject_id = s.id
    JOIN academic_classes ac ON fs.academic_class_id = ac.id
    WHERE fs.id = ? AND fs.faculty_id = ?
    """, (assignment_id, faculty_id))
    arow = cur.fetchone()
    conn.close()

    if not arow:
        return False, None, [], "Teaching assignment not found for this faculty account."
    if arow["approval_status"] != "APPROVED":
        return False, None, [], f"Teaching assignment is '{arow['approval_status']}'. Only APPROVED assignments can start attendance."
    if not bool(arow["is_active"]):
        return False, None, [], "This official subject is inactive. Ask an administrator to activate it before starting attendance."

    eligible = get_eligible_students_for_assignment(arow["academic_class_id"], arow["section"], arow["subject_id"])
    sess = create_faculty_session(
        faculty_id=faculty_id,
        faculty_name=fprof.get("full_name", "Faculty"),
        subject_id=arow["subject_id"],
        topic=topic.strip() or f"{arow['subject_name']} ({arow['academic_year']} {arow['branch']} Sem {arow['semester']})",
        duration_minutes=duration_minutes,
        allowed_methods=["Academic Wi-Fi + 10s Dynamic QR + Live Face Scan"],
        class_section=format_section_label(arow["section"]),
        qr_interval_seconds=qr_interval_seconds,
        academic_class_id=arow["academic_class_id"],
        section=arow["section"],
        faculty_subject_id=assignment_id,
    )
    sess["academic_year"] = arow["academic_year"]
    sess["branch"] = arow["branch"]
    sess["semester"] = arow["semester"]
    sess["subject_code"] = arow["subject_code"]
    return True, sess, eligible, "Attendance session started!"


def get_session_attendance_breakdown(session_id: str) -> Dict[str, Any]:
    """
    Returns eligible students, verified/present students, pending/absent students,
    and live count (e.g. 42/65 students) for a given session.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
    srow = cur.fetchone()
    conn.close()

    if not srow:
        return {"eligible_students": [], "present_students": [], "pending_students": [], "present_count": 0, "eligible_count": 0, "attendance_pct": 0.0}

    sd = dict(srow)
    class_id = sd.get("academic_class_id")
    sec = sd.get("section")
    eligible = get_eligible_students_for_assignment(class_id, sec, sd.get("subject_id")) if class_id else get_all_enrolled_students()

    roster = get_session_roster(session_id)
    present_by_id = {
        r["student_id"]: r for r in roster
        if str(r.get("status", "")).lower() in ("present", "late")
    }

    present_students = []
    pending_students = []
    for stu in eligible:
        if stu["id"] in present_by_id:
            merged = dict(stu)
            rec = present_by_id[stu["id"]]
            merged["marked_at"] = rec.get("marked_at")
            merged["verification_status"] = rec.get("verification_status", "VERIFIED")
            merged["confidence_score"] = rec.get("confidence_score")
            merged["liveness_score"] = rec.get("liveness_score")
            merged["network_ip"] = rec.get("network_ip")
            present_students.append(merged)
        else:
            pending_students.append(stu)

    eligible_cnt = len(eligible)
    present_cnt = len(present_students)
    pct = round((present_cnt / eligible_cnt * 100.0), 1) if eligible_cnt > 0 else 0.0
    return {
        "eligible_students": eligible,
        "present_students": present_students,
        "pending_students": pending_students,
        "present_count": present_cnt,
        "eligible_count": eligible_cnt,
        "attendance_pct": pct,
    }


# ---------------- BIOMETRIC ENROLLMENT & MANAGEMENT ----------------

def enroll_student_face(
    student_id: str,
    template_embedding: np.ndarray,
    sample_count: int = 3,
    consent_granted: bool = False,
    model_version: str = face_service.MODEL_VERSION,
) -> Tuple[bool, str]:
    if consent_granted is not True:
        return False, "Explicit biometric consent is required before enrolling facial data."
    if template_embedding is None:
        return False, "Valid face template embedding is required."

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, email FROM students WHERE id = ?", (student_id,))
    stu_row = cur.fetchone()
    conn.close()
    if not stu_row:
        return False, "Student profile not found."

    stu_email = str(stu_row["email"] or "").strip().lower()
    encrypted_blob = crypto_service.encrypt_embedding(template_embedding)

    # When Supabase is active for non-demo accounts, confirm remote sync BEFORE modifying local face_profiles
    if is_supabase_active() and stu_email not in _DEMO_SEED_EMAILS:
        sess_state = getattr(st, "session_state", None)
        ok_sb, sb_msg = supabase_auth_service.sync_face_profile_supabase(
            sess_state,
            encrypted_blob,
            model_version,
            int(sample_count),
            consent_granted=True,
            is_default_db=(DB_PATH == _DEFAULT_DB_PATH),
        )
        if ok_sb is not True:
            return False, (
                f"Face enrollment was NOT completed because Supabase cloud synchronization failed ({sb_msg}). "
                "Existing biometric data was left unchanged. Please try again."
            )

    now_iso = datetime.now(timezone.utc).isoformat()
    fp_id = f"fp_{uuid.uuid4().hex[:10]}"

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
        INSERT INTO face_profiles (
            id, student_id, face_embedding, model_version, sample_count,
            enrolled_at, consent_status, consent_timestamp, deletion_requested_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'granted', ?, NULL)
        ON CONFLICT(student_id) DO UPDATE SET
            face_embedding = excluded.face_embedding,
            model_version = excluded.model_version,
            sample_count = excluded.sample_count,
            enrolled_at = excluded.enrolled_at,
            consent_status = 'granted',
            consent_timestamp = excluded.consent_timestamp,
            deletion_requested_at = NULL
        """, (fp_id, student_id, encrypted_blob, model_version, int(sample_count), now_iso, now_iso))
        conn.commit()
    finally:
        conn.close()
    return True, "Face Registration Successful!"


def get_face_enrollment_status(student_id: str) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT model_version, sample_count, enrolled_at, consent_status, consent_timestamp, deletion_requested_at
    FROM face_profiles WHERE student_id = ?
    """, (student_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        d = dict(row)
        d["enrolled"] = (d.get("consent_status") == "granted")
        return d

    # If restarted/fresh container cleared local SQLite, check authenticated Supabase profile RPC
    try:
        sess_state = getattr(st, "session_state", None)
        if sess_state and str(sess_state.get("user_id") or "") == str(student_id):
            remote = supabase_auth_service.get_face_status_supabase(
                sess_state, is_default_db=(DB_PATH == _DEFAULT_DB_PATH)
            )
            if remote:
                return remote
    except Exception:
        pass
    return {"enrolled": False, "consent_status": "not_enrolled", "model_version": None, "sample_count": 0, "enrolled_at": None, "deletion_requested_at": None}


def delete_student_biometric_data(student_id: str) -> Tuple[bool, str]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT email FROM students WHERE id = ?", (student_id,))
    stu_row = cur.fetchone()
    stu_email = str(stu_row["email"] or "").strip().lower() if stu_row else ""
    cur.execute("SELECT id, consent_status FROM face_profiles WHERE student_id = ?", (student_id,))
    local_fp = cur.fetchone()
    has_local = local_fp is not None
    now_iso = datetime.now(timezone.utc).isoformat()

    if has_local:
        # Immediately revoke local consent & purge local embedding regardless of remote network state
        cur.execute("""
        UPDATE face_profiles SET face_embedding = '', consent_status = 'deletion_requested', deletion_requested_at = ?
        WHERE student_id = ?
        """, (now_iso, student_id))
        cur.execute("UPDATE students SET photo_path = NULL WHERE id = ?", (student_id,))
        conn.commit()
    conn.close()

    if is_supabase_active() and stu_email not in _DEMO_SEED_EMAILS:
        sess_state = getattr(st, "session_state", None)
        remote_status = supabase_auth_service.get_face_status_supabase(
            sess_state, is_default_db=(DB_PATH == _DEFAULT_DB_PATH)
        )
        remote_enrolled = bool(remote_status and remote_status.get("enrolled"))

        if not has_local and not remote_enrolled and (remote_status is not None and remote_status.get("consent_status") == "not_enrolled"):
            return False, "No biometric profile exists to delete."

        ok_remote, rem_msg = supabase_auth_service.delete_face_profile_supabase(
            sess_state, is_default_db=(DB_PATH == _DEFAULT_DB_PATH)
        )
        # If local row did not exist (fresh restart) and remote delete failed while remote still existed,
        # record a local revocation tombstone so face verification cannot reuse any stale remote template.
        if not has_local and ok_remote is not True and stu_row:
            conn_t = get_db_connection()
            try:
                conn_t.execute("""
                INSERT OR IGNORE INTO face_profiles (
                    id, student_id, face_embedding, model_version, sample_count,
                    enrolled_at, consent_status, consent_timestamp, deletion_requested_at
                ) VALUES (?, ?, '', ?, 0, ?, 'deletion_requested', ?, ?)
                """, (f"fp_{uuid.uuid4().hex[:10]}", student_id, face_service.MODEL_VERSION, now_iso, now_iso, now_iso))
                conn_t.commit()
            finally:
                conn_t.close()

        if ok_remote is not True:
            return False, (
                "Local biometric consent has been immediately revoked, but permanent remote deletion "
                f"in Supabase could not be confirmed ({rem_msg}). Please sign in and retry deletion."
            )
        return True, "Your biometric face template has been permanently purged and consent revoked."

    if not has_local:
        return False, "No biometric profile exists to delete."
    return True, "Your biometric face template has been permanently purged and consent revoked."


def _get_decrypted_embedding_server_only(student_id: str) -> Tuple[Optional[np.ndarray], str]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT face_embedding, consent_status FROM face_profiles WHERE student_id = ?", (student_id,))
    row = cur.fetchone()
    conn.close()

    # Never fall back to Supabase if consent was explicitly revoked or deletion was requested
    if row is not None:
        if row["consent_status"] != "granted" or not row["face_embedding"]:
            return None, "Face biometric profile not enrolled or consent revoked. Please complete Face Enrollment."
        enc_blob = row["face_embedding"]
    else:
        enc_blob = None
        try:
            sess_state = getattr(st, "session_state", None)
            if sess_state and str(sess_state.get("user_id") or "") == str(student_id):
                enc_blob = supabase_auth_service.get_own_encrypted_face_embedding_supabase(
                    sess_state, is_default_db=(DB_PATH == _DEFAULT_DB_PATH)
                )
        except Exception:
            enc_blob = None

    if not enc_blob:
        return None, "Face biometric profile not enrolled or consent revoked. Please complete Face Enrollment."
    vec = crypto_service.decrypt_embedding(enc_blob)
    if vec is None:
        return None, "Stored biometric template could not be decrypted. Please re-enroll your face."
    return vec, "OK"


# ---------------- CAMPUS NETWORK CONFIGURATION ----------------

def get_network_config() -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM network_config WHERE id = 1")
    row = cur.fetchone()
    conn.close()
    if row:
        d = dict(row)
        d["enforce_campus_network"] = bool(d.get("enforce_campus_network", 1))
        return d
    return {"id": 1, "campus_name": "University Academic Wi-Fi", "allowed_cidrs": network_service.DEFAULT_ALLOWED_CIDRS, "allowed_gateways": network_service.DEFAULT_ALLOWED_GATEWAYS, "enforce_campus_network": True}


def update_network_config(
    campus_name: str,
    allowed_cidrs: str,
    allowed_gateways: str,
    enforce_campus_network: bool,
    updated_by: str = "admin",
    actor_role: str = "unauthorized",
) -> Tuple[bool, str]:
    if actor_role != "admin":
        return False, "Unauthorized: Only administrators can update campus network policies."
    parsed = network_service.parse_cidr_list(allowed_cidrs)
    if enforce_campus_network and not parsed:
        return False, "Please provide at least one valid CIDR subnet."
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        now_iso = datetime.now(timezone.utc).isoformat()
        cur.execute("""
        INSERT INTO network_config (id, campus_name, allowed_cidrs, allowed_gateways, enforce_campus_network, updated_by, updated_at)
        VALUES (1, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            campus_name = excluded.campus_name,
            allowed_cidrs = excluded.allowed_cidrs,
            allowed_gateways = excluded.allowed_gateways,
            enforce_campus_network = excluded.enforce_campus_network,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at
        """, (campus_name.strip() or "University Academic Wi-Fi", allowed_cidrs.strip(), allowed_gateways.strip(), 1 if enforce_campus_network else 0, updated_by, now_iso))
        conn.commit()
    finally:
        conn.close()
    return True, "Authorized campus network policy updated."


def verify_student_network(client_ip: Optional[str] = None, gateway_hint: Optional[str] = None) -> Dict[str, Any]:
    return network_service.verify_campus_network(get_network_config(), client_ip=client_ip, gateway_hint=gateway_hint)


# ---------------- PROFILE & COURSE QUERIES ----------------

def get_all_enrolled_students() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT s.*, se.academic_class_id, fp.consent_status as face_consent_status
    FROM students s
    LEFT JOIN student_enrollments se ON s.id = se.student_id
    LEFT JOIN face_profiles fp ON s.id = fp.student_id
    ORDER BY COALESCE(s.full_name, s.name) ASC
    """)
    rows = []
    for r in cur.fetchall():
        d = dict(r)
        d["name"] = d.get("full_name") or d.get("name") or "Student"
        d["roll_no"] = d.get("roll_number") or d.get("roll_no") or ""
        d["face_enrolled"] = d.get("face_consent_status") == "granted"
        rows.append(d)
    conn.close()
    return rows


def get_student_profile(student_id: str) -> Dict[str, Any]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT s.*, se.academic_class_id, se.section as enrolled_section
    FROM students s
    LEFT JOIN student_enrollments se ON s.id = se.student_id
    WHERE s.id = ?
    """, (student_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        d = dict(row)
        d["found"] = True
        d["name"] = d.get("full_name") or d.get("name") or "Student"
        d["roll_no"] = d.get("roll_number") or d.get("roll_no") or ""
        d["section"] = d.get("enrolled_section") or d.get("section") or "A"
        fp = get_face_enrollment_status(student_id)
        d["face_enrolled"] = fp["enrolled"]
        d["face_status"] = fp
        return d
    return {
        "id": student_id, "found": False, "name": "Student", "roll_no": "", "email": "",
        "overall_pct": None, "branch": None, "academic_year": None, "semester": None,
        "section": None, "academic_class_id": None, "face_enrolled": False,
        "face_status": {"enrolled": False, "consent_status": "not_enrolled"},
    }


def get_student_class_subjects(student_id: str) -> List[Dict[str, Any]]:
    """Returns only the student's approved official subject enrollments, with real attendance stats."""
    return get_student_enrolled_subjects_with_stats(student_id)


def get_faculty_subjects(faculty_id: str):
    """Returns approved subjects for faculty or all subjects when 'all'."""
    conn = get_db_connection()
    cur = conn.cursor()
    if faculty_id == "all":
        cur.execute("SELECT * FROM subjects")
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    conn.close()
    assigns = get_faculty_assignments(faculty_id, approved_only=True)
    if assigns:
        return [{"id": a["subject_id"], "code": a["subject_code"], "name": a["subject_name"], **a} for a in assigns]
    return []


def init_demo_store():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM subjects")
    st.session_state["demo_subjects"] = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT id, name, roll_no, email, overall_pct, department, branch, academic_year, semester, section FROM students")
    st.session_state["demo_students"] = [dict(r) for r in cur.fetchall()]
    conn.close()


init_demo_store()


# ---------------- SESSION MANAGEMENT ----------------

def create_faculty_session(
    faculty_id: str,
    faculty_name: str,
    subject_id: str,
    topic: str,
    duration_minutes: int,
    allowed_methods: list,
    classroom_lat: float = 23.0225,
    classroom_lon: float = 72.5714,
    geofence_radius: int = 50,
    class_section: str = "All Sections",
    qr_interval_seconds: int = 10,
    academic_class_id: Optional[str] = None,
    section: Optional[str] = None,
    faculty_subject_id: Optional[str] = None,
) -> Dict[str, Any]:
    if is_supabase_active():
        raise RuntimeError(_supabase_attendance_unavailable_message())

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT COALESCE(subject_name, name) as sname, academic_class_id FROM subjects WHERE id = ?", (subject_id,))
    sub_row = cur.fetchone()
    subject_name = sub_row["sname"] if sub_row else "Class Session"
    resolved_cid = academic_class_id or (sub_row["academic_class_id"] if sub_row else None)
    sec_norm = normalize_section(section) if section is not None else normalize_section(class_section)
    sec_label = format_section_label(sec_norm)

    passcode = str(random.randint(1000, 9999))
    session_id = f"sess_{uuid.uuid4().hex[:8]}"
    now_dt = datetime.now(timezone.utc)
    created_at = now_dt.isoformat()
    expiry_time = (now_dt + timedelta(minutes=int(duration_minutes))).isoformat()
    token_hash = qr_service.compute_session_token_hash(session_id, faculty_id, created_at)
    methods_json = json.dumps(allowed_methods)

    cur.execute("""
    INSERT INTO sessions (
        id, subject_id, subject_name, faculty_id, faculty_name, topic,
        passcode, status, allowed_methods, duration_minutes,
        classroom_lat, classroom_lon, geofence_radius, created_at, ended_at,
        class_section, session_token_hash, expiry_time, qr_interval_seconds,
        academic_class_id, section, faculty_subject_id
    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)
    """, (
        session_id, subject_id, subject_name, faculty_id, faculty_name, topic,
        passcode, methods_json, int(duration_minutes), classroom_lat, classroom_lon,
        geofence_radius, created_at, sec_label, token_hash, expiry_time, int(qr_interval_seconds),
        resolved_cid, sec_norm, faculty_subject_id,
    ))

    cur.execute("""
    INSERT INTO attendance_sessions (
        id, faculty_id, subject_id, subject_name, faculty_name, class_section, topic,
        session_token_hash, qr_interval_seconds, start_time, expiry_time, status,
        academic_class_id, section, faculty_subject_id
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
    """, (
        session_id, faculty_id, subject_id, subject_name, faculty_name, sec_label,
        topic, token_hash, int(qr_interval_seconds), created_at, expiry_time,
        resolved_cid, sec_norm, faculty_subject_id,
    ))
    conn.commit()
    conn.close()

    return {
        "id": session_id,
        "subject_id": subject_id,
        "subject_name": subject_name,
        "faculty_id": faculty_id,
        "faculty_name": faculty_name,
        "academic_class_id": resolved_cid,
        "section": sec_norm,
        "class_section": sec_label,
        "faculty_subject_id": faculty_subject_id,
        "topic": topic,
        "passcode": passcode,
        "session_token_hash": token_hash,
        "qr_interval_seconds": int(qr_interval_seconds),
        "status": "active",
        "allowed_methods": allowed_methods,
        "created_at": created_at,
        "start_time": created_at,
        "expiry_time": expiry_time,
        "duration_minutes": int(duration_minutes),
    }


def end_faculty_session(
    session_id: str,
    actor_faculty_id: Optional[str] = None,
    actor_role: str = "unauthorized",
) -> bool:
    """Ends an active attendance session. Only an admin or the owning faculty member may end a session."""
    if is_supabase_active():
        return False
    if not session_id:
        return False
    role_clean = (actor_role or "").strip().lower()
    if role_clean not in ("admin", "faculty"):
        return False
    if role_clean == "faculty" and not (actor_faculty_id and str(actor_faculty_id).strip()):
        return False

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT faculty_id FROM sessions WHERE id = ?", (session_id,))
        row = cur.fetchone()
        if not row:
            return False
        if role_clean == "faculty" and str(row["faculty_id"]) != str(actor_faculty_id).strip():
            return False

        ended_at = datetime.now(timezone.utc).isoformat()
        cur.execute("UPDATE sessions SET status = 'completed', ended_at = ? WHERE id = ?", (ended_at, session_id))
        affected = cur.rowcount
        cur.execute("UPDATE attendance_sessions SET status = 'completed' WHERE id = ?", (session_id,))
        conn.commit()
        return affected > 0
    finally:
        conn.close()


def _hydrate_session_row(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    if isinstance(d.get("allowed_methods"), str):
        try:
            d["allowed_methods"] = json.loads(d["allowed_methods"])
        except Exception:
            d["allowed_methods"] = ["Academic Wi-Fi + 10s Dynamic QR + Live Face Scan"]
    return d


def get_active_sessions(student_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Returns active non-expired sessions. If student_id is provided, filters to sessions
    matching the student's academic class and section (or All Sections).
    """
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT s.*, ac.academic_year, ac.branch, ac.semester
    FROM sessions s
    LEFT JOIN academic_classes ac ON s.academic_class_id = ac.id
    WHERE s.status = 'active'
    ORDER BY s.rowid DESC
    """)
    rows = []
    now_dt = datetime.now(timezone.utc)
    stu_prof = get_student_profile(student_id) if student_id else None

    for r in cur.fetchall():
        d = _hydrate_session_row(r)
        exp_str = d.get("expiry_time")
        if exp_str:
            try:
                exp_dt = datetime.fromisoformat(str(exp_str).replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if now_dt > exp_dt:
                    cur.execute("UPDATE sessions SET status = 'expired' WHERE id = ?", (d["id"],))
                    cur.execute("UPDATE attendance_sessions SET status = 'expired' WHERE id = ?", (d["id"],))
                    conn.commit()
                    continue
            except Exception:
                pass

        if stu_prof is not None and d.get("academic_class_id"):
            if str(stu_prof.get("academic_class_id")) != str(d.get("academic_class_id")):
                continue
            if d.get("section") is not None and str(d["section"]).strip() != "":
                if str(stu_prof.get("section", "")).upper() != str(d["section"]).upper():
                    continue
        if stu_prof is not None and d.get("subject_id"):
            cur.execute("""
            SELECT 1 FROM student_subjects ss
            JOIN subjects sub ON sub.id = ss.subject_id
            WHERE ss.student_id = ? AND ss.subject_id = ?
              AND ss.approval_status = 'APPROVED'
              AND COALESCE(sub.is_active, 1) = 1
              AND (? IS NULL OR ss.academic_class_id = ?)
            """, (student_id, d["subject_id"], d.get("academic_class_id"), d.get("academic_class_id")))
            if not cur.fetchone():
                continue
        rows.append(d)
    conn.close()
    return rows


def get_all_sessions(faculty_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    if faculty_id:
        cur.execute("""
        SELECT s.*, ac.academic_year, ac.branch, ac.semester
        FROM sessions s
        LEFT JOIN academic_classes ac ON s.academic_class_id = ac.id
        WHERE s.faculty_id = ?
        ORDER BY s.rowid DESC
        """, (faculty_id,))
    else:
        cur.execute("""
        SELECT s.*, ac.academic_year, ac.branch, ac.semester
        FROM sessions s
        LEFT JOIN academic_classes ac ON s.academic_class_id = ac.id
        ORDER BY s.rowid DESC
        """)
    rows = [_hydrate_session_row(r) for r in cur.fetchall()]
    conn.close()
    return rows


def reset_or_launch_demo_session():
    ok, _, _, _ = start_assignment_attendance_session("fac_01", "fs_demo_2", topic="Cloud Infrastructure Demo", duration_minutes=60)
    if not ok:
        create_faculty_session("fac_01", "Dr. Marcus Vance", "sub_cs301", "Demo Lecture", 60, ["Academic Wi-Fi + 10s Dynamic QR + Live Face Scan"])


# ---------------- STUDENT ATTENDANCE VERIFICATION ----------------

_REVOKED_STAGE2_ATTEMPTS = set()
_CONSUMED_STAGE2_ATTEMPTS = set()


def _check_student_session_eligibility_and_replay(
    student_id: str,
    sess_id: str,
    sess_data: Optional[Dict[str, Any]],
    scanned_data: str,
) -> Tuple[bool, str]:
    """Verifies official subject enrollment, non-duplicate attendance, and QR token replay."""
    subject_id = (sess_data or {}).get("subject_id")
    class_id = (sess_data or {}).get("academic_class_id")
    if subject_id and not student_enrolled_in_official_subject(student_id, subject_id, class_id):
        return (
            False,
            "You are not enrolled in this official subject. Attendance is allowed only for your approved subject selections.",
        )

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM attendance_records WHERE student_id = ? AND session_id = ? AND upper(attendance_status) IN ('PRESENT', 'LATE')",
            (student_id, sess_id),
        )
        if cur.fetchone():
            return False, "Duplicate attendance blocked: You have already marked attendance for this session."

        tok_hash = qr_service.hash_qr_payload(scanned_data)
        cur.execute("SELECT id FROM qr_token_usage WHERE student_id = ? AND token_hash = ?", (student_id, tok_hash))
        if cur.fetchone():
            return False, "This QR token has already been used. Please scan a fresh code."
        return True, "OK"
    finally:
        conn.close()


def validate_student_qr_scan(
    student_id: str,
    scanned_data: str,
    now_ts: Optional[int] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], str]:
    student_prof = get_student_profile(student_id)
    active_sessions = get_active_sessions()  # pass unfiltered active so QR validation reports exact class/section error

    ok, sess_id, sess_data, msg = qr_service.validate_scanned_token(
        scanned_data=scanned_data,
        active_sessions=active_sessions,
        student_profile=student_prof,
        now_ts=now_ts,
    )
    if not ok:
        return False, sess_id, sess_data, msg

    elig_ok, elig_msg = _check_student_session_eligibility_and_replay(
        student_id=student_id,
        sess_id=sess_id,
        sess_data=sess_data,
        scanned_data=scanned_data,
    )
    if not elig_ok:
        return False, sess_id, sess_data, elig_msg

    return True, sess_id, sess_data, msg


def complete_stage2_qr_verification(
    student_id: str,
    session_id: str,
    scanned_data: str,
    now_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Validates Stage 2 QR strictly within its active 10s window and binds a server-signed
    Stage 2 verification grant to (student_id, session_id, qr_payload, attempt_id)
    so Stage 3 Face + Liveness does not reset if the 10s QR window flips.
    """
    if is_supabase_active():
        return {
            "success": False,
            "matched_session_id": None,
            "grant": None,
            "message": _supabase_attendance_unavailable_message(),
        }

    if not student_id or not session_id:
        return {"success": False, "matched_session_id": None, "grant": None, "message": "Missing student or session identity."}

    ok, matched_sid, sess_data, msg = validate_student_qr_scan(
        student_id=student_id,
        scanned_data=scanned_data,
        now_ts=now_ts,
    )
    if not ok:
        return {"success": False, "matched_session_id": matched_sid, "grant": None, "message": msg}

    if str(matched_sid) != str(session_id):
        return {
            "success": False,
            "matched_session_id": matched_sid,
            "grant": None,
            "message": "Scanned QR belongs to a different attendance session.",
        }

    grant = qr_service.issue_stage2_qr_grant(
        student_id=student_id,
        session_id=session_id,
        qr_payload=scanned_data.strip(),
        now_ts=now_ts,
    )
    return {
        "success": True,
        "matched_session_id": matched_sid,
        "session": sess_data,
        "grant": grant,
        "message": msg,
    }


def cancel_qr_verification_attempt(attempt_id: Optional[str]) -> None:
    """Revokes a Stage 2 grant attempt ID when the student cancels an attendance attempt."""
    if attempt_id and str(attempt_id).strip():
        if len(_REVOKED_STAGE2_ATTEMPTS) > 10_000:
            _REVOKED_STAGE2_ATTEMPTS.clear()
        _REVOKED_STAGE2_ATTEMPTS.add(str(attempt_id).strip())


def verify_and_mark_face_attendance(
    authenticated_student_id: str,
    submitted_student_id: str,
    session_id: str,
    qr_payload: str,
    probe_frames: Any,
    client_ip: Optional[str] = None,
    threshold: float = face_service.DEFAULT_MATCH_THRESHOLD,
    now_ts: Optional[int] = None,
    stage2_grant: Optional[str] = None,
) -> Dict[str, Any]:
    if is_supabase_active():
        return {
            "success": False,
            "error_code": "REMOTE_ATTENDANCE_UNAVAILABLE",
            "message": _supabase_attendance_unavailable_message(),
            "face_result": None,
        }

    if not authenticated_student_id or authenticated_student_id != submitted_student_id:
        return {"success": False, "error_code": "IDENTITY_MISMATCH", "message": "Security violation: You cannot submit attendance for another student's ID.", "face_result": None}

    net_res = verify_student_network(client_ip=client_ip)
    if not net_res["authorized"]:
        return {"success": False, "error_code": "UNAUTHORIZED_NETWORK", "message": net_res["message"], "network_result": net_res, "face_result": None}

    attempt_id: Optional[str] = None
    if stage2_grant:
        student_prof = get_student_profile(authenticated_student_id)
        active_sessions = get_active_sessions()
        g_ok, sess_data, attempt_id, g_msg = qr_service.verify_stage2_qr_grant(
            grant_token=stage2_grant,
            authenticated_student_id=authenticated_student_id,
            expected_session_id=session_id,
            qr_payload=qr_payload,
            active_sessions=active_sessions,
            student_profile=student_prof,
            now_ts=now_ts,
        )
        if not g_ok:
            err_code = "SESSION_ENDED" if ("inactive" in g_msg.lower() or "session window" in g_msg.lower()) else "STAGE2_GRANT_INVALID"
            return {"success": False, "error_code": err_code, "message": g_msg, "face_result": None}
        if attempt_id in _REVOKED_STAGE2_ATTEMPTS or attempt_id in _CONSUMED_STAGE2_ATTEMPTS:
            return {
                "success": False,
                "error_code": "STAGE2_GRANT_REVOKED",
                "message": "This QR verification attempt was cancelled or already used. Please scan a fresh QR code.",
                "face_result": None,
            }
        elig_ok, elig_msg = _check_student_session_eligibility_and_replay(
            student_id=authenticated_student_id,
            sess_id=session_id,
            sess_data=sess_data,
            scanned_data=qr_payload,
        )
        if not elig_ok:
            return {
                "success": False,
                "error_code": "DUPLICATE_ATTENDANCE" if "duplicate" in elig_msg.lower() else "STUDENT_NOT_ELIGIBLE",
                "message": elig_msg,
                "face_result": None,
            }
    else:
        qr_ok, matched_sid, sess_data, qr_msg = validate_student_qr_scan(
            student_id=authenticated_student_id,
            scanned_data=qr_payload,
            now_ts=now_ts,
        )
        if not qr_ok or matched_sid != session_id:
            return {
                "success": False,
                "error_code": "QR_INVALID_OR_EXPIRED" if ("expired" in qr_msg.lower() or "invalid" in qr_msg.lower() or "duplicate" in qr_msg.lower() or "used" in qr_msg.lower()) else "STUDENT_NOT_ELIGIBLE",
                "message": qr_msg if matched_sid == session_id or not qr_ok else "QR code does not belong to the selected session.",
                "face_result": None,
            }

    stored_emb, emb_msg = _get_decrypted_embedding_server_only(authenticated_student_id)
    if stored_emb is None:
        return {"success": False, "error_code": "FACE_NOT_ENROLLED", "message": emb_msg, "face_result": None}

    face_res = face_service.verify_live_face(probe_inputs=probe_frames, stored_embedding=stored_emb, threshold=threshold)
    if not face_res["matched"]:
        return {"success": False, "error_code": face_res.get("error_code") or "FACE_VERIFICATION_FAILED", "message": face_res["message"], "face_result": face_res}

    student_prof = get_student_profile(authenticated_student_id)
    student_name = student_prof.get("name", "Student")
    subject_id = sess_data.get("subject_id", "sub_gen")
    subject_name = sess_data.get("subject_name", "Class Session")
    faculty_id = sess_data.get("faculty_id", "fac_01")
    now_iso = datetime.now(timezone.utc).isoformat()
    display_ts = datetime.now().strftime("%Y-%m-%d %I:%M %p")
    sim_pct = round(face_res["similarity"] * 100.0, 1)
    method_label = f"Wi-Fi + 10s QR + SFace ({face_res['similarity']:.3f} cos / {sim_pct}%)"

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
        INSERT INTO attendance_records (
            id, student_id, student_name, session_id, subject_id, subject_name,
            faculty_id, attendance_status, verification_status, verification_method,
            confidence_score, liveness_score, network_ip, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PRESENT', 'VERIFIED', ?, ?, ?, ?, ?)
        """, (
            f"rec_{uuid.uuid4().hex[:10]}", authenticated_student_id, student_name, session_id,
            subject_id, subject_name, faculty_id, method_label, face_res["similarity"],
            face_res["liveness_score"], net_res["client_ip"], now_iso,
        ))
        cur.execute("""
        INSERT OR IGNORE INTO qr_token_usage (id, session_id, student_id, token_hash, used_at)
        VALUES (?, ?, ?, ?, ?)
        """, (f"qru_{uuid.uuid4().hex[:10]}", session_id, authenticated_student_id, qr_service.hash_qr_payload(qr_payload), now_iso))

        cur.execute("""
        INSERT INTO attendance (
            id, student_id, student_name, session_id, subject_id, subject_name,
            status, verification_method, marked_at, capture_photo_path
        ) VALUES (?, ?, ?, ?, ?, ?, 'present', ?, ?, NULL)
        """, (f"att_{uuid.uuid4().hex[:8]}", authenticated_student_id, student_name, session_id, subject_id, subject_name, method_label, display_ts))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        conn.close()
        return {"success": False, "error_code": "DUPLICATE_ATTENDANCE", "message": "Duplicate attendance blocked: You have already marked attendance for this session.", "face_result": face_res}

    conn.close()
    if attempt_id:
        if len(_CONSUMED_STAGE2_ATTEMPTS) > 10_000:
            _CONSUMED_STAGE2_ATTEMPTS.clear()
        _CONSUMED_STAGE2_ATTEMPTS.add(attempt_id)
    return {
        "success": True,
        "error_code": None,
        "message": "Attendance Marked Successfully!",
        "record": {
            "student_id": authenticated_student_id,
            "student_name": student_name,
            "session_id": session_id,
            "subject_id": subject_id,
            "subject_name": subject_name,
            "faculty_id": faculty_id,
            "attendance_status": "PRESENT",
            "verification_status": "VERIFIED",
            "timestamp": now_iso,
            "network_ip": net_res["client_ip"],
            "similarity": face_res["similarity"],
            "liveness_score": face_res["liveness_score"],
        },
        "face_result": face_res,
        "network_result": net_res,
    }


def mark_student_attendance(student_id: str, student_name: str, session_id: str, verification_method: str, confidence: float = 98.0, capture_photo_path: str = None) -> Tuple[bool, str]:
    if is_supabase_active():
        return False, _supabase_attendance_unavailable_message()

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM attendance_records WHERE student_id = ? AND session_id = ? AND upper(attendance_status) = 'PRESENT'", (student_id, session_id))
    if cur.fetchone():
        conn.close()
        return False, "You have already marked attendance for this session."
    cur.execute("SELECT subject_id, subject_name, faculty_id FROM sessions WHERE id = ?", (session_id,))
    srow = cur.fetchone()
    subject_id = srow["subject_id"] if srow else "sub_gen"
    subject_name = srow["subject_name"] if srow else "Class Session"
    faculty_id = srow["faculty_id"] if srow else "fac_01"
    now_iso = datetime.now(timezone.utc).isoformat()
    display_ts = datetime.now().strftime("%Y-%m-%d %I:%M %p")
    method_str = f"{verification_method} ({confidence:.1f}%)" if confidence else verification_method
    try:
        cur.execute("""
        INSERT INTO attendance_records (
            id, student_id, student_name, session_id, subject_id, subject_name,
            faculty_id, attendance_status, verification_status, verification_method,
            confidence_score, liveness_score, network_ip, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PRESENT', 'VERIFIED', ?, ?, 1.0, '127.0.0.1', ?)
        """, (f"rec_{uuid.uuid4().hex[:10]}", student_id, student_name, session_id, subject_id, subject_name, faculty_id, method_str, confidence / 100.0 if confidence > 1 else confidence, now_iso))
        cur.execute("""
        INSERT INTO attendance (id, student_id, student_name, session_id, subject_id, subject_name, status, verification_method, marked_at, capture_photo_path)
        VALUES (?, ?, ?, ?, ?, ?, 'present', ?, ?, ?)
        """, (f"att_{uuid.uuid4().hex[:8]}", student_id, student_name, session_id, subject_id, subject_name, method_str, display_ts, capture_photo_path))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        conn.close()
        return False, "You have already marked attendance for this session."
    conn.close()
    return True, "Attendance Marked Successfully!"


# ---------------- SAFE ALTERNATIVE VERIFICATION QUEUE ----------------

def submit_manual_verification_request(student_id: str, student_name: str, session_id: str, reason: str) -> Tuple[bool, str]:
    if is_supabase_active():
        return False, _supabase_attendance_unavailable_message()

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM manual_verification_requests WHERE student_id = ? AND session_id = ? AND status = 'pending'", (student_id, session_id))
    if cur.fetchone():
        conn.close()
        return False, "A manual verification request is already pending for this session."
    cur.execute("""
    INSERT INTO manual_verification_requests (id, student_id, student_name, session_id, reason, status, created_at)
    VALUES (?, ?, ?, ?, ?, 'pending', ?)
    """, (f"mvr_{uuid.uuid4().hex[:8]}", student_id, student_name, session_id, reason.strip(), datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    return True, "Alternative verification request submitted to your faculty for in-class confirmation."


def get_manual_verification_requests(session_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if is_supabase_active():
        return []

    conn = get_db_connection()
    cur = conn.cursor()
    if session_id:
        cur.execute("SELECT * FROM manual_verification_requests WHERE session_id = ? ORDER BY created_at DESC", (session_id,))
    else:
        cur.execute("SELECT * FROM manual_verification_requests ORDER BY created_at DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def resolve_manual_verification_request(
    request_id: str,
    approved: bool,
    faculty_name: str,
    actor_faculty_id: Optional[str] = None,
) -> bool:
    if is_supabase_active():
        return False

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM manual_verification_requests WHERE id = ?", (request_id,))
    req = cur.fetchone()
    if not req:
        conn.close()
        return False

    # Enforce session ownership and student eligibility before resolving!
    cur.execute("SELECT faculty_id, academic_class_id, section, subject_id FROM sessions WHERE id = ?", (req["session_id"],))
    srow = cur.fetchone()
    if actor_faculty_id and srow and str(srow["faculty_id"]) != str(actor_faculty_id):
        conn.close()
        return False
    if approved and srow and srow["academic_class_id"]:
        eligible_ids = {s["id"] for s in get_eligible_students_for_assignment(srow["academic_class_id"], srow["section"], srow["subject_id"])}
        if req["student_id"] not in eligible_ids:
            cur.execute("UPDATE manual_verification_requests SET status = 'rejected', resolved_by = ?, resolved_at = ? WHERE id = ?",
                        (faculty_name, datetime.now(timezone.utc).isoformat(), request_id))
            conn.commit()
            conn.close()
            return False

    new_status = "approved" if approved else "rejected"
    cur.execute("UPDATE manual_verification_requests SET status = ?, resolved_by = ?, resolved_at = ? WHERE id = ?",
                (new_status, faculty_name, datetime.now(timezone.utc).isoformat(), request_id))
    conn.commit()
    conn.close()

    if approved:
        manual_mark_student(req["session_id"], req["student_id"], req["student_name"], "present", actor_faculty_id=actor_faculty_id)
    return True


# ---------------- ATTENDANCE HISTORY, ROSTERS & REPORTS ----------------

def get_student_attendance(student_id: str) -> List[Dict[str, Any]]:
    if is_supabase_active():
        client = _get_authenticated_subject_client()
        response = client.table("attendance_records").select(
            "id,student_id,session_id,subject_id,faculty_id,attendance_status,verification_status,"
            "verification_method,confidence_score,liveness_score,network_ip,timestamp"
        ).eq("student_id", student_id).order("timestamp", desc=True).execute()
        remote_rows = getattr(response, "data", None) or []

        profile_response = client.table("students").select("id,full_name").eq("id", student_id).execute()
        profiles = getattr(profile_response, "data", None) or []
        student_name = (profiles[0].get("full_name") if profiles else None) or "Student"
        subject_names: Dict[str, str] = {}
        for row in remote_rows:
            sid = str(row.get("subject_id") or "")
            if sid and sid not in subject_names:
                subject_response = client.table("subjects").select(
                    "id,subject_code,subject_name,code,name"
                ).eq("id", sid).execute()
                subjects = getattr(subject_response, "data", None) or []
                if subjects:
                    subject_names[sid] = str(
                        subjects[0].get("subject_name") or subjects[0].get("name") or sid
                    )

        normalized = []
        for item in remote_rows:
            row = dict(item)
            row["student_name"] = student_name
            row["subject_name"] = subject_names.get(str(row.get("subject_id") or ""), row.get("subject_id"))
            row["status"] = str(row.get("attendance_status") or "").lower()
            row["marked_at"] = row.get("timestamp")
            normalized.append(row)
        return normalized

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT id, student_id, student_name, session_id, subject_id, subject_name,
           lower(attendance_status) as status, verification_method, timestamp as marked_at,
           confidence_score, liveness_score, network_ip
    FROM attendance_records
    WHERE student_id = ?
    ORDER BY timestamp DESC
    """, (student_id,))
    rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        cur.execute("SELECT * FROM attendance WHERE student_id = ? ORDER BY rowid DESC", (student_id,))
        rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def get_session_roster(session_id: str) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
    SELECT r.*, COALESCE(s.roll_number, s.roll_no, '') as student_roll_no,
           COALESCE(s.section, 'A') as section,
           lower(r.attendance_status) as status,
           r.timestamp as marked_at
    FROM attendance_records r
    LEFT JOIN students s ON r.student_id = s.id
    WHERE r.session_id = ?
    ORDER BY r.timestamp DESC
    """, (session_id,))
    rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        cur.execute("""
        SELECT a.*, COALESCE(s.roll_number, s.roll_no, '') as student_roll_no
        FROM attendance a
        LEFT JOIN students s ON a.student_id = s.id
        WHERE a.session_id = ?
        ORDER BY a.rowid DESC
        """, (session_id,))
        rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def get_all_attendance_records(faculty_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cur = conn.cursor()
    if faculty_id:
        cur.execute("""
        SELECT r.*, lower(r.attendance_status) as status, r.timestamp as marked_at,
               COALESCE(s.roll_number, s.roll_no, '') as student_roll_no,
               COALESCE(s.section, 'A') as student_section
        FROM attendance_records r
        LEFT JOIN students s ON r.student_id = s.id
        WHERE r.faculty_id = ?
        ORDER BY r.timestamp DESC
        """, (faculty_id,))
    else:
        cur.execute("""
        SELECT r.*, lower(r.attendance_status) as status, r.timestamp as marked_at,
               COALESCE(s.roll_number, s.roll_no, '') as student_roll_no,
               COALESCE(s.section, 'A') as student_section
        FROM attendance_records r
        LEFT JOIN students s ON r.student_id = s.id
        ORDER BY r.timestamp DESC
        """)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def manual_mark_student(
    session_id: str,
    student_id: str,
    student_name: str,
    status: str,
    actor_faculty_id: Optional[str] = None,
) -> bool:
    """Manually marks/overrides an ELIGIBLE student's status for a faculty member's own session."""
    if is_supabase_active():
        return False

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT subject_id, subject_name, faculty_id, academic_class_id, section FROM sessions WHERE id = ?", (session_id,))
    s_row = cur.fetchone()
    if not s_row:
        conn.close()
        return False
    if actor_faculty_id and str(s_row["faculty_id"]) != str(actor_faculty_id):
        conn.close()
        return False

    # Never allow manual insertion of students outside the session's eligible class/section!
    if s_row["academic_class_id"]:
        eligible_ids = {s["id"] for s in get_eligible_students_for_assignment(s_row["academic_class_id"], s_row["section"], s_row["subject_id"])}
        if student_id not in eligible_ids:
            conn.close()
            return False

    now_iso = datetime.now(timezone.utc).isoformat()
    display_ts = datetime.now().strftime("%Y-%m-%d %I:%M %p")
    att_status = status.strip().upper()
    sub_id = s_row["subject_id"]
    sub_name = s_row["subject_name"]
    fac_id = s_row["faculty_id"]

    cur.execute("""
    INSERT INTO attendance_records (
        id, student_id, student_name, session_id, subject_id, subject_name,
        faculty_id, attendance_status, verification_status, verification_method, timestamp
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'MANUAL_OVERRIDE', 'Faculty Manual Override', ?)
    ON CONFLICT(student_id, session_id) DO UPDATE SET
        attendance_status = excluded.attendance_status,
        verification_status = 'MANUAL_OVERRIDE',
        verification_method = 'Faculty Manual Override',
        timestamp = excluded.timestamp
    """, (f"rec_{uuid.uuid4().hex[:10]}", student_id, student_name, session_id, sub_id, sub_name, fac_id, att_status, now_iso))

    cur.execute("SELECT id FROM attendance WHERE session_id = ? AND student_id = ?", (session_id, student_id))
    existing = cur.fetchone()
    if existing:
        cur.execute("UPDATE attendance SET status = ?, verification_method = 'Faculty Manual Override', marked_at = ? WHERE id = ?", (status.lower(), display_ts, existing["id"]))
    else:
        cur.execute("INSERT INTO attendance (id, student_id, student_name, session_id, subject_id, subject_name, status, verification_method, marked_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'Faculty Manual Override', ?)",
                    (f"att_{uuid.uuid4().hex[:8]}", student_id, student_name, session_id, sub_id, sub_name, status.lower(), display_ts))
    conn.commit()
    conn.close()
    return True


def get_faculty_attendance_report(faculty_id: str) -> Dict[str, Any]:
    """Computes subject-wise and date-wise attendance reports for a faculty member."""
    assigns = get_faculty_assignments(faculty_id, approved_only=True)
    sessions = get_all_sessions(faculty_id=faculty_id)
    records = get_all_attendance_records(faculty_id=faculty_id)

    subject_summary = []
    for a in assigns:
        eligible_cnt = a["eligible_student_count"]
        sub_sessions = [s for s in sessions if s.get("subject_id") == a["subject_id"] and (s.get("academic_class_id") == a["academic_class_id"] or not s.get("academic_class_id"))]
        sub_sess_ids = {s["id"] for s in sub_sessions}
        present_cnt = sum(1 for r in records if r.get("session_id") in sub_sess_ids and str(r.get("attendance_status", "")).upper() in ("PRESENT", "LATE"))
        total_possible = max(0, eligible_cnt * len(sub_sessions))
        absent_cnt = max(0, total_possible - present_cnt)
        pct = f"{round((present_cnt / total_possible * 100.0), 1)}%" if total_possible > 0 else "No sessions"
        subject_summary.append({
            "Subject": f"{a.get('subject_code') or 'TBD'} — {a['subject_name']}",
            "Academic Class": f"{a['academic_year']} {a['branch']} Sem {a['semester']}",
            "Section": a["section_label"],
            "Sessions Held": len(sub_sessions),
            "Enrolled Students": eligible_cnt,
            "Total Present": present_cnt,
            "Total Absent": absent_cnt,
            "Attendance %": pct,
        })

    date_history = []
    for s in sessions:
        bd = get_session_attendance_breakdown(s["id"])
        date_history.append({
            "Date": str(s.get("created_at", ""))[:10],
            "Session ID": s["id"],
            "Subject": s.get("subject_name", ""),
            "Class": f"{s.get('academic_year') or ''} {s.get('branch') or ''} Sem {s.get('semester') or ''}".strip(),
            "Section": format_section_label(s.get("section")),
            "Enrolled": bd["eligible_count"],
            "Present": bd["present_count"],
            "Absent": max(0, bd["eligible_count"] - bd["present_count"]),
            "Attendance %": f"{bd['attendance_pct']}%",
            "Status": str(s.get("status", "")).upper(),
        })

    return {"subject_summary": subject_summary, "date_history": date_history}


def get_admin_attendance_report(
    academic_year: Optional[str] = None,
    branch: Optional[str] = None,
    semester: Optional[str] = None,
    section: Optional[str] = None,
    subject_id: Optional[str] = None,
    faculty_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """College-wide attendance report filterable by Year, Branch, Semester, Section, Subject, Faculty."""
    conn = get_db_connection()
    cur = conn.cursor()
    sql = """
    SELECT r.id, r.student_id, r.student_name,
           COALESCE(st.roll_number, st.roll_no, '') as roll_number,
           st.academic_year, st.branch, st.semester, COALESCE(se.section, st.section) as student_section,
           r.session_id, r.subject_id, r.subject_name, r.faculty_id,
           COALESCE(f.full_name, sess.faculty_name, '') as faculty_name,
           r.attendance_status, r.verification_status, r.verification_method,
           r.confidence_score, r.network_ip, r.timestamp
    FROM attendance_records r
    LEFT JOIN students st ON r.student_id = st.id
    LEFT JOIN student_enrollments se ON st.id = se.student_id
    LEFT JOIN sessions sess ON r.session_id = sess.id
    LEFT JOIN faculty f ON r.faculty_id = f.id
    WHERE 1=1
    """
    params = []
    if academic_year and academic_year != "All":
        sql += " AND st.academic_year = ?"
        params.append(academic_year)
    if branch and branch != "All":
        sql += " AND st.branch = ?"
        params.append(normalize_branch(branch))
    if semester and semester != "All":
        sql += " AND st.semester = ?"
        params.append(str(semester))
    if section and section != "All":
        sec_n = normalize_section(section)
        if sec_n:
            sql += " AND upper(COALESCE(se.section, st.section)) = upper(?)"
            params.append(sec_n)
    if subject_id and subject_id != "All":
        sql += " AND r.subject_id = ?"
        params.append(subject_id)
    if faculty_id and faculty_id != "All":
        sql += " AND r.faculty_id = ?"
        params.append(faculty_id)

    sql += " ORDER BY r.timestamp DESC"
    cur.execute(sql, tuple(params))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows
