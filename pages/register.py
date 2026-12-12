"""
AttendEase - Dedicated Student Registration Page
Collects full academic details (Year, Branch, Semester, Section), dynamically loads
matching active subjects from the Admin-managed Official Subject Catalogue,
and redirects to Biometric Face Enrollment.
"""

import streamlit as st
from services.ui import apply_theme, hero, html
import backend

st.set_page_config(
    page_title="Student Registration | AttendEase",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

apply_theme()

if st.session_state.get("logged_in") and st.session_state.get("role") == "student":
    fp_status = backend.get_face_enrollment_status(st.session_state["user_id"])
    if fp_status.get("enrolled"):
        st.switch_page("pages/student.py")
    else:
        st.switch_page("pages/face_enrollment.py")

hero(
    "Student Registration Portal 🎓",
    "Create your verified student identity, select your official subjects for your class, and proceed to Face Enrollment.",
    "NEW STUDENT ONBOARDING",
    "🌿",
)

col_form, col_info = st.columns([1.5, 0.85], gap="large")

with col_form:
    html("""
    <div class="ae-card" style="padding:16px 22px; margin-bottom:14px;">
        <div style="font-weight:700; font-size:15px; color:#1E382B;">Step 1 of 2: Academic Details & Automatic Curriculum Match</div>
        <div style="font-size:12.5px; color:#69786E; margin-top:3px;">
            Select your Academic Year, Branch, and Semester. Your official compulsory curriculum subjects are assigned automatically on registration.
        </div>
    </div>
    """)

    # Dependent Academic Class Picker (outside form so curriculum preview refreshes immediately on change)
    active_branches = backend.get_active_branch_codes()
    c_yr, c_br, c_sem, c_sec = st.columns(4)
    with c_yr:
        acad_year = st.selectbox("Academic Year *", backend.ACADEMIC_YEARS, index=2, key="reg_yr")
    with c_br:
        branch = st.selectbox("Branch *", active_branches, key="reg_br")

    if st.session_state.get("reg_yr_sig") != acad_year:
        st.session_state["reg_yr_sig"] = acad_year
        st.session_state["reg_sem"] = backend.YEAR_TO_SEMESTERS[acad_year][0]

    with c_sem:
        semester = st.selectbox("Current Semester *", backend.YEAR_TO_SEMESTERS[acad_year], key="reg_sem")
    with c_sec:
        section = st.selectbox("Section *", backend.get_configured_sections(), key="reg_sec")

    with st.spinner("Loading official IIITNR curriculum for your branch and semester..."):
        preview = backend.get_curriculum_preview_for_class(acad_year, branch, semester)
        compulsory_subs = preview["compulsory"]
        optional_subs = preview["optional"]
        minor_streams = [m["stream_name"] for m in backend.get_minor_streams(active_only=True)]

    with st.form("full_student_registration_form"):
        st.markdown("##### 📚 Official Curriculum Subjects (Auto-Assigned)")
        if not compulsory_subs:
            st.info(f"No compulsory curriculum configured yet for {acad_year} {branch} Sem {semester}. You can suggest missing subjects from your dashboard right after registration.")
        else:
            pill_items = "".join(
                f"<span style='display:inline-flex; align-items:center; gap:6px; background:#EBF2E9; color:#1E382B; "
                f"border:1px solid #C8DAC4; border-radius:100px; padding:4px 11px; font-size:12px; font-weight:600; margin:3px 4px 3px 0;'>"
                f"{sub['subject_name']}"
                f"<span style='font-size:10.5px; color:#4E6355;'>({sub.get('subject_code') or 'TBD'})</span></span>"
                for sub in compulsory_subs
            )
            html(f"""
            <div style="background:#F8FBF7; border:1px solid #D8E4D5; border-radius:14px; padding:12px 14px; margin-bottom:10px;">
                <div style="font-size:12px; font-weight:700; color:#2C4D3B; margin-bottom:6px;">
                    {len(compulsory_subs)} Compulsory Course(s) for {acad_year} {branch} • Semester {semester}:
                </div>
                <div>{pill_items}</div>
            </div>
            """)

        selected_minor = None
        if int(semester) in (3, 4, 5, 6, 7) and minor_streams:
            minor_choice = st.selectbox(
                "Multidisciplinary Minor Stream (Optional)",
                ["None / Decide Later"] + minor_streams,
                help="Choose your minor stream if applicable, or configure it later from Student Dashboard.",
            )
            selected_minor = None if minor_choice == "None / Decide Later" else minor_choice

        selected_optional_ids = []
        if optional_subs:
            opt_labels = {
                f"{s['subject_name']} ({s.get('subject_category', 'Elective')})": s["id"]
                for s in optional_subs
            }
            chosen_opt_labels = st.multiselect(
                "Optional / Elective Courses (Select if applicable)",
                list(opt_labels.keys()),
            )
            selected_optional_ids = [opt_labels[lbl] for lbl in chosen_opt_labels]

        st.markdown("##### 👤 Personal & Credential Details")
        c1, c2 = st.columns(2)
        with c1:
            full_name = st.text_input("Full Name *", placeholder="e.g. Priya Sharma")
            email = st.text_input("University Email Address *", placeholder="e.g. priya.sharma@university.edu")
            password = st.text_input("Password *", type="password", placeholder="Minimum 6 chars (letters + digits)")
        with c2:
            roll_number = st.text_input("College Roll Number / Student ID *", placeholder="e.g. 2026CS112")
            phone = st.text_input("Phone Number *", placeholder="e.g. +91 9876543210")
            confirm_password = st.text_input("Confirm Password *", type="password", placeholder="Re-enter password")

        submitted = st.form_submit_button("Complete Registration & Continue to Face Scan →", use_container_width=True)

    if submitted:
        ok, new_user, msg = backend.register_student(
            full_name=full_name,
            roll_number=roll_number,
            email=email,
            phone=phone,
            department=branch,
            branch=branch,
            semester=semester,
            section=section,
            password=password,
            confirm_password=confirm_password,
            academic_year=acad_year,
            selected_subject_ids=selected_optional_ids,
            selected_minor_stream=selected_minor,
        )
        if ok:
            if new_user.get("email_confirmation_pending"):
                st.success(msg)
                st.info("Your profile has been permanently saved. Please verify your email link and sign in via Account Login to enroll your face.")
            else:
                st.session_state["logged_in"] = True
                st.session_state["role"] = "student"
                st.session_state["user_id"] = new_user["id"]
                st.session_state["auth_user_id"] = new_user.get("auth_user_id") or new_user["id"]
                st.session_state["name"] = new_user["full_name"]
                st.session_state["email"] = new_user["email"]
                st.session_state["department"] = new_user["department"]
                st.session_state["branch"] = new_user["branch"]
                st.session_state["academic_year"] = new_user["academic_year"]
                st.session_state["semester"] = new_user["semester"]
                st.session_state["section"] = new_user["section"]
                st.session_state["roll_no"] = new_user["roll_number"]
                if new_user.get("supa_access_token"):
                    st.session_state["supa_access_token"] = new_user["supa_access_token"]
                if new_user.get("supa_refresh_token"):
                    st.session_state["supa_refresh_token"] = new_user["supa_refresh_token"]
                backend.restore_supabase_session(st.session_state)
                st.success(msg)
                st.switch_page("pages/face_enrollment.py")
        else:
            st.error(msg)

with col_info:
    html("""
    <div class="ae-card">
        <h4 style="margin:0 0 12px 0; color:#1E382B;">🛡️ Automatic Curriculum & Biometrics</h4>
        <div style="font-size:13px; color:#4E6355; line-height:1.65;">
            <p><b>1. Automatic Subject Sync:</b> Compulsory subjects matching your Branch, Year, and Semester are fetched and linked automatically from the official IIITNR catalogue.</p>
            <p><b>2. Separate Minor & Electives:</b> Multidisciplinary minors and electives are kept separate so optional tracks never clutter mandatory subjects.</p>
            <p><b>3. Encrypted Biometrics:</b> After registration, enroll your 128-D face template to unlock live attendance verification.</p>
        </div>
    </div>
    """)

    if st.button("← Back to Login Portal", type="secondary", use_container_width=True):
        st.switch_page("app.py")
