"""
AttendEase - Dedicated Student Registration Page
Collects full academic details (including Year/Branch/Semester/Section),
validates uniqueness & password security, and redirects to Biometric Face Enrollment.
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
    "Create your verified student identity. Every account requires unique Roll Number, Email, and Biometric Face Enrollment.",
    "NEW STUDENT ONBOARDING",
    "🌿",
)

col_form, col_info = st.columns([1.45, 0.85], gap="large")

with col_form:
    html("""
    <div class="ae-card" style="padding:18px 22px; margin-bottom:14px;">
        <div style="font-weight:700; font-size:15px; color:#1E382B;">Step 1 of 2: Academic & Account Details</div>
        <div style="font-size:12.5px; color:#69786E; margin-top:3px;">
            Passwords are secured with salted PBKDF2-HMAC-SHA256 hashing. After submitting, you will enroll your facial biometric template.
        </div>
    </div>
    """)

    with st.form("full_student_registration_form"):
        c1, c2 = st.columns(2)
        with c1:
            full_name = st.text_input("Full Name *", placeholder="e.g. Priya Sharma")
            email = st.text_input("University Email Address *", placeholder="e.g. priya.sharma@university.edu")
            department = st.selectbox("Department *", ["CSE", "ECE", "DSAI", "Computer Science & Engineering"])
            semester = st.selectbox("Current Semester *", ["1", "2", "3", "4", "5", "6", "7", "8"], index=4)
            password = st.text_input("Password *", type="password", placeholder="Minimum 6 chars (letters + digits)")

        with c2:
            roll_number = st.text_input("College Roll Number / Student ID *", placeholder="e.g. 2026CS112")
            phone = st.text_input("Phone Number *", placeholder="e.g. +91 9876543210")
            branch = st.selectbox("Branch *", backend.BRANCHES)
            section = st.selectbox("Section *", backend.get_configured_sections())
            confirm_password = st.text_input("Confirm Password *", type="password", placeholder="Re-enter password")

        submitted = st.form_submit_button("Complete Registration & Continue to Face Scan →", use_container_width=True)

    if submitted:
        ok, new_user, msg = backend.register_student(
            full_name=full_name,
            roll_number=roll_number,
            email=email,
            phone=phone,
            department=department,
            branch=branch,
            semester=semester,
            section=section,
            password=password,
            confirm_password=confirm_password,
        )
        if ok:
            st.session_state["logged_in"] = True
            st.session_state["role"] = "student"
            st.session_state["user_id"] = new_user["id"]
            st.session_state["name"] = new_user["full_name"]
            st.session_state["email"] = new_user["email"]
            st.session_state["department"] = new_user["department"]
            st.session_state["branch"] = new_user["branch"]
            st.session_state["semester"] = new_user["semester"]
            st.session_state["section"] = new_user["section"]
            st.session_state["roll_no"] = new_user["roll_number"]
            st.success(msg)
            st.switch_page("pages/face_enrollment.py")
        else:
            st.error(msg)

with col_info:
    html("""
    <div class="ae-card">
        <h4 style="margin:0 0 12px 0; color:#1E382B;">🛡️ Security & Enrollment Flow</h4>
        <div style="font-size:13px; color:#4E6355; line-height:1.65;">
            <p><b>1. Exact Class Enrollment:</b> Your Branch, Semester (Year), and Section are bound to your student profile so only eligible sessions accept your check-in.</p>
            <p><b>2. Multi-Frame Face Enrollment:</b> Next, capture 3 live frames inside the face guide to build your encrypted 128-D SFace template.</p>
            <p><b>3. Zero Raw Photo Retention:</b> Only an encrypted mathematical embedding is stored in the database.</p>
        </div>
    </div>
    """)

    if st.button("← Back to Login Portal", use_container_width=True):
        st.switch_page("app.py")
