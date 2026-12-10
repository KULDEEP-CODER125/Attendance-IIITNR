# AttendEase — Setup, Architecture & Supabase Migration Guide

## 1. System Modules

1. **Student Registration & Official Subject Selection (`pages/register.py`, `app.py`):**
   - Collects student academic details (`Academic Year`, `Branch`, `Semester`, `Section`) and credentials (hashed with PBKDF2-HMAC-SHA256).
   - Dynamically fetches matching active subjects from the Official Subject Catalogue and enrolls selected subjects in `student_subjects`.
   - Redirects immediately to multi-frame **Face Enrollment** (`pages/face_enrollment.py`).
2. **Encrypted Biometric Face Pipeline (`services/face_service.py`, `services/crypto_service.py`):**
   - Uses OpenCV **YuNet** (`face_detection_yunet_2023mar.onnx`) for face + 5-landmark detection and **SFace** (`face_recognition_sface_2021dec.onnx`) for 128-D normalized embeddings.
   - Multi-frame enrollment templates are encrypted with **Fernet (AES-128-CBC + HMAC-SHA256)** in `face_profiles` without saving raw photographs.
3. **Faculty Registration & Multi-Subject Assignments (`pages/faculty_register.py`):**
   - Faculty enter institutional details (`Employee ID`, unique email) and dynamically add multiple teaching assignments across `1st–4th Year`, `CSE/ECE/DSAI`, dependent semesters, and optional sections (`NULL` = All Sections).
   - Accounts and assignments start as `PENDING` until reviewed by the Administrator.
4. **Admin Official Subject Catalogue, Subject Requests & Faculty Approval (`pages/admin.py`):**
   - **Official Subject Catalogue:** Add, edit, activate/deactivate, search/filter, and safely delete subjects associated with exact `(academic_year, branch, semester)` classes.
   - **Subject Requests:** Review missing subject suggestions from students via three server-side transactional actions: **Approve as New Official Subject**, **Match Existing Official Subject**, or **Reject with Reason**.
   - **Faculty Approval & Reports:** Approve/reject faculty accounts & assignments, configure Academic Wi-Fi CIDR subnets, and export college-wide filtered reports.
5. **Student Dashboard & Real-Time Attendance (`pages/student.py`, `pages/faculty.py`):**
   - Students can edit official subjects, submit missing subject suggestions (`"Can't find your subject? Suggest a Subject"`), track request statuses in **My Subject Requests**, and view real **Subject Breakdown** stats (`"No attendance records yet"` when 0 sessions held).
   - Live attendance verifies: (1) Server-side Academic Wi-Fi IP/CIDR, (2) 10-second dynamic HMAC QR + active session + academic class + nullable section + official `student_subjects` enrollment, and (3) Live SFace cosine similarity + anti-spoofing liveness.

---

## 2. Executing SQL Migrations in Supabase

Execute the following migration scripts **in order** inside your **Supabase Dashboard → SQL Editor**:

1. [`supabase/migrations/001_init_schema.sql`](supabase/migrations/001_init_schema.sql) — Core `students`, `faculty`, `subjects`, `face_profiles`, `attendance_sessions`, `attendance_records`, `qr_token_usage`, `network_config`, and base RLS policies.
2. [`supabase/migrations/002_faculty_assignments_admin.sql`](supabase/migrations/002_faculty_assignments_admin.sql) — `user_roles`, `is_admin()`, `academic_classes`, `configured_sections`, `faculty_subjects` (nullable `section`), `student_enrollments`, and admin/faculty RLS policies.
3. [`supabase/migrations/003_subject_catalogue_and_requests.sql`](supabase/migrations/003_subject_catalogue_and_requests.sql) — Extends `subjects` (`subject_type`, `location`, `is_active`, `branch`, `academic_year`, `semester`), creates `student_subjects` and `subject_requests`, adds strict RLS policies, and creates the transactional `admin_approve_subject_request_new` RPC.

Configure `.streamlit/secrets.toml` (never commit real secrets):
```toml
SUPABASE_URL = "https://<your-project-ref>.supabase.co"
SUPABASE_KEY = "<your-supabase-publishable-or-anon-key>"
BIOMETRIC_KEY = "<optional-32-byte-fernet-key>"
QR_SECRET_KEY = "<optional-hmac-secret>"
```

---

## 3. Local Run & Automated Test Verification

Install dependencies and start the app:
```bash
pip install -r requirements.txt
streamlit run app.py --server.port 8501
```

Run all 3 automated end-to-end verification suites:
```bash
python3 tests/test_system.py
python3 tests/test_faculty_assignments.py
python3 tests/test_subject_catalogue.py
```

### Seeded Demo Logins (Local Mode)
- **University Admin:** `admin@university.edu` / `admin123`
- **Approved Faculty:** `m.vance@university.edu` / `faculty123`
- **Student (Alex Rivera):** `alex.rivera@university.edu` / `alex123`
