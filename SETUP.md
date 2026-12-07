# AttendEase — Setup, Architecture & Migration Guide

## 1. Architecture Overview

AttendEase implements a real-time anti-proxy classroom attendance pipeline:
1. **Student Registration (`pages/register.py` / `app.py`)** — Validates all 10 academic/account fields, enforces unique Roll Number and Email, hashes passwords with **PBKDF2-HMAC-SHA256** (260,000 iterations + 16-byte salt), supports Supabase Auth when configured, and redirects directly to Face Enrollment.
2. **Multi-Frame Face Enrollment (`pages/face_enrollment.py`)** — Displays explicit biometric consent, captures 3 validated frames inside an oval positioning guide using **OpenCV YuNet (`face_detection_yunet_2023mar.onnx`)**, extracts 128-D embeddings using **OpenCV SFace (`face_recognition_sface_2021dec.onnx`)**, averages & L2-normalizes the template, encrypts it with **Fernet (AES-128-CBC + HMAC-SHA256)** via `services/crypto_service.py`, and stores only the encrypted template (zero unnecessary raw photos).
3. **Faculty Dynamic 10s QR Sessions (`pages/faculty.py`, `services/qr_service.py`)** — Faculty selects course & class/section and starts a unique session. A cryptographically signed HMAC-SHA256 QR (`AE:<session_id>:<time_slot>:<sig>`) rotates automatically every **10 seconds**.
4. **Student 4-Step Attendance Check-In (`pages/student.py`)**:
   - **Step 1 (`services/network_service.py`):** Server-side verification of client IP address & gateway against administrator-configured `network_config` CIDR subnets (e.g., `10.0.0.0/8`, `192.168.0.0/16`).
   - **Step 2 (`services/qr_service.py`):** Scans/validates dynamic 10s QR code server-side for HMAC authenticity, active session, session expiry, 10s window expiry, section eligibility, and anti-replay.
   - **Step 3 (`services/face_service.py`):** Captures 2 live frames for multi-frame micro-motion + FFT moiré + glare + texture anti-spoofing liveness checks, extracts SFace 128-D embedding, and verifies cosine similarity (`>= 0.45` default configurable) on the backend against the student's decrypted template.
   - **Step 4:** Persists `PRESENT` attendance atomically with `UNIQUE(student_id, session_id)` anti-duplicate constraint, or offers a safe in-class manual verification request queue after max retries or camera denial.

---

## 2. Dependencies & Models

Install Python packages:
```bash
pip install -r requirements.txt
```

ONNX models are stored in `models/`:
- `models/face_detection_yunet_2023mar.onnx`
- `models/face_recognition_sface_2021dec.onnx`

---

## 3. Supabase Database Migration & Secrets

1. Run the SQL migration file in your Supabase SQL Editor:
   - [`supabase/migrations/001_init_schema.sql`](supabase/migrations/001_init_schema.sql)
   This creates `students`, `faculty`, `subjects`, `face_profiles`, `attendance_sessions`, `attendance_records`, `qr_token_usage`, `network_config`, indexes, unique constraints, and strict **Row Level Security (RLS)** policies.

2. Configure `.streamlit/secrets.toml` (never commit real keys):
   ```toml
   SUPABASE_URL = "https://<your-project-ref>.supabase.co"
   SUPABASE_KEY = "<your-supabase-anon-or-publishable-key>"
   BIOMETRIC_KEY = "<optional-32-byte-fernet-key>"
   QR_SECRET_KEY = "<optional-hmac-secret>"
   ```
   If `BIOMETRIC_KEY` is omitted, `services/crypto_service.py` automatically creates and restricts `.streamlit/biometric.key` (`0600`).
   If Supabase is offline or unconfigured, AttendEase seamlessly runs against the persistent local SQLite database (`attendance.db`) with matching schema and cryptographic guarantees.

---

## 4. Running the Application & Automated Tests

Start the app:
```bash
streamlit run app.py --server.port 8501
```

Run the 13-scenario end-to-end verification suite:
```bash
python3 tests/test_system.py
```
