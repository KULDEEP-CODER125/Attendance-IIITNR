"""
AttendEase - Smart Attendance Management System
Elevated Botanical Login, Student Registration & Faculty Onboarding Portal
"""

import importlib
import streamlit as st
import services.ui as _ui_mod
if not hasattr(_ui_mod, "clear_attendance_verification_state"):
    importlib.reload(_ui_mod)
from services.ui import apply_theme, clear_attendance_verification_state, html
import backend

st.set_page_config(
    page_title="AttendEase | Smart Attendance",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

apply_theme()


def _activate_authenticated_session(user_data):
    """Stores server-authenticated identity and credentials for this Streamlit session."""
    clear_attendance_verification_state()
    for auth_key in ("demo_admin_key", "supa_access_token", "supa_refresh_token", "supabase"):
        st.session_state.pop(auth_key, None)
    st.session_state["logged_in"] = True
    st.session_state["role"] = user_data["role"]
    st.session_state["user_id"] = user_data["id"]
    st.session_state["auth_user_id"] = user_data.get("auth_user_id") or user_data["id"]
    st.session_state["name"] = user_data["name"]
    st.session_state["email"] = user_data["email"]
    st.session_state["department"] = user_data.get("department", "CSE")
    st.session_state["branch"] = user_data.get("branch", user_data.get("department", "CSE"))
    st.session_state["academic_year"] = user_data.get("academic_year", "3rd Year")
    st.session_state["semester"] = str(user_data.get("semester", "5"))
    st.session_state["roll_no"] = user_data.get("roll_no", "")
    st.session_state["section"] = user_data.get("section", "A")
    if user_data.get("approval_status"):
        st.session_state["approval_status"] = user_data["approval_status"]
    if user_data.get("supa_access_token"):
        st.session_state["supa_access_token"] = user_data["supa_access_token"]
    if user_data.get("supa_refresh_token"):
        st.session_state["supa_refresh_token"] = user_data["supa_refresh_token"]
    if user_data.get("demo_admin_key"):
        st.session_state["demo_admin_key"] = user_data["demo_admin_key"]
    backend.restore_supabase_session(st.session_state)

supabase = backend.restore_supabase_session(st.session_state)
if supabase is not None:
    st.session_state["supabase"] = supabase

# Route to dashboard if already authenticated
if st.session_state.get("logged_in"):
    role = st.session_state.get("role")
    if role == "student":
        st.switch_page("pages/student.py")
    elif role == "faculty":
        st.switch_page("pages/faculty.py")
    elif role == "admin":
        st.switch_page("pages/admin.py")

st.markdown("""
<style>
@keyframes orbGlow {
    0%, 100% { opacity: 0.25; transform: scale(1); }
    50% { opacity: 0.45; transform: scale(1.08); }
}

.hero-banner-box {
    background: linear-gradient(145deg, #162C21 0%, #224332 50%, #2E5842 100%);
    border-radius: 28px;
    padding: 46px 42px;
    color: white;
    position: relative;
    overflow: hidden;
    min-height: 590px;
    box-shadow: 0 24px 60px -12px rgba(22, 44, 33, 0.35);
    border: 1px solid rgba(255, 255, 255, 0.08);
}

.hero-orb-1 {
    position: absolute;
    width: 280px;
    height: 280px;
    right: -80px;
    top: -80px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(126, 161, 114, 0.35) 0%, rgba(126, 161, 114, 0) 70%);
    animation: orbGlow 8s ease-in-out infinite;
    pointer-events: none;
}

.hero-orb-2 {
    position: absolute;
    width: 220px;
    height: 220px;
    left: -60px;
    bottom: -60px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(216, 228, 213, 0.2) 0%, rgba(216, 228, 213, 0) 70%);
    animation: orbGlow 6s ease-in-out infinite reverse;
    pointer-events: none;
}

.hero-feature-card {
    background: rgba(255, 255, 255, 0.08);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 18px;
    padding: 16px 18px;
    transition: all 0.25s ease;
}

.hero-feature-card:hover {
    background: rgba(255, 255, 255, 0.12);
    transform: translateY(-3px);
}
</style>
""", unsafe_allow_html=True)

# ---------------- TOP NAVIGATION BAR ----------------
html("""
<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:28px;">
    <div style="display:flex; align-items:center; gap:12px;">
        <span style="font-size:32px; filter: drop-shadow(0 4px 10px rgba(46,125,50,0.2));">🌿</span>
        <div>
            <span style="font-size:25px; font-weight:800; color:#162C21; letter-spacing:-0.5px;">AttendEase</span>
            <span style="font-size:11px; font-weight:700; letter-spacing:1.8px; color:#69786E; margin-left:8px; text-transform:uppercase;">Smart Attendance</span>
        </div>
    </div>
    <div style="display:flex; align-items:center; gap:12px;">
        <div style="display:inline-flex; align-items:center; gap:6px; background:#EBF2E9; border:1px solid #C8D9C5; padding:5px 14px; border-radius:100px;">
            <span class="pulsing-dot"></span>
            <span style="font-size:11.5px; font-weight:700; color:#2E7D32;">SFace Biometrics & 10s QR Active</span>
        </div>
    </div>
</div>
""")

# ---------------- MAIN 2-COLUMN HERO & LOGIN ----------------
left_col, right_col = st.columns([1.05, 0.95], gap="large")

with left_col:
    html("""
    <div class="hero-banner-box">
        <div class="hero-orb-1"></div>
        <div class="hero-orb-2"></div>

        <div style="display:inline-flex; align-items:center; gap:6px; padding:5px 14px;
                    background:rgba(255,255,255,0.12); border:1px solid rgba(255,255,255,0.2);
                    border-radius:100px; font-size:11px; letter-spacing:2px; font-weight:700;
                    color:#E2EDE0; text-transform:uppercase; margin-bottom:22px;">
            ✦ INTELLIGENT CLASSROOM PRESENCE
        </div>

        <h1 style="color:#FFFFFF !important; font-size:44px !important; line-height:1.15; font-weight:700; margin:0 0 16px 0 !important;">
            Attendance,<br><span style="color:#A7CCA2;">made effortless.</span>
        </h1>

        <p style="color:#DDE8DA; font-size:15px; line-height:1.75; max-width:440px; margin-bottom:30px;">
            A privacy-first campus platform connecting students, faculty, and university administrators with encrypted
            128-D facial embeddings, Academic Wi-Fi checks, and 10-second dynamic QR codes.
        </p>

        <div style="display:grid; grid-template-columns: 1fr 1fr; gap:14px; margin-bottom:32px;">
            <div class="hero-feature-card">
                <div style="font-size:22px; margin-bottom:6px;">📸</div>
                <div style="font-weight:700; font-size:14px; color:#FFFFFF;">SFace Embeddings</div>
                <div style="font-size:12px; color:#C8D9C5; margin-top:3px; line-height:1.4;">
                    Encrypted multi-frame face templates with anti-spoof liveness.
                </div>
            </div>
            <div class="hero-feature-card">
                <div style="font-size:22px; margin-bottom:6px;">📚</div>
                <div style="font-weight:700; font-size:14px; color:#FFFFFF;">Multi-Class Faculty</div>
                <div style="font-size:12px; color:#C8D9C5; margin-top:3px; line-height:1.4;">
                    Teach multiple subjects across CSE, ECE, DSAI & optional sections.
                </div>
            </div>
            <div class="hero-feature-card">
                <div style="font-size:22px; margin-bottom:6px;">⚡</div>
                <div style="font-weight:700; font-size:14px; color:#FFFFFF;">10s Dynamic QR</div>
                <div style="font-size:12px; color:#C8D9C5; margin-top:3px; line-height:1.4;">
                    HMAC-signed rotating tokens prevent proxy screenshots.
                </div>
            </div>
            <div class="hero-feature-card">
                <div style="font-size:22px; margin-bottom:6px;">🛡️</div>
                <div style="font-weight:700; font-size:14px; color:#FFFFFF;">Admin Approval</div>
                <div style="font-size:12px; color:#C8D9C5; margin-top:3px; line-height:1.4;">
                    Role-guarded faculty verification & college-wide audit reports.
                </div>
            </div>
        </div>

        <div style="font-size:11.5px; color:#B4CDB1; letter-spacing:1px; display:flex; align-items:center; gap:8px;">
            <span>🔒 FERNET BIOMETRIC ENCRYPTION</span>
            <span>•</span>
            <span>PBKDF2 AUTH</span>
        </div>
    </div>
    """)

with right_col:
    html("""
    <div style="text-align:center; margin-bottom:20px;">
        <div style="font-size:40px; margin-bottom:4px;">🌱</div>
        <h2 style="font-size:30px; font-weight:700; color:#162C21; margin:0 0 4px 0;">Welcome back</h2>
        <p style="font-size:14px; color:#69786E; margin:0;">Sign in, test demo portals, or register a new student/faculty account</p>
    </div>
    """)

    tab_demo, tab_account, tab_register = st.tabs([
        "⚡ 1-Click Fast Demo",
        "🔐 Account Login",
        "✨ Register Account",
    ])

    # =========================================================================
    # TAB 1: 1-CLICK INSTANT DEMO ACCESS
    # =========================================================================
    with tab_demo:
        if backend.is_supabase_active():
            html("""
            <div style="background:#F6FAF5; border:1px solid #C8D9C5; border-radius:16px; padding:14px 16px; margin:10px 0 14px 0;">
                <div style="font-size:13px; font-weight:700; color:#162C21; margin-bottom:3px;">
                    🔐 Supabase Demo Admin Access
                </div>
                <p style="font-size:12px; color:#4E6355; margin:0; line-height:1.45;">
                    Enter the private key supplied by the app owner. The server validates it for each protected faculty action.
                </p>
            </div>
            """)
        else:
            html("""
            <div style="background:#F6FAF5; border:1px solid #C8D9C5; border-radius:16px; padding:14px 16px; margin:10px 0 14px 0;">
                <div style="font-size:13px; font-weight:700; color:#162C21; margin-bottom:3px;">
                    🚀 Instant Test Mode (No Password Needed)
                </div>
                <p style="font-size:12px; color:#4E6355; margin:0; line-height:1.45;">
                    Jump into Student, Faculty, or Admin dashboards immediately, or use the Register tab for full onboarding.
                </p>
            </div>
            """)

        c_demo_stu, c_demo_fac = st.columns(2, gap="medium")

        with c_demo_stu:
            enrolled_students = backend.get_all_enrolled_students()
            stu_options = {f"{s['name']} ({s['roll_no']})": s for s in enrolled_students[:10]}
            chosen_stu_label = st.selectbox("Select Student Profile:", list(stu_options.keys()), key="sel_demo_stu")
            sel_s = stu_options[chosen_stu_label]

            face_badge = "Face Enrolled ✅" if sel_s.get("face_enrolled") else "Needs Face Enrollment"
            html(f"""
            <div style="background:#FFFFFF; border:1px solid #DFE6DC; border-radius:18px; padding:14px; text-align:center; box-shadow:0 6px 18px rgba(30,56,43,0.04); margin-bottom:10px;">
                <div style="font-size:28px; margin-bottom:4px;">🎓</div>
                <div style="font-weight:700; font-size:14.5px; color:#162C21;">{sel_s['name']}</div>
                <div style="font-size:11.5px; color:#69786E;">{sel_s.get('academic_year', '3rd Year')} {sel_s.get('branch', 'CSE')} • Sec {sel_s.get('section', 'A')}</div>
                <div style="font-size:11px; color:#2E7D32; font-weight:600; margin-top:4px; background:#EBF2E9; border-radius:100px; padding:2px 8px; display:inline-block;">{face_badge}</div>
            </div>
            """)

            if st.button(f"Enter as {sel_s['name'].split()[0]} →", key="btn_demo_student", use_container_width=True):
                clear_attendance_verification_state()
                backend.sync_student_curriculum_subjects(sel_s["id"])
                fresh_prof = backend.get_student_profile(sel_s["id"])
                st.session_state["logged_in"] = True
                st.session_state["role"] = "student"
                st.session_state["user_id"] = sel_s["id"]
                st.session_state["name"] = fresh_prof.get("name") or sel_s["name"]
                st.session_state["email"] = fresh_prof.get("email") or sel_s["email"]
                st.session_state["roll_no"] = fresh_prof.get("roll_no") or sel_s["roll_no"]
                st.session_state["department"] = fresh_prof.get("department") or sel_s.get("department") or "CSE"
                st.session_state["branch"] = fresh_prof.get("branch") or sel_s.get("branch") or "CSE"
                st.session_state["academic_year"] = fresh_prof.get("academic_year") or sel_s.get("academic_year") or "3rd Year"
                st.session_state["semester"] = str(fresh_prof.get("semester") or sel_s.get("semester") or "5")
                st.session_state["section"] = fresh_prof.get("section") or sel_s.get("section") or "A"
                st.switch_page("pages/student.py")

        with c_demo_fac:
            html("""
            <div style="background:#FFFFFF; border:1px solid #DFE6DC; border-radius:18px; padding:16px; text-align:center; box-shadow:0 6px 18px rgba(30,56,43,0.04); margin-bottom:10px;">
                <div style="font-size:28px; margin-bottom:4px;">👨‍🏫</div>
                <div style="font-weight:700; font-size:14.5px; color:#162C21;">Faculty Profile</div>
                <div style="font-size:12px; color:#69786E;">Dr. Marcus Vance</div>
                <div style="font-size:11px; color:#1E382B; font-weight:600; margin-top:4px; background:#E2EDE0; border-radius:100px; padding:2px 8px; display:inline-block;">APPROVED • CSE</div>
            </div>
            """)

            if st.button("Enter as Faculty →", key="btn_demo_faculty", use_container_width=True):
                st.session_state["logged_in"] = True
                st.session_state["role"] = "faculty"
                st.session_state["user_id"] = "fac_01"
                st.session_state["name"] = "Dr. Marcus Vance"
                st.session_state["email"] = "m.vance@university.edu"
                st.session_state["department"] = "CSE"
                st.switch_page("pages/faculty.py")

        st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)
        if backend.is_supabase_active():
            with st.form("supabase_demo_admin_login_form"):
                demo_admin_credential = st.text_input(
                    "Private Demo Admin Key",
                    type="password",
                    placeholder="Enter the private key provided by the app owner",
                    help="Validated on the server. The key is not embedded in the page.",
                )
                demo_admin_submit = st.form_submit_button(
                    "🏛️ Open Faculty Management", type="primary", use_container_width=True
                )

            if demo_admin_submit:
                if not demo_admin_credential:
                    st.error("Enter the private Demo Admin Key.")
                else:
                    ok_demo, demo_user, demo_msg = backend.authenticate_user(
                        "admin@university.edu", demo_admin_credential
                    )
                    if ok_demo and demo_user and demo_user.get("role") == "admin" and demo_user.get("demo_admin_key"):
                        _activate_authenticated_session(demo_user)
                        st.switch_page("pages/admin.py")
                    else:
                        st.error(demo_msg or "Demo Admin authorization failed.")
        else:
            if st.button("🏛️ Enter as University Administrator →", key="btn_demo_admin", use_container_width=True):
                st.session_state["logged_in"] = True
                st.session_state["role"] = "admin"
                st.session_state["user_id"] = "admin_01"
                st.session_state["name"] = "University Administrator"
                st.session_state["email"] = "admin@university.edu"
                st.switch_page("pages/admin.py")

    # =========================================================================
    # TAB 2: ACCOUNT LOGIN
    # =========================================================================
    with tab_account:
        if backend.is_supabase_active():
            html("""
            <div style="background:#F6FAF5; border:1px solid #C8D9C5; border-radius:14px; padding:12px 16px; margin:8px 0 16px 0;">
                <div style="font-size:12px; font-weight:700; color:#162C21; margin-bottom:4px;">🔐 Supabase Account Login</div>
                <div style="font-size:11px; color:#4E6355; line-height:1.6;">
                    Use your Supabase Auth credentials. Admin access requires the signed-in Auth user UUID to have the <code>admin</code> role in <code>public.user_roles</code>. For a demo Admin, use <code>admin@university.edu</code> with the private <code>ATTENDEASE_DEMO_ADMIN_KEY</code> configured by the app owner.
                </div>
            </div>
            """)
        else:
            html("""
            <div style="background:#F6FAF5; border:1px solid #C8D9C5; border-radius:14px; padding:12px 16px; margin:8px 0 16px 0;">
                <div style="font-size:12px; font-weight:700; color:#162C21; margin-bottom:4px;">🔑 Sample Portal Credentials:</div>
                <div style="font-size:11px; color:#4E6355; line-height:1.6;">
                    • <b>Student (Alex):</b> <code>alex.rivera@university.edu</code> / <code>alex123</code><br>
                    • <b>Approved Faculty:</b> <code>m.vance@university.edu</code> / <code>faculty123</code><br>
                    • <b>University Admin:</b> <code>admin@university.edu</code> / <code>admin123</code>
                </div>
            </div>
            """)

        with st.form("account_login_form"):
            st.markdown("<div style='font-size:13px; font-weight:700; color:#162C21; margin-bottom:4px;'>Email Address</div>", unsafe_allow_html=True)
            email = st.text_input("Email", placeholder="e.g. name@university.edu", label_visibility="collapsed")

            st.markdown("<div style='font-size:13px; font-weight:700; color:#162C21; margin-top:10px; margin-bottom:4px;'>Password</div>", unsafe_allow_html=True)
            password = st.text_input("Password", type="password", placeholder="Enter your account password", label_visibility="collapsed")

            submit_login = st.form_submit_button("Sign In to Workspace →", use_container_width=True)

        if submit_login:
            if not email.strip() or not password:
                st.warning("Please provide your registered email and password.")
            else:
                ok, user_data, msg = backend.authenticate_user(email.strip(), password)
                if ok:
                    clear_attendance_verification_state()
                    for auth_key in ("demo_admin_key", "supa_access_token", "supa_refresh_token", "supabase"):
                        st.session_state.pop(auth_key, None)
                    st.session_state["logged_in"] = True
                    st.session_state["role"] = user_data["role"]
                    st.session_state["user_id"] = user_data["id"]
                    st.session_state["auth_user_id"] = user_data.get("auth_user_id") or user_data["id"]
                    st.session_state["name"] = user_data["name"]
                    st.session_state["email"] = user_data["email"]
                    st.session_state["department"] = user_data.get("department", "CSE")
                    st.session_state["branch"] = user_data.get("branch", user_data.get("department", "CSE"))
                    st.session_state["academic_year"] = user_data.get("academic_year", "3rd Year")
                    st.session_state["semester"] = str(user_data.get("semester", "5"))
                    st.session_state["roll_no"] = user_data.get("roll_no", "")
                    st.session_state["section"] = user_data.get("section", "A")
                    if user_data.get("approval_status"):
                        st.session_state["approval_status"] = user_data["approval_status"]
                    if user_data.get("supa_access_token"):
                        st.session_state["supa_access_token"] = user_data["supa_access_token"]
                    if user_data.get("supa_refresh_token"):
                        st.session_state["supa_refresh_token"] = user_data["supa_refresh_token"]
                    if user_data.get("demo_admin_key"):
                        st.session_state["demo_admin_key"] = user_data["demo_admin_key"]
                    backend.restore_supabase_session(st.session_state)

                    st.success(f"Welcome back, {user_data['name']}!")
                    if user_data["role"] == "student":
                        if not user_data.get("face_enrolled"):
                            st.switch_page("pages/face_enrollment.py")
                        else:
                            st.switch_page("pages/student.py")
                    elif user_data["role"] == "faculty":
                        st.switch_page("pages/faculty.py")
                    else:
                        st.switch_page("pages/admin.py")
                else:
                    st.error(msg)

    # =========================================================================
    # TAB 3: REGISTRATION HUB (STUDENT & FACULTY)
    # =========================================================================
    with tab_register:
        html("""
        <div style="font-size:13.5px; font-weight:700; color:#162C21; margin:8px 0 4px 0;">
            Create a New Student or Faculty Account
        </div>
        <p style="font-size:12px; color:#69786E; margin-bottom:10px;">
            Students proceed directly to Biometric Face Enrollment. Faculty select multiple Teaching Assignments across branches & years.
        </p>
        """)

        c_reg_nav1, c_reg_nav2 = st.columns(2)
        with c_reg_nav1:
            if st.button("🎓 Full Student Registration →", type="secondary", use_container_width=True):
                st.switch_page("pages/register.py")
        with c_reg_nav2:
            if st.button("👨‍🏫 Faculty Registration & Subjects →", type="secondary", use_container_width=True):
                st.session_state["fac_reg_step"] = 1
                st.switch_page("pages/faculty_register.py")

        with st.form("student_quick_register_form"):
            st.markdown("**Quick Student Registration**")
            active_branches = backend.get_active_branch_codes()
            sem_labels = {s: f"Sem {s} ({backend.SEMESTER_TO_YEAR[s]})" for s in [str(i) for i in range(1, 9)]}
            c_r1, c_r2 = st.columns(2)
            with c_r1:
                reg_name = st.text_input("Full Name *", placeholder="e.g. Jordan Smith")
                reg_email = st.text_input("Email Address *", placeholder="e.g. jordan.s@university.edu")
                reg_branch = st.selectbox("Branch *", active_branches)
                reg_sem = st.selectbox("Semester & Academic Year *", list(sem_labels.keys()), index=4, format_func=lambda s: sem_labels[s])
            with c_r2:
                reg_roll = st.text_input("College Roll Number / Student ID *", placeholder="e.g. 2026CS105")
                reg_phone = st.text_input("Phone Number *", placeholder="e.g. +91 9876543210")
                reg_sec = st.selectbox("Section", backend.get_configured_sections())
                reg_pass = st.text_input("Password *", type="password", placeholder="Min 6 chars (letters + numbers)")
            reg_cpass = st.text_input("Confirm Password *", type="password", placeholder="Re-enter password")

            btn_register = st.form_submit_button("Register Student & Proceed to Face Scan →", use_container_width=True)

        if btn_register:
            ok, new_user, msg = backend.register_student(
                full_name=reg_name,
                roll_number=reg_roll,
                email=reg_email,
                phone=reg_phone,
                department=reg_branch,
                branch=reg_branch,
                semester=reg_sem,
                section=reg_sec,
                password=reg_pass,
                confirm_password=reg_cpass,
                academic_year=backend.SEMESTER_TO_YEAR[reg_sem],
            )
            if ok:
                if new_user.get("email_confirmation_pending"):
                    clear_attendance_verification_state()
                    st.success(msg)
                    st.info("Your profile has been permanently saved. Please verify your email link and sign in via Account Login to enroll your face.")
                else:
                    clear_attendance_verification_state()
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

    html("""
    <div style="text-align:center; color:#9AA79E; font-size:12px; margin-top:28px;">
        🌿 AttendEase v3.2 • Multi-Class Faculty Assignments, Encrypted Biometrics & 10s Dynamic QR
    </div>
    """)
