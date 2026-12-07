"""
AttendEase - Administrator Dashboard
Manages:
  1. Faculty Approval (Approve / Reject faculty accounts & individual assignments, Edit assignments)
  2. Academic Classes, Sections & Subjects Catalog (Add, Edit, Remove subjects & sections)
  3. College-Wide Attendance Reports (Filter by Year, Branch, Semester, Section, Subject, Faculty + CSV export)
  4. Authorized Campus Academic Wi-Fi Network Policy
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

sidebar("admin", name, email)

all_faculty = backend.get_all_faculty_with_assignments()
pending_faculty = [f for f in all_faculty if f.get("approval_status") == "PENDING"]
pending_assigns_cnt = sum(
    1 for f in all_faculty for a in f.get("assignments", []) if a.get("approval_status") == "PENDING"
)
all_subjects = backend.get_all_subjects_catalog()
pending_subject_requests = backend.admin_get_subject_requests(status_filter="PENDING")
all_students = backend.get_all_enrolled_students()

hero(
    f"Administrator Control Center 🛡️",
    "Approve faculty registrations, manage subject catalogs & optional sections, and audit college-wide attendance.",
    "UNIVERSITY ADMIN PORTAL",
    "🏛️",
)

c1, c2, c3, c4 = st.columns(4)
with c1:
    metric_card("⏳", "Pending Faculty", str(len(pending_faculty)), subtext="Awaiting account review", pill="Review" if pending_faculty else "Clear", pill_type="amber" if pending_faculty else "green")
with c2:
    metric_card("📋", "Pending Subjects", str(pending_assigns_cnt), subtext="Requested assignments", pill="Queue" if pending_assigns_cnt else "Synced", pill_type="amber" if pending_assigns_cnt else "green")
with c3:
    metric_card("📚", "Catalog Subjects", str(sum(1 for s in all_subjects if s.get("is_active"))), subtext=f"{len(pending_subject_requests)} subject requests pending", pill="Active", pill_type="blue")
with c4:
    metric_card("🎓", "Total Students", str(len(all_students)), subtext="Enrolled across branches", pill="Verified", pill_type="green")

st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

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
            Review faculty personal details, approve or reject accounts, and approve, reject, or edit individual subject assignments.
        </p>
    </div>
    """)

    filter_status = st.selectbox("Filter Faculty Status:", ["All", "PENDING", "APPROVED", "REJECTED"])
    faculty_list = backend.get_all_faculty_with_assignments(None if filter_status == "All" else filter_status)

    if not faculty_list:
        st.info("No faculty registrations match this filter.")
    else:
        configured_secs = backend.get_configured_sections()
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

                b_f1, b_f2, b_f3 = st.columns([1, 1, 2])
                with b_f1:
                    if st.button("✅ Approve Account", key=f"app_fac_{fac['id']}", use_container_width=True, disabled=(f_status == "APPROVED")):
                        ok_a, msg_a = backend.admin_set_faculty_status(actor_role, fac["id"], "APPROVED")
                        st.success(msg_a) if ok_a else st.error(msg_a)
                        st.rerun()
                with b_f2:
                    if st.button("❌ Reject Account", key=f"rej_fac_{fac['id']}", use_container_width=True, disabled=(f_status == "REJECTED")):
                        ok_r, msg_r = backend.admin_set_faculty_status(actor_role, fac["id"], "REJECTED")
                        st.warning(msg_r) if ok_r else st.error(msg_r)
                        st.rerun()

                assigns = fac.get("assignments", [])
                if not assigns:
                    st.caption("No teaching assignments requested.")
                else:
                    st.markdown("**Requested Teaching Assignments:**")
                    for a in assigns:
                        a_stat = a.get("approval_status", "PENDING")
                        sec_disp = backend.format_section_label(a.get("section"))
                        c_info, c_act1, c_act2 = st.columns([2.4, 0.8, 0.8])
                        with c_info:
                            st.markdown(
                                f"- **{a['subject_code']} — {a['subject_name']}** | "
                                f"{a['academic_year']} {a['branch']} Sem {a['semester']} | **{sec_disp}** | Status: `{a_stat}`"
                            )
                        with c_act1:
                            if st.button("Approve", key=f"app_asg_{a['id']}", use_container_width=True, disabled=(a_stat == "APPROVED")):
                                backend.admin_set_assignment_status(actor_role, a["id"], "APPROVED")
                                st.rerun()
                        with c_act2:
                            if st.button("Reject", key=f"rej_asg_{a['id']}", use_container_width=True, disabled=(a_stat == "REJECTED")):
                                backend.admin_set_assignment_status(actor_role, a["id"], "REJECTED")
                                st.rerun()

                        with st.expander(f"✏️ Edit Assignment ({a['subject_code']} — {sec_disp})"):
                            e_yr = st.selectbox("Academic Year", backend.ACADEMIC_YEARS, index=backend.ACADEMIC_YEARS.index(a["academic_year"]), key=f"eyr_{a['id']}")
                            e_br = st.selectbox("Branch", backend.BRANCHES, index=backend.BRANCHES.index(a["branch"]) if a["branch"] in backend.BRANCHES else 0, key=f"ebr_{a['id']}")
                            valid_sems = backend.YEAR_TO_SEMESTERS[e_yr]
                            sem_idx = valid_sems.index(a["semester"]) if a["semester"] in valid_sems else 0
                            e_sem = st.selectbox("Semester", valid_sems, index=sem_idx, key=f"esem_{a['id']}")
                            cur_sec_lbl = a["section"] if a["section"] in configured_secs else "Optional (All Sections)"
                            e_sec = st.selectbox("Section (Optional)", sec_choices, index=sec_choices.index(cur_sec_lbl), key=f"esec_{a['id']}")
                            avail_subs = backend.get_subjects_for_class(e_yr, e_br, e_sem)
                            if avail_subs:
                                s_map = {f"{s['subject_code']} — {s['subject_name']}": s["id"] for s in avail_subs}
                                e_sub_lbl = st.selectbox("Subject", list(s_map.keys()), key=f"esub_{a['id']}")
                                if st.button("💾 Save Assignment Changes", key=f"esave_{a['id']}"):
                                    ok_e, msg_e = backend.admin_edit_assignment(
                                        actor_role, a["id"], e_yr, e_br, e_sem, s_map[e_sub_lbl], backend.normalize_section(e_sec)
                                    )
                                    st.success(msg_e) if ok_e else st.error(msg_e)
                                    if ok_e:
                                        st.rerun()
                            else:
                                st.warning("No subjects exist for that class combination.")

# =========================================================================
# TAB 2: ACADEMIC SUBJECTS & SECTIONS MANAGEMENT
# =========================================================================
with tab_catalog:
    c_add_sub, c_sec_mgr = st.columns([1.4, 1], gap="large")

    with c_add_sub:
        st.markdown("#### ➕ Add New Subject to Academic Catalog")
        add_yr = st.selectbox("Academic Year", backend.ACADEMIC_YEARS, key="cat_add_yr")
        c_ab, c_as = st.columns(2)
        with c_ab:
            add_br = st.selectbox("Branch", backend.BRANCHES, key="cat_add_br")
        with c_as:
            add_sem = st.selectbox("Semester", backend.YEAR_TO_SEMESTERS[add_yr], key="cat_add_sem")

        with st.form("admin_add_subject_form"):
            sc1, sc2, sc3 = st.columns([1, 2, 1])
            with sc1:
                new_code = st.text_input("Subject Code *", placeholder="e.g. CS305")
            with sc2:
                new_name = st.text_input("Subject Name *", placeholder="e.g. Compiler Design")
            with sc3:
                new_room = st.text_input("Room", value="Room 201")
            btn_add_sub = st.form_submit_button("Add Subject →", use_container_width=True)

        if btn_add_sub:
            ok_s, _, s_msg = backend.admin_add_subject(actor_role, new_code, new_name, add_yr, add_br, add_sem, new_room)
            st.success(s_msg) if ok_s else st.error(s_msg)
            if ok_s:
                st.rerun()

    with c_sec_mgr:
        st.markdown("#### 🏷️ Configure Available Sections")
        cur_sections = backend.get_configured_sections()
        st.write("Active sections:", ", ".join(f"`{s}`" for s in cur_sections))
        with st.form("admin_add_section_form"):
            new_sec_in = st.text_input("Add Section Label:", placeholder="e.g. D or AI-1")
            if st.form_submit_button("➕ Add Section", use_container_width=True):
                ok_sec, sec_msg = backend.admin_add_section(actor_role, new_sec_in)
                st.success(sec_msg) if ok_sec else st.error(sec_msg)
                if ok_sec:
                    st.rerun()

        if len(cur_sections) > 1:
            rem_sec = st.selectbox("Remove Section:", cur_sections, key="sel_rem_sec")
            if st.button("🗑️ Remove Selected Section"):
                ok_rs, rs_msg = backend.admin_remove_section(actor_role, rem_sec)
                st.info(rs_msg) if ok_rs else st.error(rs_msg)
                st.rerun()

    st.divider()
    st.markdown("#### 📖 Existing Subjects Catalog (Edit / Remove)")
    cat_df = pd.DataFrame([
        {
            "ID": s["id"],
            "Code": s["subject_code"],
            "Subject Name": s["subject_name"],
            "Year": s.get("academic_year", ""),
            "Branch": s.get("branch", ""),
            "Semester": s.get("semester", ""),
            "Room": s.get("room", ""),
        }
        for s in all_subjects
    ])
    st.dataframe(cat_df, use_container_width=True, hide_index=True)

    if all_subjects:
        edit_opts = {f"{s['subject_code']} — {s['subject_name']} ({s.get('academic_year')} {s.get('branch')} Sem {s.get('semester')})": s for s in all_subjects}
        picked_lbl = st.selectbox("Select Subject to Edit or Remove:", list(edit_opts.keys()))
        picked_sub = edit_opts[picked_lbl]

        c_ed1, c_ed2 = st.columns([2, 1])
        with c_ed1:
            with st.form("edit_subject_form"):
                ec1, ec2 = st.columns([1, 2])
                with ec1:
                    u_code = st.text_input("Code", value=picked_sub["subject_code"])
                with ec2:
                    u_name = st.text_input("Name", value=picked_sub["subject_name"])
                ey_idx = backend.ACADEMIC_YEARS.index(picked_sub["academic_year"]) if picked_sub.get("academic_year") in backend.ACADEMIC_YEARS else 0
                u_yr = st.selectbox("Year", backend.ACADEMIC_YEARS, index=ey_idx, key="u_yr")
                eb_idx = backend.BRANCHES.index(picked_sub["branch"]) if picked_sub.get("branch") in backend.BRANCHES else 0
                u_br = st.selectbox("Branch", backend.BRANCHES, index=eb_idx, key="u_br")
                u_sems = backend.YEAR_TO_SEMESTERS[u_yr]
                es_idx = u_sems.index(picked_sub["semester"]) if picked_sub.get("semester") in u_sems else 0
                u_sem = st.selectbox("Semester", u_sems, index=es_idx, key="u_sem")
                if st.form_submit_button("💾 Save Subject Updates", use_container_width=True):
                    ok_u, u_msg = backend.admin_update_subject(actor_role, picked_sub["id"], u_code, u_name, u_yr, u_br, u_sem)
                    st.success(u_msg) if ok_u else st.error(u_msg)
                    if ok_u:
                        st.rerun()
        with c_ed2:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            if st.button("🗑️ Remove Subject from Catalog", use_container_width=True):
                ok_d, d_msg = backend.admin_delete_subject(actor_role, picked_sub["id"])
                st.warning(d_msg) if ok_d else st.error(d_msg)
                if ok_d:
                    st.rerun()

# =========================================================================
# TAB 3: COLLEGE-WIDE ATTENDANCE REPORTS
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
        f_br = st.selectbox("Branch", ["All"] + backend.BRANCHES, key="rep_br")
    with fc3:
        sem_opts = ["All"] + ([s for s in backend.YEAR_TO_SEMESTERS.get(f_yr, [])] if f_yr != "All" else [str(i) for i in range(1, 9)])
        f_sem = st.selectbox("Semester", sem_opts, key="rep_sem")
    with fc4:
        f_sec = st.selectbox("Section", ["All"] + backend.get_configured_sections(), key="rep_sec")
    with fc5:
        sub_opts = {"All": "All"}
        for s in all_subjects:
            sub_opts[f"{s['subject_code']} — {s['subject_name']}"] = s["id"]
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
# TAB 4: CAMPUS ACADEMIC WI-FI NETWORK POLICY
# =========================================================================
with tab_network:
    net_cfg = backend.get_network_config()
    with st.form("admin_network_policy_form"):
        n_name = st.text_input("Authorized Campus Wi-Fi Name:", value=net_cfg.get("campus_name", "University Academic Wi-Fi"))
        n_cidrs = st.text_area("Authorized IP CIDRs (comma-separated):", value=net_cfg.get("allowed_cidrs", ""))
        n_gws = st.text_input("Approved Gateways:", value=net_cfg.get("allowed_gateways", ""))
        n_enf = st.checkbox("Enforce Academic Wi-Fi Check", value=bool(net_cfg.get("enforce_campus_network", True)))
        if st.form_submit_button("💾 Save Campus Network Policy", use_container_width=True):
            ok_n, n_msg = backend.update_network_config(n_name, n_cidrs, n_gws, n_enf, updated_by=email)
            st.success(n_msg) if ok_n else st.error(n_msg)
