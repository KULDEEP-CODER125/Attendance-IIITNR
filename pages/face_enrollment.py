"""
AttendEase - Biometric Face Enrollment Page
Guides the registered student through explicit biometric consent, positioning instructions,
multi-frame YuNet face quality validation, SFace 128-D template generation, and encrypted storage.
"""

import streamlit as st
from services.ui import apply_theme, hero, sidebar, html
import backend
import services.face_service as face_service

st.set_page_config(
    page_title="Face Enrollment | AttendEase",
    page_icon="🌿",
    layout="wide",
)

apply_theme()

# Auth protection
if not st.session_state.get("logged_in"):
    st.switch_page("app.py")

if st.session_state.get("role") != "student":
    st.error("Only registered student accounts can enroll student face biometrics.")
    if st.button("Return to Login"):
        st.switch_page("app.py")
    st.stop()

user_id = st.session_state.get("user_id")
name = st.session_state.get("name", "Student")
email = st.session_state.get("email", "")
roll_no = st.session_state.get("roll_no", "")
backend.restore_supabase_session(st.session_state)

sidebar("student", name, email)

hero(
    f"Biometric Face Enrollment — {name}",
    f"Roll No: <b>{roll_no}</b> • Enroll your 128-D encrypted facial template using multi-frame live capture.",
    "STEP 2 OF 2 • FACE REGISTRATION",
    "📸",
)

# Current enrollment metadata (never exposes embeddings)
face_status = backend.get_face_enrollment_status(user_id)
frames_key = f"enroll_frames_{user_id}"
if frames_key not in st.session_state:
    st.session_state[frames_key] = []

captured_frames = st.session_state[frames_key]
required_frames = face_service.REQUIRED_ENROLLMENT_FRAMES

if st.session_state.get("face_enroll_success_msg"):
    st.success(st.session_state.pop("face_enroll_success_msg"))
if "face_delete_feedback" in st.session_state:
    ok_df, msg_df = st.session_state.pop("face_delete_feedback")
    if ok_df:
        st.warning(msg_df)
    else:
        st.error(msg_df)

col_left, col_right = st.columns([1.25, 1], gap="large")

with col_left:
    # Explicit Biometric Consent & Privacy Notice
    html("""
    <div class="ae-card" style="background:#F8FBF7; border-color:#C8D9C5;">
        <div style="font-weight:800; font-size:15.5px; color:#1E382B; margin-bottom:6px;">
            🔒 Biometric Data Consent & Privacy Notice
        </div>
        <p style="font-size:12.8px; color:#4E6355; line-height:1.6; margin:0;">
            <b>Why we collect face data:</b> Your facial geometry is used solely to confirm your live presence in class and prevent proxy attendance.<br>
            <b>How it is stored:</b> We extract a 128-dimensional numerical template (SFace model), encrypt it with AES/Fernet authenticated encryption,
            and discard raw camera frames without storing unnecessary photos.<br>
            <b>Your rights:</b> You may delete your biometric template at any time below or from your Student Dashboard.
        </p>
    </div>
    """)

    consent_checked = st.checkbox(
        "I understand and give explicit consent to extract and encrypt my facial embedding for attendance verification.",
        value=bool(face_status.get("enrolled")),
        key="chk_biometric_consent",
    )

    # Instructions & Visual Oval Guide Banner
    html(f"""
    <div class="ae-card" style="padding:18px 22px;">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <span style="font-weight:700; font-size:15px; color:#1E382B;">Multi-Frame Camera Capture ({len(captured_frames)}/{required_frames} Suitable Frames)</span>
            <span class="ae-metric-pill {'pill-green' if len(captured_frames) >= required_frames else 'pill-amber'}">
                {'Ready to Enroll' if len(captured_frames) >= required_frames else f'Need {required_frames - len(captured_frames)} more'}
            </span>
        </div>
        <ul style="font-size:12.8px; color:#4E6355; margin:0 0 10px 18px; line-height:1.6;">
            <li><b>Look directly at the camera</b> and center your face inside the oval guide.</li>
            <li><b>Keep your face clearly visible</b> — remove sunglasses, masks, or hats.</li>
            <li><b>Ensure sufficient, even lighting</b> on your face (avoid strong backlighting).</li>
            <li><b>Multiple frames required:</b> Capture {required_frames} frames with subtle natural head alignment (front, slight turn, front).</li>
        </ul>
    </div>
    """)

    if not consent_checked:
        st.info("Please accept the Biometric Data Consent checkbox above to activate the live camera.")
    else:
        frame_prompts = [
            "Frame 1 of 3: Look straight at the camera inside the oval guide.",
            "Frame 2 of 3: Slightly turn/tilt your head (~5-10 degrees) while keeping both eyes visible.",
            "Frame 3 of 3: Look directly at the camera again to finalize your biometric template.",
        ]
        current_idx = min(len(captured_frames), required_frames - 1)
        st.caption(f"📷 **{frame_prompts[current_idx]}**")

        html("""
        <div class="biometric-frame" style="margin-bottom:8px;">
            <span class="biometric-badge">Align Your Face Inside the Center Guide</span>
            <div style="font-size:11.5px; color:#4E6355;">
                Live YuNet detector verifies single-face visibility, lighting & sharpness before accepting each frame.
            </div>
        </div>
        """)
        cam_img = st.camera_input(
            f"Capture Enrollment Frame #{len(captured_frames) + 1}",
            key=f"enroll_cam_{len(captured_frames)}",
        )

        if cam_img is not None:
            with st.spinner("Detecting face, checking quality, and extracting 128-D SFace features..."):
                res = face_service.validate_enrollment_frame(cam_img, require_centered=True)

            if res["annotated_image"] is not None:
                st.image(res["annotated_image"], caption=res["message"], width=360)

            if res["ok"]:
                # Check if this exact snapshot already processed in current step
                if len(captured_frames) < required_frames:
                    # Keep only embedding + lightweight validation metadata (raw bytes not saved to disk)
                    captured_frames.append(res)
                    st.session_state[frames_key] = captured_frames
                    st.success(f"Frame {len(captured_frames)}/{required_frames} accepted! ({res['metrics']})")
                    st.rerun()
            else:
                st.error(f"Frame Rejected ({res.get('error_code')}): {res['message']}")

        c_act1, c_act2 = st.columns(2)
        with c_act1:
            if st.button("🔄 Reset Captured Frames", use_container_width=True):
                st.session_state[frames_key] = []
                st.rerun()

        with c_act2:
            can_enroll = len(captured_frames) >= required_frames
            if st.button(
                "✅ Finalize & Save Encrypted Face Template",
                type="primary",
                disabled=not can_enroll,
                use_container_width=True,
            ):
                with st.spinner("Building consistent multi-frame template and encrypting biometrics..."):
                    ok_t, template_vec, consistency, t_msg = face_service.build_enrollment_template(captured_frames)
                    if not ok_t:
                        st.error(t_msg)
                    else:
                        saved, s_msg = backend.enroll_student_face(
                            student_id=user_id,
                            template_embedding=template_vec,
                            sample_count=len(captured_frames),
                            consent_granted=bool(consent_checked),
                        )
                        if saved:
                            # Purge raw temporary frame objects from memory immediately
                            st.session_state[frames_key] = []
                            st.success("Face Registration Successful!")
                            st.balloons()
                            st.session_state["just_enrolled_face"] = True
                            st.switch_page("pages/student.py")
                        else:
                            st.error(s_msg)

with col_right:
    enrolled = face_status.get("enrolled", False)
    status_pill = '<span class="ae-metric-pill pill-green">ENROLLED & ENCRYPTED</span>' if enrolled else '<span class="ae-metric-pill pill-amber">PENDING ENROLLMENT</span>'

    html(f"""
    <div class="ae-card">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <span style="font-weight:700; font-size:15px; color:#1E382B;">Biometric Profile Status</span>
            {status_pill}
        </div>
        <div style="font-size:13px; color:#4E6355; line-height:1.7;">
            <b>Student:</b> {name}<br>
            <b>Roll Number:</b> {roll_no}<br>
            <b>Model Pipeline:</b> {face_status.get('model_version') or face_service.MODEL_VERSION}<br>
            <b>Consent Status:</b> {face_status.get('consent_status', 'not_enrolled').replace('_', ' ').title()}<br>
            <b>Enrolled At:</b> {face_status.get('enrolled_at') or 'Not yet enrolled'}<br>
            <b>Template Protection:</b> Fernet AES/HMAC Encrypted (Embeddings never exposed to UI)
        </div>
    </div>
    """)

    # Progress indicator across frames
    prog_val = min(1.0, len(captured_frames) / float(required_frames))
    st.progress(prog_val, text=f"Enrollment Frames Collected: {len(captured_frames)} / {required_frames}")

    if enrolled:
        if st.button("Proceed to Student Dashboard →", type="primary", use_container_width=True):
            st.switch_page("pages/student.py")

    st.divider()

    with st.expander("🗑️ Biometric Privacy Controls & Data Deletion"):
        st.caption(
            "You may revoke biometric consent and permanently delete your stored facial embedding template at any time."
        )
        if st.button("Request Deletion of Biometric Data", use_container_width=True):
            ok_d, d_msg = backend.delete_student_biometric_data(user_id)
            st.session_state[frames_key] = []
            st.session_state["face_delete_feedback"] = (ok_d, d_msg)
            st.rerun()
