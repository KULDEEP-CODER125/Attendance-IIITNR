"""
AttendEase - Dynamic QR Code Anti-Proxy Service
Generates cryptographically signed, time-sensitive dynamic QR codes that rotate
every 10 seconds and enforces strict server-side validation:
  - HMAC-SHA256 signature verification bound to session_token_hash
  - Active session status & session expiry_time check
  - 10-second QR slot expiration check
  - Optional student section/class eligibility check
  - Replay & duplicate protection
"""

from datetime import datetime, timezone
import hashlib
import hmac
import io
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps


# Dynamic QR rotation interval in seconds (10s requirement)
QR_VALIDITY_SECONDS = int(os.environ.get("ATTENDEASE_QR_INTERVAL", "10"))
# Brief boundary tolerance in seconds when a student scans right as slot flips
QR_GRACE_SECONDS = int(os.environ.get("ATTENDEASE_QR_GRACE", "2"))
# Server-side Stage 3 face completion window once Stage 2 QR succeeded inside its 10s slot
STAGE3_COMPLETION_TTL_SECONDS = int(os.environ.get("ATTENDEASE_STAGE3_TTL", "300"))


def _get_qr_secret() -> str:
    env_sec = os.environ.get("ATTENDEASE_QR_SECRET", "").strip()
    if env_sec:
        return env_sec
    try:
        import streamlit as st
        if hasattr(st, "secrets") and "QR_SECRET_KEY" in st.secrets:
            return str(st.secrets["QR_SECRET_KEY"]).strip()
    except Exception:
        pass
    return "attendease_qr_hmac_secret_v2_2026"


def compute_session_token_hash(session_id: str, faculty_id: str, created_at_iso: str) -> str:
    """Generates a deterministic server-side session token hash stored on attendance_sessions."""
    secret = _get_qr_secret()
    raw = f"{session_id}:{faculty_id}:{created_at_iso}:{secret}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_qr_payload(qr_payload: str) -> str:
    """Hashes a scanned QR payload string for replay-tracking storage."""
    return hashlib.sha256(qr_payload.strip().encode("utf-8")).hexdigest()


def generate_session_token(
    session_id: str,
    session_token_hash: str = "",
    interval_seconds: int = QR_VALIDITY_SECONDS,
    now_ts: Optional[int] = None,
) -> Tuple[str, int, int, str]:
    """
    Generate a time-sensitive HMAC-SHA256 token for an active session.
    Returns (short_hmac_token, time_slot, seconds_remaining, full_qr_payload).
    QR format: AE:<session_id>:<time_slot>:<hmac_12>
    """
    interval = max(5, int(interval_seconds))
    current_time = int(now_ts if now_ts is not None else time.time())
    time_slot = current_time // interval

    secret = _get_qr_secret()
    raw_data = f"{session_id}:{time_slot}:{session_token_hash}:{secret}"
    sig = hmac.new(
        secret.encode("utf-8"),
        raw_data.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:12]

    expiry = (time_slot + 1) * interval
    seconds_remaining = max(1, expiry - current_time)
    full_payload = f"AE:{session_id}:{time_slot}:{sig}"
    return sig, time_slot, seconds_remaining, full_payload


def _parse_iso_dt(dt_str: Optional[str]) -> Optional[datetime]:
    if not dt_str:
        return None
    try:
        dt = datetime.fromisoformat(str(dt_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _validate_session_and_eligibility(
    session_id: str,
    active_sessions: List[Dict[str, Any]],
    student_profile: Optional[Dict[str, Any]],
    now_ts: Optional[int] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """Shared validation: session exists & active, not past session expiry_time, student class/section matches."""
    matched_session = next((sess for sess in active_sessions if sess.get("id") == session_id), None)
    if not matched_session or matched_session.get("status") != "active":
        return False, None, "Invalid or inactive attendance session. Please scan the current class QR."

    now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc) if now_ts is not None else datetime.now(timezone.utc)
    expiry_dt = _parse_iso_dt(matched_session.get("expiry_time"))
    if expiry_dt is not None and now_dt > expiry_dt:
        return False, matched_session, "This attendance session window has expired."

    if student_profile is not None:
        sess_class_id = matched_session.get("academic_class_id")
        if sess_class_id:
            stu_class_id = student_profile.get("academic_class_id")
            if not stu_class_id or str(stu_class_id) != str(sess_class_id):
                return (
                    False,
                    matched_session,
                    "You are not enrolled in the Academic Year, Branch, or Semester for this session.",
                )

        raw_sec = matched_session.get("section")
        if raw_sec is not None and str(raw_sec).strip() != "":
            sess_sec = str(raw_sec).strip()
            stu_sec = str(student_profile.get("section") or "").strip()
            if not stu_sec or stu_sec.lower() != sess_sec.lower():
                return (
                    False,
                    matched_session,
                    f"You are in Section '{stu_sec or 'N/A'}', which is not eligible for Section '{sess_sec}'.",
                )
        else:
            sess_section = str(matched_session.get("class_section") or "All Sections").strip()
            if not sess_class_id and sess_section.lower() not in ("all", "all sections", ""):
                stu_sec = str(student_profile.get("section") or "").strip()
                if stu_sec and stu_sec.lower() != sess_section.lower():
                    return (
                        False,
                        matched_session,
                        f"You are in Section '{stu_sec}', which is not eligible for this '{sess_section}' session.",
                    )

    return True, matched_session, "OK"


def issue_stage2_qr_grant(
    student_id: str,
    session_id: str,
    qr_payload: str,
    attempt_id: Optional[str] = None,
    now_ts: Optional[int] = None,
    ttl_seconds: int = STAGE3_COMPLETION_TTL_SECONDS,
) -> Dict[str, Any]:
    """
    Issues a server-signed HMAC grant locking a validated Stage 2 QR verification
    to (attempt_id, student_id, session_id, qr_token_hash) so Stage 3 survives
    normal Streamlit reruns and 10s QR rotation without trusting client state.
    """
    att_id = (attempt_id or f"att_{uuid.uuid4().hex[:12]}").strip()
    qr_hash = hash_qr_payload(qr_payload)
    validated_ts = int(now_ts if now_ts is not None else time.time())
    expires_ts = validated_ts + max(30, int(ttl_seconds))
    secret = _get_qr_secret()
    raw = f"STAGE2:{att_id}:{student_id}:{session_id}:{qr_hash}:{validated_ts}:{expires_ts}:{secret}"
    sig = hmac.new(secret.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()[:20]
    grant_token = f"AEGRANT:{att_id}:{student_id}:{session_id}:{qr_hash}:{validated_ts}:{expires_ts}:{sig}"
    return {
        "grant_token": grant_token,
        "attempt_id": att_id,
        "student_id": student_id,
        "session_id": session_id,
        "qr_token_hash": qr_hash,
        "validated_at": validated_ts,
        "expires_at": expires_ts,
    }


def verify_stage2_qr_grant(
    grant_token: str,
    authenticated_student_id: str,
    expected_session_id: str,
    qr_payload: str,
    active_sessions: List[Dict[str, Any]],
    student_profile: Optional[Dict[str, Any]],
    now_ts: Optional[int] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str], str]:
    """
    Verifies a server-issued Stage 2 QR verification grant bound to the exact
    authenticated student, attendance session, attempt, and scanned QR payload.
    Does not fail if the 10-second QR slot rotated during Stage 3 face capture.
    """
    try:
        if not grant_token or not str(grant_token).startswith("AEGRANT:"):
            return False, None, None, "Invalid Stage 2 verification grant. Please scan the live QR code."
        parts = str(grant_token).strip().split(":")
        if len(parts) != 8:
            return False, None, None, "Malformed Stage 2 verification grant."
        _, att_id, grant_stu, grant_sess, grant_qr_hash, val_str, exp_str, sig = parts
        validated_ts = int(val_str)
        expires_ts = int(exp_str)

        secret = _get_qr_secret()
        expected_raw = f"STAGE2:{att_id}:{grant_stu}:{grant_sess}:{grant_qr_hash}:{validated_ts}:{expires_ts}:{secret}"
        expected_sig = hmac.new(secret.encode("utf-8"), expected_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:20]
        if not hmac.compare_digest(sig, expected_sig):
            return False, None, att_id, "Security violation: Forged or corrupted QR verification grant."

        if str(grant_stu) != str(authenticated_student_id):
            return False, None, att_id, "Security violation: QR verification belongs to another student account."
        if str(grant_sess) != str(expected_session_id):
            return False, None, att_id, "QR verification belongs to a different attendance session."
        if hash_qr_payload(qr_payload) != grant_qr_hash:
            return False, None, att_id, "QR payload mismatch against validated Stage 2 grant."

        current_time = int(now_ts if now_ts is not None else time.time())
        if current_time > expires_ts:
            return False, None, att_id, "Attendance completion window timed out. Please scan the current QR code."

        ok_s, matched_session, msg_s = _validate_session_and_eligibility(
            session_id=expected_session_id,
            active_sessions=active_sessions,
            student_profile=student_profile,
            now_ts=now_ts,
        )
        if not ok_s:
            return False, matched_session, att_id, msg_s

        return True, matched_session, att_id, "Stage 2 QR verification grant confirmed."
    except Exception as e:
        return False, None, None, f"Invalid QR verification grant: {str(e)}"


def validate_scanned_token(
    scanned_data: str,
    active_sessions: List[Dict[str, Any]],
    student_profile: Optional[Dict[str, Any]] = None,
    now_ts: Optional[int] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]], str]:
    """
    Strictly validates a scanned dynamic QR payload on the server.
    Accepts `AE:<session_id>:<time_slot>:<sig>` (primary 10s format).
    Checks:
      1. Well-formed AttendEase QR format
      2. Session exists and status == 'active'
      3. Session expiry_time has not elapsed
      4. Student section/class eligibility (if session specifies a section)
      5. Cryptographic HMAC signature matches active (or immediate grace-boundary) time slot
    Returns (is_valid, session_id, session_dict, message).
    """
    try:
        if not scanned_data or not str(scanned_data).strip():
            return False, None, None, "No QR code data detected. Please scan the live projector QR."

        raw = str(scanned_data).strip()
        if not raw.startswith("AE:"):
            return False, None, None, "Invalid QR code. This is not a valid AttendEase session QR."

        parts = raw.split(":")
        if len(parts) == 4:
            _, session_id, slot_str, scanned_sig = parts
            try:
                scanned_slot = int(slot_str)
            except ValueError:
                return False, None, None, "Malformed QR time slot."
        elif len(parts) == 3:
            # Backward compatibility if manual short code pasted
            _, session_id, scanned_sig = parts
            scanned_slot = None
        else:
            return False, None, None, "Malformed QR code payload."

        ok_sess, matched_session, sess_msg = _validate_session_and_eligibility(
            session_id=session_id,
            active_sessions=active_sessions,
            student_profile=student_profile,
            now_ts=now_ts,
        )
        if not ok_sess:
            return False, session_id, matched_session, sess_msg

        interval = max(5, int(matched_session.get("qr_interval_seconds") or QR_VALIDITY_SECONDS))
        current_time = int(now_ts if now_ts is not None else time.time())
        current_slot = current_time // interval
        elapsed_in_slot = current_time % interval
        session_token_hash = str(matched_session.get("session_token_hash") or "")
        secret = _get_qr_secret()

        # Allowed slots: current slot always, plus immediate previous slot ONLY within grace boundary
        valid_slots = [current_slot]
        if elapsed_in_slot < QR_GRACE_SECONDS:
            valid_slots.append(current_slot - 1)

        if scanned_slot is not None:
            if scanned_slot not in valid_slots:
                # Check if signature was at least cryptographically valid for an older slot -> report Expired vs Invalid!
                old_raw = f"{session_id}:{scanned_slot}:{session_token_hash}:{secret}"
                old_sig = hmac.new(secret.encode("utf-8"), old_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:12]
                if hmac.compare_digest(scanned_sig, old_sig):
                    return (
                        False,
                        session_id,
                        matched_session,
                        "QR code has expired (10-second window elapsed). Please scan the newly refreshed QR code.",
                    )
                return False, session_id, matched_session, "Invalid QR code signature. Verification rejected."

            expected_raw = f"{session_id}:{scanned_slot}:{session_token_hash}:{secret}"
            expected_sig = hmac.new(secret.encode("utf-8"), expected_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:12]
            if hmac.compare_digest(scanned_sig, expected_sig):
                return True, session_id, matched_session, "Dynamic QR code verified!"
            return False, session_id, matched_session, "Invalid QR code token signature."

        # 3-part short manual paste fallback: must match current valid slot(s)
        for slot in valid_slots:
            expected_raw = f"{session_id}:{slot}:{session_token_hash}:{secret}"
            expected_sig = hmac.new(secret.encode("utf-8"), expected_raw.encode("utf-8"), hashlib.sha256).hexdigest()[:12]
            if hmac.compare_digest(scanned_sig, expected_sig):
                return True, session_id, matched_session, "Dynamic QR token verified!"

        return False, session_id, matched_session, "Invalid or expired QR token. Check the latest projector screen."

    except Exception as e:
        return False, None, None, f"Error validating QR code: {str(e)}"


def generate_qr_image(
    session_id: str,
    session_name: str = "",
    session_token_hash: str = "",
    interval_seconds: int = QR_VALIDITY_SECONDS,
    now_ts: Optional[int] = None,
) -> Tuple[Image.Image, str, int, str]:
    """
    Generate a styled dynamic QR code image with the current 10-second rotating HMAC token.
    Returns (PIL.Image, short_token, seconds_remaining, full_qr_payload).
    """
    interval = max(5, int(interval_seconds))
    sig, _, seconds_remaining, qr_data = generate_session_token(
        session_id=session_id,
        session_token_hash=session_token_hash,
        interval_seconds=interval,
        now_ts=now_ts,
    )

    try:
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=3,
        )
        qr.add_data(qr_data)
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="#1E382B", back_color="#FFFFFF").convert("RGB")
    except ImportError:
        qr_img = _generate_fallback_qr(qr_data)

    qr_w, qr_h = qr_img.size
    padding = 24
    banner_height = 46

    final_w = qr_w + 2 * padding
    final_h = qr_h + 2 * padding + banner_height

    canvas = Image.new("RGB", (final_w, final_h), "#FFFFFF")
    canvas.paste(qr_img, (padding, padding))

    draw = ImageDraw.Draw(canvas)
    banner_y = qr_h + 2 * padding
    draw.rectangle([(0, banner_y), (final_w, final_h)], fill="#1E382B")
    draw.text(
        (padding, banner_y + 15),
        f"AttendEase Live QR  |  Refreshes in {seconds_remaining}s (10s cycle)",
        fill="#E2EDE0",
    )
    draw.rectangle([(0, 0), (6, 40)], fill="#2E7D32")

    return canvas, sig, seconds_remaining, qr_data


def decode_qr_from_image(image_file: Any) -> str:
    """
    Decode a QR code from a captured camera image or uploaded QR image.
    Uses OpenCV QRCodeDetector with multi-preprocessing fallbacks.
    Returns decoded payload string or empty string if unreadable.
    """
    if image_file is None:
        return ""

    if isinstance(image_file, Image.Image):
        buf = io.BytesIO()
        image_file.save(buf, format="PNG")
        raw_bytes = buf.getvalue()
    elif hasattr(image_file, "read"):
        pos = image_file.tell() if hasattr(image_file, "tell") else None
        if hasattr(image_file, "seek"):
            image_file.seek(0)
        raw_bytes = image_file.read()
        if pos is not None and hasattr(image_file, "seek"):
            image_file.seek(pos)
    else:
        raw_bytes = bytes(image_file)

    try:
        import cv2

        try:
            pil_norm = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
            img = cv2.cvtColor(np.array(pil_norm), cv2.COLOR_RGB2BGR)
        except Exception:
            file_bytes = np.asarray(bytearray(raw_bytes), dtype=np.uint8)
            img = cv2.imdecode(file_bytes, cv2.IMREAD_COLOR)
        if img is not None:
            detector = cv2.QRCodeDetector()
            data, _, _ = detector.detectAndDecode(img)
            if data:
                return data.strip()

            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            # Upscale if camera frame crops tightly or is lower-res
            for scale in (1.0, 1.5, 2.0):
                scaled = gray if scale == 1.0 else cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                data_g, _, _ = detector.detectAndDecode(scaled)
                if data_g:
                    return data_g.strip()
                thresh = cv2.adaptiveThreshold(
                    scaled, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 51, 10
                )
                data_t, _, _ = detector.detectAndDecode(thresh)
                if data_t:
                    return data_t.strip()
    except Exception:
        pass

    try:
        from pyzbar.pyzbar import decode as pyzbar_decode

        pil_img = Image.open(io.BytesIO(raw_bytes))
        results = pyzbar_decode(pil_img)
        if results:
            return results[0].data.decode("utf-8").strip()
    except Exception:
        pass

    return ""


def _generate_fallback_qr(data: str) -> Image.Image:
    img = Image.new("RGB", (300, 300), "#FFFFFF")
    draw = ImageDraw.Draw(img)
    draw.rectangle([(10, 10), (290, 290)], outline="#1E382B", width=3)
    draw.text((30, 130), "QR CODE", fill="#1E382B")
    draw.text((30, 155), f"Token: {data[-12:]}", fill="#4E6355")
    return img
