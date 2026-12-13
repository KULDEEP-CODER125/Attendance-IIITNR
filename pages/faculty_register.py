"""
AttendEase - Faculty Registration & Multi-Subject Teaching Assignments
2-Step Onboarding Flow:
  Step 1: Faculty Personal & Credential Details (Full Name, Email, Employee ID, Phone, Department, Password)
  Step 2: Dynamic Teaching Assignments (Academic Year -> Dependent Semester, Branch, Optional Section, Dynamic DB Subject)
          Supports adding/removing multiple subjects, resetting dependent dropdowns cleanly, preventing duplicates,
          and storing registration & assignments with PENDING administrator approval.
"""

import streamlit as st
from services.ui import apply_theme, hero, html
import backend

st.set_page_config(
    page_title="Faculty Registration | AttendEase",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

apply_theme()

hero(
    "Faculty Registration & Teaching Assignments 👨‍🏫",
    "Register your academic profile and add all subjects you teach across branches, years, and optional sections.",
    "FACULTY ONBOARDING",
    "🌿",
)

# Initialize wizard state
if "fac_reg_step" not in st.session_state:
    st.session_state["fac_reg_step"] = 1
if "fac_personal" not in st.session_state:
    st.session_state["fac_personal"] = {}
if "fac_assign_rows" not in st.session_state:
    st.session_state["fac_assign_rows"] = [{"row_id": 1}]
if "fac_next_row_id" not in st.session_state:
    st.session_state["fac_next_row_id"] = 2

step = st.session_state["fac_reg_step"]

# Stepper indicator
html(f"""
<div style="display:flex; justify-content:space-between; align-items:center; background:#FFFFFF; border:1px solid #DFE6DC; border-radius:18px; padding:14px 22px; margin-bottom:22px;">
    <div style="display:flex; align-items:center; gap:10px;">
        <span style="width:30px; height:30px; border-radius:50%; background:{'#2E7D32' if step > 1 else '#1E382B'}; color:#FFF; display:inline-flex; align-items:center; justify-content:center; font-weight:700;">{'✓' if step > 1 else '1'}</span>
        <span style="font-size:14px; font-weight:700; color:#1E382B;">Step 1: Personal & Employee Details</span>
    </div>
    <div style="height:2px; flex-grow:1; background:{'#2E7D32' if step > 1 else '#DFE6DC'}; margin:0 16px;"></div>
    <div style="display:flex; align-items:center; gap:10px;">
        <span style="width:30px; height:30px; border-radius:50%; background:{'#1E382B' if step == 2 else ('#2E7D32' if step > 2 else '#DFE6DC')}; color:{'#FFF' if step >= 2 else '#69786E'}; display:inline-flex; align-items:center; justify-content:center; font-weight:700;">2</span>
        <span style="font-size:14px; font-weight:700; color:{'#1E382B' if step >= 2 else '#69786E'};">Step 2: Teaching Assignments (Multiple Subjects)</span>
    </div>
</div>
""")

# =========================================================================
# STEP 1: PERSONAL & EMPLOYEE DETAILS
# =========================================================================
if step == 1:
    c_form, c_guide = st.columns([1.45, 0.85], gap="large")

    with c_form:
        saved_p = st.session_state["fac_personal"]
        with st.form("faculty_step1_form"):
            st.markdown("#### Personal & Institutional Details")
            c1, c2 = st.columns(2)
            with c1:
                full_name = st.text_input("Full Name *", value=saved_p.get("full_name", ""), placeholder="e.g. Dr. Priya Nair")
                email = st.text_input("Faculty Email *", value=saved_p.get("email", ""), placeholder="e.g. priya.nair@university.edu")
                department = st.selectbox(
                    "Department *",
                    ["CSE", "ECE", "DSAI", "Computer Science & Engineering", "Mathematics"],
                    index=0,
                )
                password = st.text_input("Password *", type="password", placeholder="Min 6 chars (letters + numbers)")
            with c2:
                employee_id = st.text_input("Employee ID *", value=saved_p.get("employee_id", ""), placeholder="e.g. EMP2045")
                phone = st.text_input("Phone Number *", value=saved_p.get("phone", ""), placeholder="e.g. +91 9876543210")
                st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
                confirm_password = st.text_input("Confirm Password *", type="password", placeholder="Re-enter password")

            btn_next = st.form_submit_button("Continue to Teaching Assignments →", use_container_width=True)

        if btn_next:
            ok_v, v_msg = backend.validate_faculty_registration(
                full_name, email, employee_id, phone, department, password, confirm_password
            )
            if not ok_v:
                st.error(v_msg)
            else:
                dup_msg = backend.check_faculty_registration_duplicates(email, employee_id)
                if dup_msg:
                    st.error(dup_msg)
                else:
                    st.session_state["fac_personal"] = {
                        "full_name": full_name.strip(),
                        "email": email.strip().lower(),
                        "employee_id": employee_id.strip().upper(),
                        "phone": phone.strip(),
                        "department": department,
                        "password": password,
                        "confirm_password": confirm_password,
                    }
                    st.session_state["fac_reg_step"] = 2
                    st.rerun()

    with c_guide:
        html("""
        <div class="ae-card">
            <h4 style="margin:0 0 10px 0; color:#1E382B;">📋 Faculty Onboarding Policy</h4>
            <div style="font-size:13px; color:#4E6355; line-height:1.65;">
                <p><b>• Admin Verification:</b> All new faculty registrations start with <b>PENDING</b> status until verified by the University Admin.</p>
                <p><b>• Multi-Subject Teaching:</b> In Step 2, you can add as many subjects across 1st–4th Year and CSE/ECE/DSAI as needed.</p>
                <p><b>• Optional Sections:</b> Leave Section blank (<i>All Sections</i>) if you teach the entire batch, or pick Section A/B/C.</p>
            </div>
        </div>
        """)
        if st.button("← Back to Login Portal", type="secondary", use_container_width=True):
            st.switch_page("app.py")

# =========================================================================
# STEP 2: TEACHING ASSIGNMENTS (MULTIPLE SUBJECTS + OPTIONAL SECTION)
# =========================================================================
elif step == 2:
    p_info = st.session_state["fac_personal"]
    html(f"""
    <div class="ae-card" style="background:#F6FAF5; border-color:#C8D9C5; padding:16px 22px; margin-bottom:18px;">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
            <div>
                <div style="font-size:11px; font-weight:700; color:#2E7D32; text-transform:uppercase;">Teaching Assignments For</div>
                <div style="font-size:17px; font-weight:800; color:#1E382B;">{p_info.get('full_name')} ({p_info.get('employee_id')})</div>
                <div style="font-size:12.5px; color:#4E6355;">{p_info.get('email')} • Dept: {p_info.get('department')}</div>
            </div>
            <span class="ae-metric-pill pill-amber">Initial Status: PENDING</span>
        </div>
    </div>
    """)

    configured_sections = backend.get_configured_sections()
    section_choices = ["Optional (All Sections)"] + configured_sections

    rows = st.session_state["fac_assign_rows"]
    collected_assignments = []

    st.markdown("### 📚 Teaching Assignments")
    st.caption(
        "Add every subject you teach. Dependent Semester and Subject dropdowns update automatically from the academic database. "
        "Leave Section as **Optional (All Sections)** if your assignment covers every section of that class."
    )

    for idx, row_meta in enumerate(rows):
        rid = row_meta["row_id"]
        with st.container(border=True):
            c_hdr, c_rem = st.columns([4, 1])
            with c_hdr:
                st.markdown(f"**Assignment #{idx + 1}**")
            with c_rem:
                if len(rows) > 1:
                    if st.button("🗑️ Remove", type="secondary", key=f"rem_assign_{rid}", use_container_width=True):
                        st.session_state["fac_assign_rows"] = [r for r in rows if r["row_id"] != rid]
                        st.rerun()

            c1, c2, c3, c4, c5 = st.columns([1.1, 0.9, 1.0, 1.35, 1.8])
            with c1:
                yr = st.selectbox(
                    "Academic Year *",
                    backend.ACADEMIC_YEARS,
                    key=f"yr_{rid}",
                )
            with c2:
                br = st.selectbox(
                    "Branch *",
                    backend.get_active_branch_codes(),
                    key=f"br_{rid}",
                )

            # Reset dependent Semester & Subject state whenever Year or Branch changes
            parent_sig_key = f"parent_sig_{rid}"
            current_parent = (yr, br)
            if st.session_state.get(parent_sig_key) != current_parent:
                st.session_state[parent_sig_key] = current_parent
                valid_sems_reset = backend.YEAR_TO_SEMESTERS[yr]
                st.session_state[f"sem_{rid}"] = valid_sems_reset[0]
                st.session_state.pop(f"sub_{rid}", None)

            with c3:
                valid_sems = backend.YEAR_TO_SEMESTERS[yr]
                sem = st.selectbox(
                    "Semester *",
                    valid_sems,
                    key=f"sem_{rid}",
                )

            # Reset Subject selection whenever Semester changes
            sem_sig_key = f"sem_sig_{rid}"
            current_class_key = (yr, br, sem)
            if st.session_state.get(sem_sig_key) != current_class_key:
                st.session_state[sem_sig_key] = current_class_key
                st.session_state.pop(f"sub_{rid}", None)

            with c4:
                sec_choice = st.selectbox(
                    "Section (Optional)",
                    section_choices,
                    key=f"sec_{rid}",
                    help="Leave as 'Optional (All Sections)' to assign all sections of this class (stored as NULL).",
                )

            with c5:
                with st.spinner("Loading subjects..."):
                    try:
                        avail_subjects = backend.get_subjects_for_class(
                            yr, br, sem, include_minor_courses=True
                        )
                    except Exception:
                        avail_subjects = []
                        st.error(
                            "Could not load subjects from Supabase. Check your connection and retry; "
                            "registration cannot continue until the official catalogue is available."
                        )
                if avail_subjects:
                    sub_map = {
                        f"{s.get('subject_code') or 'TBD'} — {s['subject_name']}" + (f" [Minor: {s['minor_stream']}]" if s.get("minor_stream") else ""): s
                        for s in avail_subjects
                    }
                    chosen_sub_label = st.selectbox(
                        "Subject *",
                        list(sub_map.keys()),
                        key=f"sub_{rid}",
                    )
                    chosen_sub = sub_map[chosen_sub_label]
                else:
                    if backend.is_supabase_active():
                        st.warning(
                            "No active official Supabase subjects are configured for this year, branch, and semester. "
                            "An administrator must add or activate verified catalogue subjects before they can be selected."
                        )
                    else:
                        st.warning("No subjects configured for this class.")
                    chosen_sub = None

            sec_norm = backend.normalize_section(sec_choice)
            collected_assignments.append({
                "academic_year": yr,
                "branch": br,
                "semester": sem,
                "section": sec_norm,  # None -> NULL in database
                "subject_id": chosen_sub["id"] if chosen_sub else "",
                "subject_name": chosen_sub["subject_name"] if chosen_sub else "(None)",
                "subject_code": (chosen_sub.get("subject_code") or "TBD") if chosen_sub else "-",
            })

    # Prominent Add Another Subject button
    c_add, c_back, c_submit = st.columns([1.2, 0.9, 1.4])
    with c_add:
        if st.button("➕ Add Another Subject", use_container_width=True):
            nid = st.session_state["fac_next_row_id"]
            st.session_state["fac_assign_rows"].append({"row_id": nid})
            st.session_state["fac_next_row_id"] = nid + 1
            st.rerun()
    with c_back:
        if st.button("← Edit Personal Details", type="secondary", use_container_width=True):
            st.session_state["fac_reg_step"] = 1
            st.rerun()

    # Clear summary preview of all selected assignments before final submission
    st.markdown("#### 🔎 Review Selected Teaching Assignments Before Submission")
    preview_rows = []
    seen_preview = set()
    has_dup_or_empty = False
    for i, a in enumerate(collected_assignments, start=1):
        key = (a["subject_id"], a["academic_year"], a["branch"], a["semester"], a["section"] or "__ALL__")
        is_dup = key in seen_preview
        seen_preview.add(key)
        if is_dup or not a["subject_id"]:
            has_dup_or_empty = True
        preview_rows.append({
            "#": i,
            "Subject": f"{a['subject_code']} — {a['subject_name']}",
            "Academic Year": a["academic_year"],
            "Branch": a["branch"],
            "Semester": a["semester"],
            "Section Scope": backend.format_section_label(a["section"]),
            "Status": "Duplicate ❌" if is_dup else ("Missing Subject ❌" if not a["subject_id"] else "Ready ✓"),
        })
    st.dataframe(preview_rows, use_container_width=True, hide_index=True)

    with c_submit:
        submit_all = st.button("✅ Submit Faculty Registration", type="primary", use_container_width=True)

    if submit_all:
        if has_dup_or_empty:
            st.error("Please resolve duplicate or missing subject assignments shown in the review table before submitting.")
        else:
            with st.spinner("Creating faculty account and saving pending teaching assignments..."):
                ok_reg, fac_res, reg_msg = backend.register_faculty_with_assignments(
                    full_name=p_info["full_name"],
                    email=p_info["email"],
                    employee_id=p_info["employee_id"],
                    phone=p_info["phone"],
                    department=p_info["department"],
                    password=p_info["password"],
                    confirm_password=p_info["confirm_password"],
                    assignments=collected_assignments,
                )
            if ok_reg:
                st.session_state["fac_reg_step"] = 3
                st.session_state["fac_registered_summary"] = fac_res
                st.session_state["fac_personal"] = {}
                st.session_state["fac_assign_rows"] = [{"row_id": 1}]
                st.rerun()
            else:
                st.error(reg_msg)

# =========================================================================
# STEP 3: PENDING APPROVAL CONFIRMATION
# =========================================================================
elif step == 3:
    summary = st.session_state.get("fac_registered_summary", {})
    html(f"""
    <div class="ae-card" style="border: 2px solid #D97706; background:#FFFDF7; text-align:center; padding:34px;">
        <div style="font-size:48px; margin-bottom:10px;">⏳</div>
        <h2 style="color:#1E382B !important; margin-bottom:8px;">Faculty Registration Submitted (PENDING Approval)</h2>
        <p style="font-size:14px; color:#4E6355; max-width:560px; margin:0 auto 16px auto;">
            Your profile (<b>{summary.get('full_name', '')}</b>, Employee ID: <b>{summary.get('employee_id', '')}</b>) and
            <b>{summary.get('assignments_count', 0)}</b> teaching assignment(s) have been saved with <b>PENDING</b> status.<br>
            Once the Administrator approves your account and subject assignments, you can start attendance sessions from your Faculty Dashboard.
        </p>
    </div>
    """)
    if st.button("Return to Login Portal →", type="primary"):
        st.session_state["fac_reg_step"] = 1
        st.switch_page("app.py")
