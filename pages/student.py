"""
AttendEase - Student Portal
Real-Time Verified Attendance + Official Subject Selection + Missing Subject Suggestions
+ Dynamic Subject Breakdown (Zero Fake Metrics) + Attendance History + Biometric Controls
"""

import importlib
import pandas as pd
import streamlit as st

import services.ui as _ui_mod
if not hasattr(_ui_mod, "clear_attendance_verification_state"):
    importlib.reload(_ui_mod)
from services.ui import (
    apply_theme,
    hero,
    metric_card,
    attendance_threshold_guard,
    clear_attendance_verification_state,
    empty_state,
    sidebar,
    html,
)
import backend
import services.qr_service as qr_service

st.set_page_config(
    page_title="Student Dashboard | AttendEase",
    page_icon="🌿",
    layout="wide",
)

apply_theme()

# Auth Protection
if not st.session_state.get("logged_in"):
    st.switch_page("app.py")

if st.session_state.get("role") != "student":
    st.error("You are not authorized to view the Student Portal.")
    if st.button("Return to Login"):
        st.switch_page("app.py")
    st.stop()

# Authenticated student details (strictly from server-authenticated session state)
user_id = st.session_state.get("user_id")
if not user_id:
    st.error("Security Violation: Authenticated student identity is missing.")
    st.stop()
backend.restore_supabase_session(st.session_state)
if st.session_state.get("_stu_portal_owner") != user_id:
    clear_attendance_verification_state()
    st.session_state["_stu_portal_owner"] = user_id
student_prof = backend.get_student_profile(user_id)
if not student_prof.get("found"):
    st.error("Student profile not found. Please sign out and complete registration or sign in again.")
    st.stop()
name = student_prof.get("name") or st.session_state.get("name", "Student")
email = student_prof.get("email") or st.session_state.get("email", "")
roll_no = student_prof.get("roll_no") or st.session_state.get("roll_no", "")
branch = student_prof.get("branch") or "CSE"
academic_year = student_prof.get("academic_year") or backend.SEMESTER_TO_YEAR.get(str(student_prof.get("semester", "5")), "3rd Year")
semester = str(student_prof.get("semester") or "5")
section = student_prof.get("section") or "A"
selected_minor_stream = student_prof.get("selected_minor_stream")
face_status = student_prof.get("face_status") or backend.get_face_enrollment_status(user_id)

sidebar("student", name, email)

if st.session_state.pop("just_enrolled_face", False):
    st.success("Face Registration Successful! Your encrypted biometric template is ready for live attendance verification.")

# Automatically match and sync official curriculum subjects once per (student, branch, year, semester)
sync_key = f"curr_sync_{user_id}_{branch}_{academic_year}_{semester}"
if not st.session_state.get(sync_key):
    with st.spinner("Matching official curriculum for your academic profile..."):
        backend.sync_student_curriculum_subjects(user_id)
    st.session_state[sync_key] = True

# Dynamic data from DB (real records, zero hardcoded fake data)
enrolled_subjects_stats = backend.get_student_enrolled_subjects_with_stats(user_id)
attendance_records = backend.get_student_attendance(user_id)
active_sessions = backend.get_active_sessions(student_id=user_id)
my_requests = backend.get_student_subject_requests(user_id)

# Compute real overall stats across enrolled subjects / attendance records
total_held = sum(s["total_held"] for s in enrolled_subjects_stats)
attended = sum(s["attended"] for s in enrolled_subjects_stats)
if total_held == 0 and attendance_records:
    total_held = len(attendance_records)
    attended = sum(1 for r in attendance_records if str(r.get("status", "")).lower() in ("present", "late"))
missed = max(0, total_held - attended)
percentage = round((attended / total_held * 100), 1) if total_held > 0 else None

hero(
    f"Welcome, {name} 👋",
    f"Roll No: <b>{roll_no}</b> • <b>{academic_year} {branch}</b> (Sem {semester}, Section {section}) • Mandatory 75% compliance.",
    "STUDENT PORTAL",
    "🎓",
)

c1, c2, c3, c4 = st.columns(4)
with c1:
    if total_held == 0 or percentage is None:
        metric_card("📊", "Overall Attendance", "No Records", subtext="No attendance records yet", pill="No Records", pill_type="slate")
    else:
        pill_type = "green" if percentage >= 75 else ("amber" if percentage >= 65 else "red")
        pill_text = "Safe" if percentage >= 75 else "Warning"
        metric_card("📊", "Overall Attendance", f"{percentage}%", subtext=f"{attended} attended / {total_held} held", pill=pill_text, pill_type=pill_type)
with c2:
    metric_card("✅", "Classes Attended", str(attended), subtext=f"Across {len(enrolled_subjects_stats)} enrolled subject(s)", pill="Verified", pill_type="green")
with c3:
    metric_card("✕", "Classes Missed", str(missed), subtext="Absences recorded" if total_held > 0 else "No sessions held yet", pill=f"{missed} missed", pill_type="red" if missed > 2 else ("amber" if missed > 0 else "slate"))
with c4:
    active_count = len(active_sessions)
    metric_card(
        "⚡", "Eligible Live Sessions", str(active_count),
        subtext="Active for your enrolled subjects",
        pill=f"{active_count} Live" if active_count > 0 else "None",
        pill_type="green" if active_count > 0 else "blue",
    )

attendance_threshold_guard(attended=attended, total=total_held, required_pct=75)

tab_checkin, tab_subjects, tab_requests, tab_history, tab_face_profile = st.tabs([
    "📸 Mark Attendance Now",
    "📚 Subject Breakdown & Selection",
    "📝 My Subject Requests",
    "🗓️ Attendance History",
    "👤 Biometric Face Profile",
])

# =========================================================================
# TAB 1: MARK ATTENDANCE NOW (WIFI -> 10s DYNAMIC QR -> LIVE FACE -> CONFIRM)
# =========================================================================
with tab_checkin:
    html("""
    <div style="margin-bottom:18px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Real-Time Verified Attendance Check-In</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Complete all 3 verification gates in order: Academic Wi-Fi, Faculty's 10s Dynamic QR Code, and Live Face Scan.
        </p>
    </div>
    """)

    if not enrolled_subjects_stats:
        html("""
        <div class="ae-card" style="border-left:6px solid #2563EB; background:#F8FAFC; margin-bottom:14px;">
            <div style="font-weight:800; font-size:15.5px; color:#1E382B; margin-bottom:4px;">
                📚 Select Your Official Subjects First
            </div>
            <p style="font-size:13px; color:#4E6355; margin:0;">
                You are not yet enrolled in any active official subjects for your class. Open the <b>Subject Breakdown & Selection</b> tab to choose your subjects or suggest a missing subject.
            </p>
        </div>
        """)

    if not face_status.get("enrolled"):
        html("""
        <div class="ae-card" style="border-left:6px solid #D97706; background:#FFFDF6;">
            <div style="font-weight:800; font-size:16px; color:#92400E; margin-bottom:4px;">
                📸 Face Enrollment Required Before Attendance
            </div>
            <p style="font-size:13px; color:#78350F; margin:0;">
                Your account does not currently have an enrolled encrypted facial template. Please complete multi-frame Face Enrollment to unlock classroom attendance.
            </p>
        </div>
        """)
        if st.button("📸 Go to Face Enrollment →", type="primary"):
            st.switch_page("pages/face_enrollment.py")

    elif not active_sessions:
        html("""
        <div class="ae-card" style="text-align:center; padding:40px 20px;">
            <div style="font-size:42px; margin-bottom:12px;">🕒</div>
            <div style="font-size:18px; font-weight:700; color:#1E382B; margin-bottom:6px;">No Active Eligible Sessions Right Now</div>
            <p style="font-size:13.5px; color:#69786E; max-width:500px; margin:0 auto 12px auto;">
                Only active sessions matching your <b>enrolled official subjects</b>, branch (<b>""" + branch + """</b>),
                semester (<b>""" + semester + """</b>), and section (<b>""" + section + """</b>) appear here.
            </p>
        </div>
        """)
        if st.button("🚀 Launch Demo Session (Quick Test)", type="primary"):
            backend.reset_or_launch_demo_session()
            st.rerun()

    else:
        session_options = {
            f"{s['subject_name']} [{backend.format_section_label(s.get('section'))}] — {s.get('topic', 'Lecture')} ({s.get('faculty_name', 'Faculty')})": s
            for s in active_sessions
        }
        selected_session_label = st.selectbox("Select Active Class Session:", list(session_options.keys()))
        current_session = session_options[selected_session_label]
        sess_id = current_session["id"]

        already_marked = any(
            r.get("session_id") == sess_id and str(r.get("status", "")).lower() in ("present", "late")
            for r in attendance_records
        )

        html(f"""
        <div class="ae-card" style="background:#F6FAF5; border-color:#C8D9C5; margin-bottom:20px;">
            <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px;">
                <div>
                    <div style="display:inline-flex; align-items:center; gap:6px; padding:3px 10px; background:#DDEBD9; border-radius:100px; font-size:11px; font-weight:700; color:#1E382B;">
                        🟢 ACTIVE SESSION • {backend.format_section_label(current_session.get('section'))}
                    </div>
                    <div style="font-size:18px; font-weight:700; color:#1E382B; margin-top:6px;">{current_session['subject_name']}</div>
                    <div style="font-size:13px; color:#4E6355; margin-top:2px;">Topic: <i>{current_session.get('topic', 'Regular Lecture')}</i></div>
                    <div style="font-size:12px; color:#69786E; margin-top:2px;">Faculty: {current_session.get('faculty_name', 'Instructor')} • Session ID: <code>{sess_id}</code></div>
                </div>
                <div>
                    {'<span class="ae-metric-pill pill-green">✓ Attendance Marked Successfully!</span>' if already_marked else '<span class="ae-metric-pill pill-amber">Pending Verification</span>'}
                </div>
            </div>
        </div>
        """)

        if already_marked:
            st.session_state.pop(f"receipt_{sess_id}", None)
            html(f"""
            <div class="ae-card" style="border: 2px solid #2E7D32; background:#FFFFFF; text-align:center; padding:30px;">
                <div style="font-size:45px; margin-bottom:10px;">🎉</div>
                <h3 style="color:#2E7D32 !important; margin-bottom:6px;">Attendance Marked Successfully!</h3>
                <p style="font-size:14px; color:#3D4E47; max-width:460px; margin:0 auto 15px auto;">
                    Your Academic Wi-Fi, 10s Dynamic QR token, subject enrollment, and Live Face Biometrics have been verified and recorded as <b>PRESENT</b>.
                </p>
                <div style="display:inline-block; background:#F1F7EE; padding:10px 20px; border-radius:12px; font-size:12px; color:#1E382B; font-weight:600;">
                    Student: {name} ({roll_no}) &nbsp;•&nbsp; Course: {current_session['subject_name']}
                </div>
            </div>
            """)
        else:
            wifi_key = f"wifi_res_{user_id}_{sess_id}"
            qr_key = f"qr_verified_{user_id}_{sess_id}"
            attempts_key = f"face_attempts_{user_id}_{sess_id}"
            liveness_frame1_key = f"live_frame1_{user_id}_{sess_id}"
            MAX_FACE_ATTEMPTS = 3

            wifi_res = st.session_state.get(wifi_key)
            wifi_done = bool(wifi_res and wifi_res.get("authorized"))
            qr_state = st.session_state.get(qr_key)
            qr_done = bool(
                isinstance(qr_state, dict)
                and qr_state.get("student_id") == user_id
                and qr_state.get("session_id") == sess_id
                and qr_state.get("grant_token")
                and qr_state.get("qr_payload")
            )
            qr_payload = qr_state.get("qr_payload") if qr_done else None
            stage2_grant = qr_state.get("grant_token") if qr_done else None
            stage2_attempt_id = qr_state.get("attempt_id") if qr_done else None
            attempts_used = int(st.session_state.get(attempts_key, 0))

            # Progress Stepper
            html(f"""
            <div style="display:flex; justify-content:space-between; align-items:center; background:#FFFFFF; border:1px solid #DFE6DC; border-radius:18px; padding:16px 20px; margin-bottom:20px;">
                <div style="display:flex; align-items:center; gap:8px;">
                    <span style="width:28px; height:28px; border-radius:50%; background:{'#2E7D32' if wifi_done else '#1E382B'}; color:#FFF; display:inline-flex; align-items:center; justify-content:center; font-weight:700; font-size:12px;">{'✓' if wifi_done else '1'}</span>
                    <span style="font-size:13px; font-weight:700; color:{'#2E7D32' if wifi_done else '#1E382B'};">1. Academic Wi-Fi</span>
                </div>
                <div style="height:2px; flex-grow:1; background:{'#2E7D32' if wifi_done else '#DFE6DC'}; margin:0 12px;"></div>
                <div style="display:flex; align-items:center; gap:8px;">
                    <span style="width:28px; height:28px; border-radius:50%; background:{'#2E7D32' if qr_done else ('#1E382B' if wifi_done else '#DFE6DC')}; color:{'#FFF' if wifi_done else '#69786E'}; display:inline-flex; align-items:center; justify-content:center; font-weight:700; font-size:12px;">{'✓' if qr_done else '2'}</span>
                    <span style="font-size:13px; font-weight:700; color:{'#2E7D32' if qr_done else ('#1E382B' if wifi_done else '#69786E')};">2. Scan 10s QR</span>
                </div>
                <div style="height:2px; flex-grow:1; background:{'#2E7D32' if qr_done else '#DFE6DC'}; margin:0 12px;"></div>
                <div style="display:flex; align-items:center; gap:8px;">
                    <span style="width:28px; height:28px; border-radius:50%; background:{'#1E382B' if (wifi_done and qr_done) else '#DFE6DC'}; color:{'#FFF' if (wifi_done and qr_done) else '#69786E'}; display:inline-flex; align-items:center; justify-content:center; font-weight:700; font-size:12px;">3</span>
                    <span style="font-size:13px; font-weight:700; color:{'#1E382B' if (wifi_done and qr_done) else '#69786E'};">3. Live Face Scan</span>
                </div>
            </div>
            """)

            # STEP 1: ACADEMIC WI-FI VERIFICATION
            st.markdown("#### 📶 Step 1: Academic Wi-Fi Network Verification")
            if wifi_done:
                html(f"""
                <div style="background:#E8F5E9; border:1px solid #C8E6C9; border-radius:14px; padding:12px 18px; display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
                    <div>
                        <span style="font-weight:700; color:#2E7D32; font-size:14px;">✅ {wifi_res['campus_name']} Verified</span>
                        <div style="font-size:11.5px; color:#4E6355;">{wifi_res['message']}</div>
                    </div>
                    <span class="ae-metric-pill pill-green">STEP 1 COMPLETE</span>
                </div>
                """)
            else:
                if st.button("📶 Verify My Academic Wi-Fi Connection", type="primary", use_container_width=True):
                    res_net = backend.verify_student_network()
                    st.session_state[wifi_key] = res_net
                    if res_net["authorized"]:
                        st.success(res_net["message"])
                        st.rerun()
                    else:
                        st.error(res_net["message"])
                if wifi_res and not wifi_res.get("authorized"):
                    st.error(wifi_res["message"])

            # STEP 2: SCAN DYNAMIC 10s QR CODE
            st.markdown("#### 🔄 Step 2: Scan Dynamic 10-Second Projector QR")
            if not wifi_done:
                html("""
                <div style="background:#F6F8F5; border:1px dashed #CBD8C8; border-radius:14px; padding:16px; text-align:center; color:#69786E; font-size:13px; margin-bottom:16px;">
                    🔒 Complete Step 1 (Academic Wi-Fi Verification) to unlock the Dynamic QR Scanner.
                </div>
                """)
            elif qr_done:
                html("""
                <div style="background:#E8F5E9; border:1px solid #C8E6C9; border-radius:14px; padding:12px 18px; display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
                    <div>
                        <span style="font-weight:700; color:#2E7D32; font-size:14px;">✅ Dynamic Projector QR & Subject Enrollment Verified</span>
                        <div style="font-size:11.5px; color:#4E6355;">Server validated HMAC signature, 10s window, class/section, and enrolled official subject.</div>
                    </div>
                    <span class="ae-metric-pill pill-green">STEP 2 COMPLETE</span>
                </div>
                """)
            else:
                st.caption("Point your camera at the faculty projector's 10-second dynamic QR code:")
                qr_capture = st.camera_input("Scan Projector QR Code", key=f"cam_qr_{sess_id}")
                if qr_capture is not None:
                    decoded = qr_service.decode_qr_from_image(qr_capture)
                    if not decoded:
                        st.warning("Could not read a QR code in this frame. Hold steady and ensure the entire QR is visible.")
                    else:
                        s2_res = backend.complete_stage2_qr_verification(user_id, sess_id, decoded)
                        if s2_res["success"]:
                            grant = s2_res["grant"]
                            st.session_state[qr_key] = {
                                "qr_payload": decoded.strip(),
                                "grant_token": grant["grant_token"],
                                "attempt_id": grant["attempt_id"],
                                "student_id": user_id,
                                "session_id": sess_id,
                                "validated_at": grant["validated_at"],
                            }
                            st.success(s2_res["message"])
                            st.rerun()
                        else:
                            st.error(s2_res["message"])

                with st.expander("Camera glare on projector? Paste the signed live QR payload"):
                    with st.form(f"qr_payload_form_{sess_id}"):
                        pasted_qr = st.text_input("Signed QR Payload (AE:...):", placeholder="AE:<session_id>:<slot>:<hmac>")
                        submit_qr_txt = st.form_submit_button("Validate QR Payload Server-Side →", use_container_width=True)
                    if submit_qr_txt:
                        s2_res = backend.complete_stage2_qr_verification(user_id, sess_id, pasted_qr.strip())
                        if s2_res["success"]:
                            grant = s2_res["grant"]
                            st.session_state[qr_key] = {
                                "qr_payload": pasted_qr.strip(),
                                "grant_token": grant["grant_token"],
                                "attempt_id": grant["attempt_id"],
                                "student_id": user_id,
                                "session_id": sess_id,
                                "validated_at": grant["validated_at"],
                            }
                            st.success(s2_res["message"])
                            st.rerun()
                        else:
                            st.error(s2_res["message"])

            # STEP 3 & 4: LIVE FACE VERIFICATION
            st.markdown("#### 📸 Step 3: Live Face Verification & Confirmation")
            if not (wifi_done and qr_done):
                html("""
                <div style="background:#F6F8F5; border:1px dashed #CBD8C8; border-radius:14px; padding:16px; text-align:center; color:#69786E; font-size:13px; margin-bottom:16px;">
                    🔒 Complete Step 1 (Academic Wi-Fi) and Step 2 (10s Dynamic QR) to start Live Face Verification.
                </div>
                """)
            else:
                html(f"""
                <div style="background:#EBF2E9; border:1px solid #C8D9C5; border-radius:14px; padding:12px 18px; margin-bottom:12px;">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <div style="font-weight:700; color:#1E382B; font-size:13.5px;">Live Biometric Verification (Backend SFace + Liveness)</div>
                        <span style="font-size:11.5px; font-weight:700; color:{'#DC2626' if attempts_used >= MAX_FACE_ATTEMPTS else '#1E382B'};">
                            Attempts Used: {attempts_used} / {MAX_FACE_ATTEMPTS}
                        </span>
                    </div>
                </div>
                """)

                if st.button("✖ Cancel Attendance Attempt", type="secondary", key=f"cancel_att_{user_id}_{sess_id}"):
                    backend.cancel_qr_verification_attempt(stage2_attempt_id)
                    st.session_state.pop(qr_key, None)
                    st.session_state.pop(liveness_frame1_key, None)
                    st.session_state.pop(attempts_key, None)
                    st.info("Attendance verification attempt cancelled. Scan a fresh QR code when ready.")
                    st.rerun()

                if attempts_used >= MAX_FACE_ATTEMPTS:
                    st.error("Maximum face verification attempts reached for this session. Please use the safe alternative verification below.")
                else:
                    frame1_bytes = st.session_state.get(liveness_frame1_key)
                    if frame1_bytes is None:
                        st.info("📷 **Liveness Frame 1 of 2:** Look directly at the camera and capture your first live frame.")
                        cam_f1 = st.camera_input("Capture Live Face Frame 1", key=f"live_cam_f1_{user_id}_{sess_id}_{attempts_used}")
                        if cam_f1 is not None:
                            st.session_state[liveness_frame1_key] = cam_f1.getvalue()
                            st.rerun()
                    else:
                        st.info("📷 **Liveness Frame 2 of 2:** Blink or slightly tilt your head, then capture Frame 2.")
                        if st.button("🔄 Retake Frame 1", type="secondary"):
                            st.session_state.pop(liveness_frame1_key, None)
                            st.rerun()

                        cam_f2 = st.camera_input("Capture Live Face Frame 2 (Liveness)", key=f"live_cam_f2_{user_id}_{sess_id}_{attempts_used}")
                        if cam_f2 is not None:
                            with st.spinner("Enhancing indoor light if needed, running YuNet, liveness & SFace matching..."):
                                verify_res = backend.verify_and_mark_face_attendance(
                                    authenticated_student_id=user_id,
                                    submitted_student_id=user_id,
                                    session_id=sess_id,
                                    qr_payload=qr_payload,
                                    probe_frames=[frame1_bytes, cam_f2.getvalue()],
                                    stage2_grant=stage2_grant,
                                )

                            face_r = verify_res.get("face_result")
                            if face_r and face_r.get("annotated_image") is not None:
                                st.image(face_r["annotated_image"], caption="Biometric Analysis Result", width=340)

                            if verify_res["success"]:
                                st.session_state.pop(wifi_key, None)
                                st.session_state.pop(qr_key, None)
                                st.session_state.pop(liveness_frame1_key, None)
                                st.session_state.pop(attempts_key, None)
                                st.session_state[f"receipt_{sess_id}"] = verify_res.get("record")
                                st.success("Attendance Marked Successfully!")
                                st.balloons()
                                st.rerun()
                            else:
                                st.session_state[attempts_key] = attempts_used + 1
                                st.session_state.pop(liveness_frame1_key, None)
                                # Preserve Stage 2 QR verification across Stage 3 face retries & 10s QR rollovers!
                                # Clear only if the grant itself was explicitly revoked/invalidated or session ended.
                                if verify_res.get("error_code") in ("STAGE2_GRANT_INVALID", "STAGE2_GRANT_REVOKED", "SESSION_ENDED"):
                                    st.session_state.pop(qr_key, None)
                                st.error(verify_res["message"])

                with st.expander("📷 Camera Permission Denied or Recognition Failure? Safe Alternative Verification"):
                    with st.form(f"alt_ver_form_{sess_id}"):
                        alt_reason = st.selectbox(
                            "Reason:",
                            [
                                "Camera permission denied / hardware unavailable",
                                "Repeated lighting / face recognition failure despite presence in class",
                            ],
                        )
                        submit_alt = st.form_submit_button("Submit In-Class Verification Request to Faculty", use_container_width=True)
                    if submit_alt:
                        ok_m, m_msg = backend.submit_manual_verification_request(user_id, name, sess_id, alt_reason)
                        if ok_m:
                            st.info(m_msg)
                        else:
                            st.warning(m_msg)

# =========================================================================
# TAB 2: STUDENT PROFILE, AUTOMATIC SUBJECT BREAKDOWN & ELECTIVES/MINORS
# =========================================================================
with tab_subjects:
    minor_disp = selected_minor_stream or "Not Selected"
    html(f"""
    <div class="ae-profile-banner">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;">
            <div>
                <div style="font-size:11.5px; font-weight:700; color:#2C4D3B; text-transform:uppercase; letter-spacing:1.1px;">Student Academic Profile</div>
                <div style="font-size:20px; font-weight:800; color:#1E382B; margin-top:2px;">{name} <span style="font-size:14px; font-weight:600; color:#4E6355;">({roll_no})</span></div>
            </div>
            <div style="display:flex; flex-wrap:wrap; gap:8px;">
                <span class="ae-metric-pill pill-sage">🏫 {branch}</span>
                <span class="ae-metric-pill pill-sage">📅 {academic_year}</span>
                <span class="ae-metric-pill pill-sage">📘 Semester {semester}</span>
                <span class="ae-metric-pill pill-sage">🧩 Section {section}</span>
                <span class="ae-metric-pill pill-blue">📚 {len(enrolled_subjects_stats)} Enrolled Subjects</span>
            </div>
        </div>
        <div style="font-size:12.5px; color:#4E6355; margin-top:8px;">
            <b>Multidisciplinary Minor Stream:</b> {minor_disp} &nbsp;•&nbsp;
            <b>Curriculum:</b> {student_prof.get('curriculum_version') or 'IIITNR-BTech-v1'}
        </div>
    </div>
    """)

    hdr_l, hdr_r = st.columns([3.5, 1])
    with hdr_l:
        html("""
        <div style="margin-bottom:8px;">
            <h3 style="margin-bottom:2px; font-size:20px;">Subject Breakdown</h3>
            <p style="font-size:13px; color:#69786E; margin:0;">
                Automatically matched from the official IIITNR curriculum database for your Branch, Academic Year, and Semester.
            </p>
        </div>
        """)
    with hdr_r:
        if st.button("🔄 Refresh Curriculum", type="secondary", use_container_width=True):
            sync_out = backend.sync_student_curriculum_subjects(user_id)
            st.toast(f"Curriculum synced ({sync_out.get('total_compulsory_enrolled', 0)} subjects active).")
            st.rerun()

    # 1. Dynamic Subject Breakdown Cards
    if not enrolled_subjects_stats:
        empty_state(
            "📭",
            f"No Curriculum Configured for {academic_year} {branch} Sem {semester}",
            "Your branch/semester does not have active subjects configured in the official curriculum yet, or they have not been synced. Click 'Refresh Curriculum' or suggest a missing subject below.",
        )
    else:
        for sub in enrolled_subjects_stats:
            held = sub["total_held"]
            att = sub["attended"]
            pct = sub["percentage"]
            code_disp = sub.get("subject_code") or "TBD"
            credits_val = sub.get("credits")
            credits_disp = f" • {credits_val:g} Credits" if credits_val is not None else ""
            cat_disp = sub.get("subject_category") or ("Minor" if sub.get("minor_stream") else "Compulsory")
            minor_tag = f" ({sub['minor_stream']})" if sub.get("minor_stream") else ""
            loc_str = f" • 📍 {sub['location']}" if sub.get("location") else ""

            if held == 0 or pct is None:
                right_html = '<div style="font-size:13.5px; font-weight:700; color:#475569;">No attendance records yet</div><span class="ae-metric-pill pill-slate">No Records</span>'
                bar_width = 0
                bar_color = "#CBD8C8"
                foot_left = "0 attended / 0 classes held"
            else:
                is_safe = pct >= 75.0
                bar_width = min(100.0, pct)
                bar_color = "#2E7D32" if is_safe else "#D97706"
                pill = '<span class="ae-metric-pill pill-green">Safe</span>' if is_safe else '<span class="ae-metric-pill pill-amber">Warning</span>'
                right_html = f'<div style="font-size:23px; font-weight:800; color:#1E382B;">{pct}%</div>{pill}'
                foot_left = f"{att} attended / {held} classes held"

            html(f"""
            <div class="ae-subject-row">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; flex-wrap:wrap; gap:10px;">
                    <div>
                        <span style="font-size:11.5px; font-weight:700; color:#2C4D3B; letter-spacing:0.6px;">
                            {code_disp} • {cat_disp.upper()}{minor_tag}{credits_disp}{loc_str}
                        </span>
                        <div style="font-size:16.5px; font-weight:700; color:#1E382B; margin-top:2px;">{sub['subject_name']}</div>
                        <div style="font-size:12px; color:#69786E; margin-top:1px;">{sub['academic_year']} {sub['branch']} • Semester {sub['semester']}</div>
                    </div>
                    <div style="text-align:right;">{right_html}</div>
                </div>
                <div style="background:#E5EDE1; height:7px; border-radius:99px; overflow:hidden; margin-top:8px;">
                    <div style="background:{bar_color}; width:{bar_width}%; height:100%; border-radius:99px;"></div>
                </div>
                <div style="display:flex; justify-content:space-between; font-size:11.5px; color:#69786E; margin-top:5px;">
                    <span>{foot_left}</span>
                    <span>Requirement: ≥75%</span>
                </div>
            </div>
            """)

    st.divider()

    # 2. Update Academic Profile, Minor Stream & Electives, or Suggest Missing Subject
    c_sel, c_sug = st.columns([1.2, 1], gap="large")

    with c_sel:
        st.markdown("#### 🎓 Academic Profile, Minor & Electives")
        with st.expander(f"Edit Academic Class: {academic_year} • {branch} • Sem {semester} • Sec {section}"):
            active_branches = backend.get_active_branch_codes()
            with st.form("edit_stu_academic_class_form"):
                ep1, ep2, ep3 = st.columns(3)
                with ep1:
                    new_br = st.selectbox("Branch", active_branches, index=active_branches.index(branch) if branch in active_branches else 0)
                with ep2:
                    sem_opts = [str(i) for i in range(1, 9)]
                    new_sem = st.selectbox(
                        "Semester",
                        sem_opts,
                        index=sem_opts.index(semester) if semester in sem_opts else 4,
                        format_func=lambda s: f"Sem {s} ({backend.SEMESTER_TO_YEAR[s]})",
                    )
                with ep3:
                    secs = backend.get_configured_sections()
                    new_sec = st.selectbox("Section", secs, index=secs.index(section) if section in secs else 0)
                if st.form_submit_button("Save Class & Sync Curriculum", use_container_width=True):
                    ok_ac, ac_msg = backend.update_student_academic_class(user_id, new_br, new_sem, new_sec)
                    if ok_ac:
                        st.session_state.pop(sync_key, None)
                        st.success(ac_msg)
                        st.rerun()
                    else:
                        st.error(ac_msg)

        matching_official = backend.get_student_matching_official_subjects(user_id)
        optional_official = [s for s in matching_official if not s.get("is_compulsory")]
        minor_streams_list = [m["stream_name"] for m in backend.get_minor_streams(active_only=True)]

        with st.form("student_minor_electives_form"):
            st.caption("Compulsory official subjects sync automatically. Manage optional electives & Multidisciplinary Minor below:")
            minor_opts = ["Not Selected"] + minor_streams_list
            minor_idx = minor_opts.index(selected_minor_stream) if selected_minor_stream in minor_opts else 0
            chosen_minor_label = st.selectbox("Multidisciplinary Minor Stream", minor_opts, index=minor_idx)

            chosen_opt_ids = []
            if optional_official:
                st.markdown("**Optional / Elective Courses for your Semester:**")
                for sub in optional_official:
                    code_txt = sub.get("subject_code") or "TBD"
                    loc_label = f" • 📍 {sub['location']}" if sub.get("location") else ""
                    is_sel = st.checkbox(
                        f"**{sub['subject_name']}** ({code_txt} • {sub.get('subject_category', 'Elective')}{loc_label})",
                        value=bool(sub["selected"]),
                        key=f"stu_opt_sub_{sub['id']}",
                    )
                    if is_sel:
                        chosen_opt_ids.append(sub["id"])
            else:
                st.caption(f"No separate optional electives configured for {academic_year} {branch} Sem {semester}.")

            if st.form_submit_button("💾 Save Minor & Elective Preferences", type="primary", use_container_width=True):
                new_minor = None if chosen_minor_label == "Not Selected" else chosen_minor_label
                ok_save, save_msg = backend.save_student_electives_and_minor(user_id, chosen_opt_ids, minor_stream=new_minor)
                if ok_save:
                    st.success(save_msg)
                    st.rerun()
                else:
                    st.error(save_msg)

    with c_sug:
        st.markdown("#### 🔎 Missing a Subject?")
        if "show_suggest_form" not in st.session_state:
            st.session_state["show_suggest_form"] = False

        if st.button("Can't find your subject? Suggest a Subject", type="secondary", use_container_width=True):
            st.session_state["show_suggest_form"] = not st.session_state["show_suggest_form"]

        if st.session_state["show_suggest_form"]:
            active_branches = backend.get_active_branch_codes()
            with st.form("student_suggest_subject_form"):
                s_name = st.text_input("Subject Name *", placeholder="e.g. Quantum Computing")
                sc1, sc2 = st.columns(2)
                with sc1:
                    s_code = st.text_input("Subject Code (Optional)", placeholder="e.g. CS509")
                    s_br = st.selectbox("Branch *", active_branches, index=active_branches.index(branch) if branch in active_branches else 0)
                    s_sem = st.selectbox(
                        "Semester *",
                        [str(i) for i in range(1, 9)],
                        index=int(semester) - 1 if semester.isdigit() and 1 <= int(semester) <= 8 else 4,
                        format_func=lambda s: f"Sem {s} ({backend.SEMESTER_TO_YEAR[s]})",
                    )
                with sc2:
                    s_type = st.selectbox("Subject Type *", backend.SUBJECT_TYPES)
                    s_sec = st.selectbox("Section (Optional)", ["Optional (All Sections)"] + backend.get_configured_sections())
                s_notes = st.text_area("Additional Information (Optional)", placeholder="Faculty name, elective track, or syllabus notes...")

                if st.form_submit_button("Submit Suggestion for Admin Verification →", use_container_width=True):
                    ok_rq, _, rq_msg = backend.submit_subject_request(
                        student_id=user_id,
                        suggested_subject_name=s_name,
                        suggested_subject_code=s_code,
                        subject_type=s_type,
                        branch=s_br,
                        academic_year=backend.SEMESTER_TO_YEAR[s_sem],
                        semester=s_sem,
                        section=backend.normalize_section(s_sec),
                        additional_information=s_notes,
                    )
                    if ok_rq:
                        st.session_state["show_suggest_form"] = False
                        st.session_state["subject_suggest_success"] = rq_msg
                        st.rerun()
                    else:
                        st.error(rq_msg)

        if st.session_state.get("subject_suggest_success"):
            st.success(st.session_state.pop("subject_suggest_success"))

# =========================================================================
# TAB 3: MY SUBJECT REQUESTS (STATUS & ADMIN FEEDBACK)
# =========================================================================
with tab_requests:
    html("""
    <div style="margin-bottom:16px;">
        <h3 style="margin-bottom:4px; font-size:20px;">My Subject Requests</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Track your suggested subjects. Once verified by the Administrator, approved subjects automatically link to your profile.
        </p>
    </div>
    """)

    if not my_requests:
        st.info("You have not submitted any subject suggestions yet. Use 'Can't find your subject? Suggest a Subject' in the Subject Breakdown tab if a course is missing.")
    else:
        for req in my_requests:
            st_code = req["status"]
            if st_code == "PENDING":
                label = "PENDING – Waiting for Admin verification"
                pill_cls = "pill-amber"
                border_col = "#D97706"
            elif st_code == "APPROVED":
                label = "APPROVED – Subject has been verified"
                pill_cls = "pill-green"
                border_col = "#2E7D32"
            else:
                label = "REJECTED – Request was not approved"
                pill_cls = "pill-red"
                border_col = "#DC2626"

            rej_html = (
                f"<div style='margin-top:8px; padding:8px 12px; background:#FEF2F2; border-radius:8px; color:#991B1B; font-size:12.5px;'><b>Admin Rejection Reason:</b> {req['rejection_reason']}</div>"
                if st_code == "REJECTED" and req.get("rejection_reason") else ""
            )
            linked_html = (
                f"<div style='margin-top:6px; font-size:12px; color:#2E7D32;'><b>Linked Official Subject:</b> {req.get('approved_subject_code') or 'TBD'} — {req.get('approved_subject_name') or ''}</div>"
                if st_code == "APPROVED" and req.get("approved_subject_name") else ""
            )

            html(f"""
            <div class="ae-card" style="border-left:5px solid {border_col}; padding:16px 20px; margin-bottom:12px;">
                <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px;">
                    <div>
                        <div style="font-size:16px; font-weight:700; color:#1E382B;">
                            {req['suggested_subject_name']}
                            <span style="font-size:12px; color:#69786E;">({req.get('suggested_subject_code') or 'No code'} • {req.get('subject_type', 'Theory')})</span>
                        </div>
                        <div style="font-size:12px; color:#69786E; margin-top:2px;">
                            {req['academic_year']} {req['branch']} Sem {req['semester']} • Submitted: {str(req.get('created_at', ''))[:10]}
                        </div>
                        {linked_html}
                        {rej_html}
                    </div>
                    <span class="ae-metric-pill {pill_cls}">{label}</span>
                </div>
            </div>
            """)

# =========================================================================
# TAB 4: ATTENDANCE HISTORY & EXPORT
# =========================================================================
with tab_history:
    html("""
    <div style="margin-bottom:16px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Attendance Audit Log</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            All verified check-ins and records associated with your student ID.
        </p>
    </div>
    """)

    if not attendance_records:
        st.info("No attendance records found yet.")
    else:
        col_search, col_filter = st.columns([2, 1])
        with col_search:
            search_query = st.text_input("🔍 Search by course or method:", placeholder="e.g. Operating Systems")
        with col_filter:
            status_filter = st.selectbox("Filter Status:", ["All Records", "Present", "Absent", "Late"])

        filtered = attendance_records
        if search_query:
            filtered = [
                r for r in filtered
                if search_query.lower() in str(r.get("subject_name", "")).lower()
                or search_query.lower() in str(r.get("verification_method", "")).lower()
            ]
        if status_filter != "All Records":
            filtered = [r for r in filtered if str(r.get("status", "")).lower() == status_filter.lower()]

        table_rows = []
        for r in filtered:
            table_rows.append({
                "Subject / Course": r.get("subject_name", ""),
                "Verification Method": r.get("verification_method", ""),
                "Network IP": r.get("network_ip") or "-",
                "Date & Time": r.get("marked_at", "N/A"),
                "Status": str(r.get("status", "Present")).upper(),
            })

        df = pd.DataFrame(table_rows)
        st.dataframe(df, use_container_width=True, hide_index=True)

        csv_data = df.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="📥 Download My Attendance Log (CSV)",
            data=csv_data,
            file_name=f"attend_ease_{roll_no}_records.csv",
            mime="text/csv",
            use_container_width=False,
        )

# =========================================================================
# TAB 5: ENROLLED BIOMETRIC PROFILE & PRIVACY CONTROLS
# =========================================================================
with tab_face_profile:
    html("""
    <div style="margin-bottom:18px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Biometric Face Profile & Privacy Controls</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            We store only encrypted 128-D mathematical facial embeddings—never unnecessary photographs or exposed raw vectors.
        </p>
    </div>
    """)

    c_bio1, c_bio2 = st.columns(2, gap="large")
    with c_bio1:
        enrolled = face_status.get("enrolled", False)
        html(f"""
        <div class="ae-card">
            <div style="font-size:11px; font-weight:700; color:{'#2E7D32' if enrolled else '#D97706'}; letter-spacing:1px; text-transform:uppercase; margin-bottom:8px;">
                ● {'BIOMETRIC TEMPLATE ENROLLED' if enrolled else 'BIOMETRIC ENROLLMENT PENDING'}
            </div>
            <div style="font-size:14px; color:#1E382B; line-height:1.7;">
                <b>Student:</b> {name} ({roll_no})<br>
                <b>Model Version:</b> {face_status.get('model_version') or 'sface_2021dec_yunet_2023mar'}<br>
                <b>Enrollment Samples Combined:</b> {face_status.get('sample_count', 0)} frames<br>
                <b>Consent Status:</b> {face_status.get('consent_status', 'not_enrolled').replace('_', ' ').title()}<br>
                <b>Last Enrolled:</b> {face_status.get('enrolled_at') or 'Never'}
            </div>
        </div>
        """)

    with c_bio2:
        if st.button("📸 Enroll / Re-Enroll Face Biometrics →", type="primary", use_container_width=True):
            st.switch_page("pages/face_enrollment.py")

        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

        if "face_delete_feedback" in st.session_state:
            ok_df, msg_df = st.session_state.pop("face_delete_feedback")
            if ok_df:
                st.warning(msg_df)
            elif "no biometric profile" in str(msg_df).lower():
                st.info(msg_df)
            else:
                st.error(msg_df)

        if st.button("🗑️ Request Deletion of Biometric Data", use_container_width=True):
            ok_d, d_msg = backend.delete_student_biometric_data(user_id)
            st.session_state["face_delete_feedback"] = (ok_d, d_msg)
            st.rerun()
