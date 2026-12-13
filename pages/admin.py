"""
AttendEase - Administrator Dashboard
Manages:
  1. Faculty Approval (Approve / Reject faculty accounts & assignments, Edit assignments)
  2. Official Subject Catalogue (Add, Edit, Activate/Deactivate, Safe Delete, Search & Filter, Sections)
  3. Subject Requests Review (Approve as New, Match Existing Subject, Reject with Reason)
  4. College-Wide Attendance Reports (Filter by Year, Branch, Semester, Section, Subject, Faculty + CSV)
  5. Authorized Campus Academic Wi-Fi Network Policy
"""

from datetime import datetime
import pandas as pd
import streamlit as st

from services.ui import apply_theme, hero, metric_card, sidebar, html
import backend

st.set_page_config(
    page_title="Admin Dashboard | AttendEase",
    page_icon="🌿",
    layout="wide",
)

apply_theme()

if not st.session_state.get("logged_in"):
    st.switch_page("app.py")

if st.session_state.get("role") != "admin":
    st.error("Security Violation: Administrator privileges are required to access this page.")
    if st.button("Return to Login"):
        st.switch_page("app.py")
    st.stop()

actor_role = st.session_state.get("role")
name = st.session_state.get("name", "University Administrator")
email = st.session_state.get("email", "admin@university.edu")
has_supabase_auth_session = bool(st.session_state.get("supa_access_token"))
demo_admin_mode = (
    backend.is_supabase_active()
    and not has_supabase_auth_session
    and bool(st.session_state.get("demo_admin_key"))
)
if not demo_admin_mode:
    backend.restore_supabase_session(st.session_state)

if (
    backend.is_supabase_active()
    and not st.session_state.get("supa_access_token")
    and not st.session_state.get("demo_admin_key")
):
    st.error(
        "This Admin session has no Supabase Auth token. Local demo Admin access cannot manage the Supabase database."
    )
    st.info("Return to Account Login and sign in with the Supabase Auth account assigned the admin role.")
    if st.button("Return to Supabase sign in"):
        for auth_key in (
            "logged_in", "role", "user_id", "auth_user_id", "name", "email",
            "supa_access_token", "supa_refresh_token", "supabase", "demo_admin_key",
        ):
            st.session_state.pop(auth_key, None)
        st.switch_page("app.py")
    st.stop()

sidebar("admin", name, email)

all_faculty = backend.get_all_faculty_with_assignments()
pending_faculty = [f for f in all_faculty if f.get("approval_status") == "PENDING"]
if demo_admin_mode:
    # The demo capability is intentionally limited to faculty approval RPCs.
    # Do not query Auth/RLS-protected admin data or present SQLite cache rows.
    all_subjects = []
    pending_sub_reqs = []
    all_students = []
    st.info("Demo Admin access is limited to faculty and assignment approvals. Sign in with an Auth-backed Supabase Admin account for catalogue, requests, student, reports, and network management.")
else:
    all_subjects = backend.get_all_subjects_catalog()
    pending_sub_reqs = backend.admin_get_subject_requests(status_filter="PENDING")
    all_students = backend.get_all_enrolled_students()

hero(
    "Administrator Control Center 🛡️",
    "Maintain the official subject catalogue, verify student subject suggestions, approve faculty, and audit attendance.",
    "UNIVERSITY ADMIN PORTAL",
    "🏛️",
)

if demo_admin_mode:
    metric_card("⏳", "Pending Faculty", str(len(pending_faculty)), subtext="Awaiting review", pill="Review" if pending_faculty else "Clear", pill_type="amber" if pending_faculty else "green")
else:
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        metric_card("⏳", "Pending Faculty", str(len(pending_faculty)), subtext="Awaiting review", pill="Review" if pending_faculty else "Clear", pill_type="amber" if pending_faculty else "green")
    with c2:
        metric_card("📝", "Subject Requests", str(len(pending_sub_reqs)), subtext="Student suggestions pending", pill="Pending" if pending_sub_reqs else "Clear", pill_type="amber" if pending_sub_reqs else "green")
    with c3:
        active_sub_cnt = sum(1 for s in all_subjects if s.get("is_active"))
        metric_card("📚", "Official Subjects", str(active_sub_cnt), subtext=f"{len(all_subjects)} total in catalogue", pill="Active", pill_type="blue")
    with c4:
        metric_card("🎓", "Total Students", str(len(all_students)), subtext="Enrolled across branches", pill="Verified", pill_type="green")

st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

if demo_admin_mode:
    tab_approvals = st.tabs(["🛡️ Faculty Approval"])[0]
else:
    tab_approvals, tab_catalog, tab_requests, tab_reports, tab_network = st.tabs([
        "🛡️ Faculty Approval",
        "📚 Official Subject Catalogue",
        "📝 Subject Requests",
        "📊 College-Wide Reports",
        "📶 Campus Wi-Fi Policy",
    ])

# =========================================================================
# TAB 1: FACULTY APPROVAL & ASSIGNMENT MANAGEMENT
# =========================================================================
with tab_approvals:
    html("""
    <div style="margin-bottom:14px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Faculty Approval & Teaching Assignments</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Review faculty details, approve or reject accounts, and approve, reject, or edit individual teaching assignments.
        </p>
    </div>
    """)

    filter_status = st.selectbox("Filter Faculty Status:", ["All", "PENDING", "APPROVED", "REJECTED"])
    faculty_list = backend.get_all_faculty_with_assignments(None if filter_status == "All" else filter_status)

    if not faculty_list:
        st.info("No faculty registrations match this filter.")
    else:
        configured_secs = [] if demo_admin_mode else backend.get_configured_sections()
        sec_choices = ["Optional (All Sections)"] + configured_secs

        for fac in faculty_list:
            f_status = fac.get("approval_status", "PENDING")
            pill_cls = "pill-green" if f_status == "APPROVED" else ("pill-red" if f_status == "REJECTED" else "pill-amber")

            with st.container(border=True):
                html(f"""
                <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:10px; margin-bottom:10px;">
                    <div>
                        <div style="font-size:16.5px; font-weight:800; color:#1E382B;">{fac['full_name']}
                            <span style="font-size:12px; font-weight:600; color:#4E6355;">({fac['employee_id']})</span>
                        </div>
                        <div style="font-size:12.5px; color:#69786E; margin-top:2px;">
                            📧 {fac['email']} • 📞 {fac.get('phone') or 'N/A'} • 🏛️ Dept: {fac['department']}
                        </div>
                    </div>
                    <span class="ae-metric-pill {pill_cls}">Account: {f_status}</span>
                </div>
                """)

                b_f1, b_f2, _ = st.columns([1, 1, 2])
                with b_f1:
                    if st.button("✅ Approve Account", key=f"app_fac_{fac['id']}", use_container_width=True, disabled=(f_status == "APPROVED")):
                        ok_a, msg_a = backend.admin_set_faculty_status(actor_role, fac["id"], "APPROVED")
                        if ok_a:
                            st.success(msg_a)
                            st.rerun()
                        else:
                            st.error(msg_a)
                with b_f2:
                    if st.button("❌ Reject Account", key=f"rej_fac_{fac['id']}", use_container_width=True, disabled=(f_status == "REJECTED")):
                        ok_r, msg_r = backend.admin_set_faculty_status(actor_role, fac["id"], "REJECTED")
                        if ok_r:
                            st.warning(msg_r)
                            st.rerun()
                        else:
                            st.error(msg_r)

                assigns = fac.get("assignments", [])
                if not assigns:
                    st.caption("No teaching assignments requested.")
                else:
                    st.markdown("**Requested Teaching Assignments:**")
                    for a in assigns:
                        a_stat = a.get("approval_status", "PENDING")
                        sec_disp = backend.format_section_label(a.get("section"))
                        st.markdown(
                            f"- **{a.get('subject_code') or 'TBD'} — {a['subject_name']}** | "
                            f"{a['academic_year']} {a['branch']} Sem {a['semester']} | **{sec_disp}** | Status: `{a_stat}`"
                        )
                        if backend.is_supabase_active():
                            st.caption("Selected subjects are approved at registration. Faculty account approval is separate.")
                        else:
                            c_act1, c_act2 = st.columns([0.8, 0.8])
                            with c_act1:
                                if st.button("Approve", key=f"app_asg_{a['id']}", use_container_width=True, disabled=(a_stat == "APPROVED")):
                                    ok_asg, msg_asg = backend.admin_set_assignment_status(actor_role, a["id"], "APPROVED")
                                    if ok_asg:
                                        st.success(msg_asg)
                                        st.rerun()
                                    else:
                                        st.error(msg_asg)
                            with c_act2:
                                if st.button("Reject", key=f"rej_asg_{a['id']}", use_container_width=True, disabled=(a_stat == "REJECTED")):
                                    ok_asg, msg_asg = backend.admin_set_assignment_status(actor_role, a["id"], "REJECTED")
                                    if ok_asg:
                                        st.warning(msg_asg)
                                        st.rerun()
                                    else:
                                        st.error(msg_asg)

                            with st.expander(f"✏️ Edit Assignment ({a.get('subject_code') or 'TBD'} — {sec_disp})"):
                                active_branches = backend.get_active_branch_codes()
                                e_yr = st.selectbox("Academic Year", backend.ACADEMIC_YEARS, index=backend.ACADEMIC_YEARS.index(a["academic_year"]), key=f"eyr_{a['id']}")
                                e_br = st.selectbox("Branch", active_branches, index=active_branches.index(a["branch"]) if a["branch"] in active_branches else 0, key=f"ebr_{a['id']}")
                                valid_sems = backend.YEAR_TO_SEMESTERS[e_yr]
                                sem_idx = valid_sems.index(a["semester"]) if a["semester"] in valid_sems else 0
                                e_sem = st.selectbox("Semester", valid_sems, index=sem_idx, key=f"esem_{a['id']}")
                                cur_sec_lbl = a["section"] if a["section"] in configured_secs else "Optional (All Sections)"
                                e_sec = st.selectbox("Section (Optional)", sec_choices, index=sec_choices.index(cur_sec_lbl), key=f"esec_{a['id']}")
                                avail_subs = backend.get_subjects_for_class(e_yr, e_br, e_sem, active_only=True, include_minor_courses=True)
                                if avail_subs:
                                    s_map = {f"{s.get('subject_code') or 'TBD'} — {s['subject_name']}": s["id"] for s in avail_subs}
                                    e_sub_lbl = st.selectbox("Subject", list(s_map.keys()), key=f"esub_{a['id']}")
                                    if st.button("💾 Save Assignment Changes", key=f"esave_{a['id']}"):
                                        ok_e, msg_e = backend.admin_edit_assignment(
                                            actor_role, a["id"], e_yr, e_br, e_sem, s_map[e_sub_lbl], backend.normalize_section(e_sec)
                                        )
                                        if ok_e:
                                            st.success(msg_e)
                                            st.rerun()
                                        else:
                                            st.error(msg_e)
                                else:
                                    st.warning("No active official subjects exist for that class combination.")

if demo_admin_mode:
    st.stop()

# =========================================================================
# TAB 2: OFFICIAL SUBJECT CATALOGUE (ADD / EDIT / ACTIVATE / SAFE DELETE)
# =========================================================================
with tab_catalog:
    html("""
    <div style="margin-bottom:14px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Official IIITNR Curriculum, Branches & Minor Stream Management</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Centralized curriculum control for branches, curriculum versions, compulsory/elective courses, verified codes/credits, and multidisciplinary minor streams.
        </p>
    </div>
    """)

    active_branches = backend.get_active_branch_codes()
    cur_versions = [v["version_code"] for v in backend.get_curriculum_versions(active_only=True)] or ["IIITNR-BTech-v1"]
    minor_streams_all = [m["stream_name"] for m in backend.get_minor_streams(active_only=True)]

    c_add_sub, c_sec_mgr = st.columns([1.45, 1], gap="large")

    with c_add_sub:
        st.markdown("#### ➕ Add Official Curriculum Subject")
        a_c1, a_c2, a_c3 = st.columns(3)
        with a_c1:
            add_yr = st.selectbox("Academic Year *", backend.ACADEMIC_YEARS, key="cat_add_yr")
        with a_c2:
            add_br = st.selectbox("Branch *", active_branches, key="cat_add_br")
        with a_c3:
            add_sem = st.selectbox("Semester *", backend.YEAR_TO_SEMESTERS[add_yr], key="cat_add_sem")

        with st.form("admin_add_subject_form"):
            sc1, sc2 = st.columns([1, 1.8])
            with sc1:
                new_code = st.text_input("Official Subject Code (Blank = TBD)", placeholder="e.g. CS502 or leave blank")
                new_type = st.selectbox("Subject Type *", backend.SUBJECT_TYPES)
                new_cat = st.selectbox("Category *", backend.SUBJECT_CATEGORIES)
            with sc2:
                new_name = st.text_input("Subject Name *", placeholder="e.g. Compiler Design")
                new_loc = st.text_input("Classroom / Lab Location (Optional)", placeholder="e.g. Lab 4B or Room 302")
                cc1, cc2 = st.columns(2)
                with cc1:
                    new_credits = st.number_input("Credits (0 = TBD)", min_value=0.0, max_value=12.0, value=0.0, step=0.5)
                with cc2:
                    new_ver = st.selectbox("Curriculum Version", cur_versions)

            mc1, mc2 = st.columns(2)
            with mc1:
                new_minor = st.selectbox("Minor Stream (Only if Category = Minor)", ["None"] + minor_streams_all)
            with mc2:
                new_comp = st.checkbox("Compulsory (Auto-assign to students)", value=True)
                new_active = st.checkbox("Active in Official Catalogue", value=True)
            btn_add_sub = st.form_submit_button("Add Official Subject →", use_container_width=True)

        if btn_add_sub:
            ok_s, _, s_msg = backend.admin_add_subject(
                actor_role,
                new_code,
                new_name,
                add_yr,
                add_br,
                add_sem,
                location=new_loc,
                subject_type=new_type,
                is_active=new_active,
                credits=(float(new_credits) if new_credits > 0 else None),
                subject_category=new_cat,
                is_compulsory=(new_comp and new_minor == "None" and new_cat == "Compulsory"),
                minor_stream=(None if new_minor == "None" else new_minor),
                curriculum_version=new_ver,
                allow_blank_code=True,
            )
            if ok_s:
                st.success(s_msg)
                st.rerun()
            else:
                st.error(s_msg)

    with c_sec_mgr:
        st.markdown("#### 🏛️ Branches, Versions & Sections")
        with st.expander("➕ Manage Branches & Curriculum Versions", expanded=False):
            st.write("Active branches:", ", ".join(f"`{b}`" for b in active_branches))
            with st.form("admin_add_branch_form"):
                b_c1, b_c2 = st.columns([1, 2])
                with b_c1:
                    br_code_in = st.text_input("Code", placeholder="e.g. ME")
                with b_c2:
                    br_name_in = st.text_input("Branch Name", placeholder="e.g. Mechanical Engineering")
                if st.form_submit_button("Add Branch (8 Semesters)", use_container_width=True):
                    ok_b, b_msg = backend.admin_add_branch(actor_role, br_code_in, br_name_in)
                    if ok_b:
                        st.success(b_msg)
                        st.rerun()
                    else:
                        st.error(b_msg)

            with st.form("admin_add_cv_form"):
                cv_c1, cv_c2 = st.columns(2)
                with cv_c1:
                    cv_code_in = st.text_input("Version Code", placeholder="e.g. IIITNR-BTech-v2")
                with cv_c2:
                    cv_name_in = st.text_input("Version Title", placeholder="e.g. Revised 2026 Curriculum")
                if st.form_submit_button("Add Curriculum Version", use_container_width=True):
                    ok_cv, cv_msg = backend.admin_add_curriculum_version(actor_role, cv_code_in, cv_name_in)
                    if ok_cv:
                        st.success(cv_msg)
                        st.rerun()
                    else:
                        st.error(cv_msg)

        st.markdown("##### 🏷️ Configure Class Sections")
        cur_sections = backend.get_configured_sections()
        st.write("Configured sections:", ", ".join(f"`{s}`" for s in cur_sections))
        with st.form("admin_add_section_form"):
            new_sec_in = st.text_input("Add Section Label:", placeholder="e.g. D or AI-1")
            if st.form_submit_button("➕ Add Section", use_container_width=True):
                ok_sec, sec_msg = backend.admin_add_section(actor_role, new_sec_in)
                if ok_sec:
                    st.success(sec_msg)
                    st.rerun()
                else:
                    st.error(sec_msg)

        if len(cur_sections) > 1:
            rem_sec = st.selectbox("Remove Section:", cur_sections, key="sel_rem_sec")
            if st.button("🗑️ Remove Selected Section", type="secondary", use_container_width=True):
                ok_rs, rs_msg = backend.admin_remove_section(actor_role, rem_sec)
                if ok_rs:
                    st.info(rs_msg)
                    st.rerun()
                else:
                    st.error(rs_msg)

    st.divider()
    st.markdown("#### 🔍 Browse, Filter & Verify Curriculum Subjects")
    f_col1, f_col2, f_col3, f_col4, f_col5, f_col6 = st.columns([1.8, 1, 0.9, 0.9, 1, 1])
    with f_col1:
        cat_search = st.text_input("Search subject name, code or minor stream:", placeholder="e.g. Cloud Computing or Quantum")
    with f_col2:
        cat_f_yr = st.selectbox("Year Filter:", ["All"] + backend.ACADEMIC_YEARS, key="cat_f_yr")
    with f_col3:
        cat_f_br = st.selectbox("Branch Filter:", ["All"] + active_branches, key="cat_f_br")
    with f_col4:
        sem_f_opts = ["All"] + (backend.YEAR_TO_SEMESTERS.get(cat_f_yr, []) if cat_f_yr != "All" else [str(i) for i in range(1, 9)])
        cat_f_sem = st.selectbox("Sem Filter:", sem_f_opts, key="cat_f_sem")
    with f_col5:
        cat_f_cat = st.selectbox("Category:", ["All"] + backend.SUBJECT_CATEGORIES, key="cat_f_cat")
    with f_col6:
        cat_f_ver = st.selectbox("Version:", ["All"] + cur_versions, index=1 if "IIITNR-BTech-v1" in cur_versions else 0, key="cat_f_ver")

    f_s1, f_s2 = st.columns(2)
    with f_s1:
        cat_f_status = st.selectbox("Status Filter:", ["All", "Active Only", "Inactive Only"], key="cat_f_stat")
    with f_s2:
        only_unverified = st.checkbox("Show only subjects needing Admin Code/Credits verification", value=False)

    filtered_subjects = backend.get_all_subjects_catalog(
        search_query=cat_search,
        branch=cat_f_br,
        academic_year=cat_f_yr,
        semester=cat_f_sem,
        active_only=(cat_f_status == "Active Only"),
        subject_category=cat_f_cat,
        curriculum_version=cat_f_ver,
    )
    if cat_f_status == "Inactive Only":
        filtered_subjects = [s for s in filtered_subjects if not s.get("is_active")]
    if only_unverified:
        filtered_subjects = [s for s in filtered_subjects if s.get("needs_admin_verification") or not s.get("subject_code")]

    if not filtered_subjects:
        st.info("No official subjects match the current search/filter criteria.")
    else:
        cat_df = pd.DataFrame([
            {
                "Code": s.get("subject_code") or "TBD",
                "Subject Name": s["subject_name"],
                "Category": s.get("subject_category", "Compulsory"),
                "Minor Stream": s.get("minor_stream") or "-",
                "Credits": f"{s['credits']:g}" if s.get("credits") is not None else "TBD",
                "Year": s.get("academic_year", ""),
                "Branch": s.get("branch", ""),
                "Sem": s.get("semester", ""),
                "Version": s.get("curriculum_version", "IIITNR-BTech-v1"),
                "Status": "ACTIVE ✅" if s.get("is_active") else "INACTIVE ⏸️",
            }
            for s in filtered_subjects
        ])
        st.dataframe(cat_df, use_container_width=True, hide_index=True)

        edit_opts = {
            f"{s.get('subject_code') or 'TBD'} — {s['subject_name']} ({s.get('academic_year')} {s.get('branch')} Sem {s.get('semester')}) [{'ACTIVE' if s.get('is_active') else 'INACTIVE'}]": s
            for s in filtered_subjects
        }
        picked_lbl = st.selectbox("Select Curriculum Subject to Edit / Verify Code / Toggle / Delete:", list(edit_opts.keys()))
        picked_sub = edit_opts[picked_lbl]

        c_ed1, c_ed2 = st.columns([2, 1], gap="large")
        with c_ed1:
            with st.form("edit_subject_form"):
                ec1, ec2 = st.columns([1, 2])
                with ec1:
                    u_code = st.text_input("Official Subject Code (Blank = TBD)", value=picked_sub.get("subject_code") or "")
                    u_type = st.selectbox(
                        "Subject Type *",
                        backend.SUBJECT_TYPES,
                        index=backend.SUBJECT_TYPES.index(picked_sub["subject_type"]) if picked_sub.get("subject_type") in backend.SUBJECT_TYPES else 0,
                    )
                    u_cat = st.selectbox(
                        "Category *",
                        backend.SUBJECT_CATEGORIES,
                        index=backend.SUBJECT_CATEGORIES.index(picked_sub.get("subject_category")) if picked_sub.get("subject_category") in backend.SUBJECT_CATEGORIES else 0,
                    )
                with ec2:
                    u_name = st.text_input("Subject Name *", value=picked_sub["subject_name"] or "")
                    u_loc = st.text_input("Classroom / Lab Location", value=picked_sub.get("location") or "")
                    u_credits = st.number_input("Credits (0 = TBD)", min_value=0.0, max_value=12.0, value=float(picked_sub.get("credits") or 0.0), step=0.5)

                ec3, ec4, ec5 = st.columns(3)
                with ec3:
                    ey_idx = backend.ACADEMIC_YEARS.index(picked_sub["academic_year"]) if picked_sub.get("academic_year") in backend.ACADEMIC_YEARS else 0
                    u_yr = st.selectbox("Year", backend.ACADEMIC_YEARS, index=ey_idx, key="u_yr")
                with ec4:
                    eb_idx = active_branches.index(picked_sub["branch"]) if picked_sub.get("branch") in active_branches else 0
                    u_br = st.selectbox("Branch", active_branches, index=eb_idx, key="u_br")
                with ec5:
                    u_sems = backend.YEAR_TO_SEMESTERS[u_yr]
                    es_idx = u_sems.index(picked_sub["semester"]) if picked_sub.get("semester") in u_sems else 0
                    u_sem = st.selectbox("Semester", u_sems, index=es_idx, key="u_sem")

                uc1, uc2 = st.columns(2)
                with uc1:
                    u_comp = st.checkbox("Compulsory Subject", value=bool(picked_sub.get("is_compulsory", True)))
                with uc2:
                    u_act = st.checkbox("Active Status", value=bool(picked_sub.get("is_active", True)))
                if st.form_submit_button("💾 Save Official Subject Changes", use_container_width=True):
                    ok_u, u_msg = backend.admin_update_subject(
                        actor_role, picked_sub["id"], u_code, u_name, u_yr, u_br, u_sem,
                        subject_type=u_type, location=u_loc, is_active=u_act,
                        credits=(float(u_credits) if u_credits > 0 else None),
                        subject_category=u_cat,
                        is_compulsory=u_comp,
                        allow_blank_code=True,
                    )
                    if ok_u:
                        st.success(u_msg)
                        st.rerun()
                    else:
                        st.error(u_msg)

        with c_ed2:
            st.markdown("**Quick Status & Safe Delete**")
            is_act = bool(picked_sub.get("is_active", True))
            toggle_lbl = "⏸️ Deactivate Subject" if is_act else "▶️ Activate Subject"
            if st.button(toggle_lbl, type="secondary", use_container_width=True):
                ok_t, t_msg = backend.admin_toggle_subject_active(actor_role, picked_sub["id"], not is_act)
                if ok_t:
                    st.success(t_msg)
                    st.rerun()
                else:
                    st.error(t_msg)

            if st.button("🗑️ Delete Subject (Safe Check)", type="secondary", use_container_width=True):
                ok_d, d_msg = backend.admin_delete_subject(actor_role, picked_sub["id"])
                if ok_d:
                    st.warning(d_msg)
                    st.rerun()
                else:
                    st.error(d_msg)

    st.divider()
    st.markdown("#### 🧭 Multidisciplinary Minor Streams & Student Minor Allocation")
    cm1, cm2 = st.columns([1.15, 1], gap="large")
    with cm1:
        st.markdown("**Official Minor Streams Catalogue**")
        for m in backend.get_minor_streams(active_only=False):
            m_courses = backend.get_minor_stream_courses(minor_stream=m["stream_name"], branch="CSE", active_only=False)
            with st.expander(f"📘 {m['stream_name']} ({len(m_courses)} courses)"):
                st.caption(m.get("description") or "")
                for mc in m_courses:
                    st.write(f"- Sem {mc['semester']}: **{mc['subject_name']}** ({mc.get('subject_code') or 'TBD'})")

        with st.form("admin_add_minor_stream_form"):
            ms_name_in = st.text_input("Add New Minor Stream", placeholder="e.g. VLSI & Chip Design Minor")
            ms_desc_in = st.text_input("Description (Optional)", placeholder="Course track overview...")
            if st.form_submit_button("➕ Add Minor Stream", use_container_width=True):
                ok_ms, ms_msg = backend.admin_add_minor_stream(actor_role, ms_name_in, ms_desc_in)
                if ok_ms:
                    st.success(ms_msg)
                    st.rerun()
                else:
                    st.error(ms_msg)

    with cm2:
        st.markdown("**Assign Student Minor Stream**")
        all_stus = backend.get_all_enrolled_students()
        if all_stus:
            stu_map = {f"{s['name']} ({s['roll_no']} — {s.get('branch')} Sem {s.get('semester')})": s for s in all_stus}
            with st.form("admin_assign_stu_minor_form"):
                sel_stu_lbl = st.selectbox("Select Student", list(stu_map.keys()))
                cur_stu = stu_map[sel_stu_lbl]
                st.caption(f"Current minor: `{cur_stu.get('selected_minor_stream') or 'Not Selected'}`")
                ms_choices = ["None (Use Generic Minor Slot)"] + minor_streams_all
                sel_ms_lbl = st.selectbox("Minor Stream", ms_choices)
                if st.form_submit_button("Update Student Minor Stream →", use_container_width=True):
                    target_ms = None if sel_ms_lbl.startswith("None") else sel_ms_lbl
                    ok_am, am_msg = backend.admin_assign_student_minor_stream(actor_role, cur_stu["id"], target_ms)
                    if ok_am:
                        st.success(am_msg)
                        st.rerun()
                    else:
                        st.error(am_msg)

# =========================================================================
# TAB 3: STUDENT SUBJECT REQUESTS REVIEW
# =========================================================================
with tab_requests:
    html("""
    <div style="margin-bottom:14px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Student Subject Requests & Verification</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Approve missing subjects as new official catalogue entries, match them to an existing subject to prevent duplicates, or reject with a reason.
        </p>
    </div>
    """)

    rf1, rf2, rf3, rf4 = st.columns(4)
    with rf1:
        rq_status = st.selectbox("Status:", ["PENDING", "APPROVED", "REJECTED", "All"], key="rq_f_stat")
    with rf2:
        rq_br = st.selectbox("Branch:", ["All"] + backend.BRANCHES, key="rq_f_br")
    with rf3:
        rq_yr = st.selectbox("Academic Year:", ["All"] + backend.ACADEMIC_YEARS, key="rq_f_yr")
    with rf4:
        rq_sem_opts = ["All"] + (backend.YEAR_TO_SEMESTERS.get(rq_yr, []) if rq_yr != "All" else [str(i) for i in range(1, 9)])
        rq_sem = st.selectbox("Semester:", rq_sem_opts, key="rq_f_sem")

    requests_list = backend.admin_get_subject_requests(
        status_filter=rq_status,
        branch=rq_br,
        academic_year=rq_yr,
        semester=rq_sem,
    )

    if not requests_list:
        st.info("No subject requests found for the selected filters.")
    else:
        st.dataframe(pd.DataFrame([
            {
                "Student Name": r["student_name"],
                "Roll Number": r["roll_number"],
                "Suggested Subject": r["suggested_subject_name"],
                "Suggested Code": r.get("suggested_subject_code") or "-",
                "Type": r.get("subject_type", "Theory"),
                "Branch": r["branch"],
                "Year": r["academic_year"],
                "Sem": r["semester"],
                "Section": r.get("section") or "All",
                "Submitted": str(r.get("created_at", ""))[:10],
                "Status": r["status"],
            }
            for r in requests_list
        ]), use_container_width=True, hide_index=True)

        st.markdown("#### ⚖️ Review Pending Requests")
        pending_reqs = [r for r in requests_list if r["status"] == "PENDING"]
        if not pending_reqs:
            st.caption("No pending requests in this filtered view.")
        else:
            for req in pending_reqs:
                with st.container(border=True):
                    html(f"""
                    <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                        <div>
                            <div style="font-size:15.5px; font-weight:800; color:#1E382B;">
                                {req['suggested_subject_name']}
                                <span style="font-size:12px; color:#4E6355;">({req.get('suggested_subject_code') or 'No code'} • {req.get('subject_type', 'Theory')})</span>
                            </div>
                            <div style="font-size:12.5px; color:#69786E;">
                                Requested by <b>{req['student_name']}</b> ({req['roll_number']}) •
                                {req['academic_year']} <b>{req['branch']}</b> Sem {req['semester']} ({backend.format_section_label(req.get('section'))})
                            </div>
                            <div style="font-size:12px; color:#4E6355; margin-top:2px;">
                                Notes: <i>{req.get('additional_information') or 'None'}</i>
                            </div>
                        </div>
                        <span class="ae-metric-pill pill-amber">PENDING</span>
                    </div>
                    """)

                    act_a, act_b, act_c = st.tabs([
                        "✅ A. Approve as New Official Subject",
                        "🔗 B. Match Existing Official Subject",
                        "❌ C. Reject Request",
                    ])

                    with act_a:
                        with st.form(f"approve_new_form_{req['id']}"):
                            ac1, ac2, ac3, ac4 = st.columns([1, 2, 1, 1.2])
                            with ac1:
                                app_code = st.text_input("Official Code (blank = auto)", value=req.get("suggested_subject_code") or "")
                            with ac2:
                                app_name = st.text_input("Official Name", value=req["suggested_subject_name"])
                            with ac3:
                                t_idx = backend.SUBJECT_TYPES.index(req["subject_type"]) if req.get("subject_type") in backend.SUBJECT_TYPES else 0
                                app_type = st.selectbox("Type", backend.SUBJECT_TYPES, index=t_idx)
                            with ac4:
                                app_loc = st.text_input("Location", value="Room 201")
                            if st.form_submit_button("✅ Approve, Add to Catalogue & Enroll Student", use_container_width=True):
                                ok_an, _, an_msg = backend.admin_approve_request_as_new_subject(
                                    actor_role, req["id"], subject_code=app_code, subject_name=app_name,
                                    subject_type=app_type, location=app_loc, reviewer_email=email,
                                )
                                if ok_an:
                                    st.success(an_msg)
                                    st.rerun()
                                else:
                                    st.error(an_msg)

                    with act_b:
                        class_subs = backend.get_subjects_for_class(req["academic_year"], req["branch"], req["semester"], active_only=True)
                        if not class_subs:
                            st.info(f"No existing official subjects found for {req['academic_year']} {req['branch']} Sem {req['semester']}. Use Tab A to approve as new.")
                        else:
                            with st.form(f"match_existing_form_{req['id']}"):
                                m_map = {f"{s.get('subject_code') or 'TBD'} — {s['subject_name']} ({s['subject_type']})": s["id"] for s in class_subs}
                                chosen_match = st.selectbox("Select Matching Official Subject:", list(m_map.keys()))
                                if st.form_submit_button("🔗 Link Existing Official Subject & Approve", use_container_width=True):
                                    ok_m, m_msg = backend.admin_match_request_to_existing_subject(
                                        actor_role, req["id"], m_map[chosen_match], reviewer_email=email,
                                    )
                                    if ok_m:
                                        st.success(m_msg)
                                        st.rerun()
                                    else:
                                        st.error(m_msg)

                    with act_c:
                        with st.form(f"reject_req_form_{req['id']}"):
                            rej_reason = st.text_input("Rejection Reason (visible to student) *", placeholder="e.g. Subject is not offered in Semester 5 curriculum.")
                            if st.form_submit_button("❌ Reject Subject Request", use_container_width=True):
                                ok_rj, rj_msg = backend.admin_reject_subject_request(
                                    actor_role, req["id"], rej_reason, reviewer_email=email,
                                )
                                if ok_rj:
                                    st.warning(rj_msg)
                                    st.rerun()
                                else:
                                    st.error(rj_msg)

# =========================================================================
# TAB 4: COLLEGE-WIDE ATTENDANCE REPORTS
# =========================================================================
with tab_reports:
    html("""
    <div style="margin-bottom:14px;">
        <h3 style="margin-bottom:4px; font-size:20px;">College-Wide Attendance Analytics & Reports</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Filter attendance records across Academic Year, Branch, Semester, Section, Subject, and Faculty.
        </p>
    </div>
    """)

    fc1, fc2, fc3, fc4, fc5, fc6 = st.columns(6)
    with fc1:
        f_yr = st.selectbox("Academic Year", ["All"] + backend.ACADEMIC_YEARS, key="rep_yr")
    with fc2:
        f_br = st.selectbox("Branch", ["All"] + active_branches, key="rep_br")
    with fc3:
        sem_opts = ["All"] + (backend.YEAR_TO_SEMESTERS.get(f_yr, []) if f_yr != "All" else [str(i) for i in range(1, 9)])
        f_sem = st.selectbox("Semester", sem_opts, key="rep_sem")
    with fc4:
        f_sec = st.selectbox("Section", ["All"] + backend.get_configured_sections(), key="rep_sec")
    with fc5:
        sub_opts = {"All": "All"}
        for s in all_subjects:
            sub_opts[f"{s.get('subject_code') or 'TBD'} — {s['subject_name']} ({s.get('branch')} S{s.get('semester')})"] = s["id"]
        f_sub_lbl = st.selectbox("Subject", list(sub_opts.keys()), key="rep_sub")
        f_sub = sub_opts[f_sub_lbl]
    with fc6:
        fac_opts = {"All": "All"}
        for f in all_faculty:
            fac_opts[f"{f['full_name']} ({f['employee_id']})"] = f["id"]
        f_fac_lbl = st.selectbox("Faculty", list(fac_opts.keys()), key="rep_fac")
        f_fac = fac_opts[f_fac_lbl]

    rep_rows = backend.get_admin_attendance_report(f_yr, f_br, f_sem, f_sec, f_sub, f_fac)
    if not rep_rows:
        st.info("No attendance records match the selected filters.")
    else:
        df_rep = pd.DataFrame([
            {
                "Timestamp": r.get("timestamp", ""),
                "Roll No": r.get("roll_number", ""),
                "Student": r.get("student_name", ""),
                "Year": r.get("academic_year", ""),
                "Branch": r.get("branch", ""),
                "Sem": r.get("semester", ""),
                "Sec": r.get("student_section", ""),
                "Subject": r.get("subject_name", ""),
                "Faculty": r.get("faculty_name", ""),
                "Status": r.get("attendance_status", ""),
                "Verification": r.get("verification_status", ""),
                "Network IP": r.get("network_ip") or "-",
            }
            for r in rep_rows
        ])
        st.dataframe(df_rep, use_container_width=True, hide_index=True)
        st.download_button(
            "📥 Export Filtered Report (CSV)",
            data=df_rep.to_csv(index=False).encode("utf-8"),
            file_name=f"attendease_college_report_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )

# =========================================================================
# TAB 5: CAMPUS ACADEMIC WI-FI NETWORK POLICY
# =========================================================================
with tab_network:
    net_cfg = backend.get_network_config()
    with st.form("admin_network_policy_form"):
        n_name = st.text_input("Authorized Campus Wi-Fi Name:", value=net_cfg.get("campus_name", "University Academic Wi-Fi"))
        n_cidrs = st.text_area("Authorized IP CIDRs (comma-separated):", value=net_cfg.get("allowed_cidrs", ""))
        n_gws = st.text_input("Approved Gateways:", value=net_cfg.get("allowed_gateways", ""))
        n_enf = st.checkbox("Enforce Academic Wi-Fi Check", value=bool(net_cfg.get("enforce_campus_network", True)))
        if st.form_submit_button("💾 Save Campus Network Policy", use_container_width=True):
            ok_n, n_msg = backend.update_network_config(n_name, n_cidrs, n_gws, n_enf, updated_by=email, actor_role=actor_role)
            if ok_n:
                st.success(n_msg)
            else:
                st.error(n_msg)
