"""
AttendEase - Faculty Command Center
Displays only Admin-approved teaching assignments as subject cards,
enforces account & assignment approval checks before starting 10s dynamic QR sessions,
loads eligible students (specific section vs NULL all sections), and provides subject/date reports.
"""

import base64
from datetime import datetime
import io
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

from services.ui import apply_theme, hero, metric_card, sidebar, html
import backend
import services.qr_service as qr_service

st.set_page_config(
    page_title="Faculty Dashboard | AttendEase",
    page_icon="🌿",
    layout="wide",
)

apply_theme()

if not st.session_state.get("logged_in"):
    st.switch_page("app.py")

if st.session_state.get("role") != "faculty":
    st.error("You are not authorized to view the Faculty Command Center.")
    if st.button("Return to Login"):
        st.switch_page("app.py")
    st.stop()

user_id = st.session_state.get("user_id")
actor_role = st.session_state.get("role", "unauthorized")
if not user_id:
    st.error("Security Violation: Authenticated faculty identity is missing.")
    st.stop()
backend.restore_supabase_session(st.session_state)
fac_prof = backend.get_faculty_profile(user_id)
if not fac_prof.get("found"):
    st.error(
        fac_prof.get("error")
        or "Faculty profile not found. Please complete faculty registration or contact the Administrator."
    )
    st.stop()
name = fac_prof.get("full_name") or st.session_state.get("name", "Faculty")
email = fac_prof.get("email") or st.session_state.get("email", "")
department = fac_prof.get("department") or st.session_state.get("department", "CSE")
approval_status = fac_prof.get("approval_status", "PENDING")

sidebar("faculty", name, email)

all_assignments = backend.get_faculty_assignments(user_id, approved_only=False)
approved_assignments = backend.get_faculty_assignments(user_id, approved_only=True)
faculty_sessions = backend.get_all_sessions(faculty_id=user_id)
active_sessions = [s for s in backend.get_active_sessions() if s.get("faculty_id") == user_id]
pending_manual_reqs = [
    r for r in backend.get_manual_verification_requests()
    if r.get("status") == "pending" and any(s["id"] == r.get("session_id") for s in faculty_sessions)
]

hero(
    f"Welcome, {name} 👋",
    f"Employee ID: <b>{fac_prof.get('employee_id', 'N/A')}</b> • Dept: {department} • Account Status: <b>{approval_status}</b>",
    "FACULTY COMMAND CENTER",
    "👨‍🏫",
)

# Gate pending or rejected faculty immediately
if approval_status != "APPROVED":
    status_color = "#D97706" if approval_status == "PENDING" else "#DC2626"
    status_bg = "#FFFDF6" if approval_status == "PENDING" else "#FFF8F8"
    html(f"""
    <div class="ae-card" style="border-left:6px solid {status_color}; background:{status_bg}; padding:24px;">
        <h3 style="margin:0 0 6px 0; color:#1E382B;">⏳ Faculty Account Status: {approval_status}</h3>
        <p style="font-size:13.5px; color:#4E6355; margin:0;">
            Your account must be <b>APPROVED</b> by the University Administrator before you can start attendance sessions.
            Faculty cannot self-approve accounts or teaching assignments.
        </p>
    </div>
    """)
    st.markdown("#### 📋 Your Submitted Teaching Assignments")
    if all_assignments:
        st.dataframe(pd.DataFrame([
            {
                "Subject": f"{a.get('subject_code') or 'TBD'} — {a['subject_name']}",
                "Year": a["academic_year"],
                "Branch": a["branch"],
                "Semester": a["semester"],
                "Section": a["section_label"],
                "Approval Status": a["approval_status"],
            }
            for a in all_assignments
        ]), use_container_width=True, hide_index=True)
    else:
        st.info("No teaching assignments found.")
    st.stop()

# Approved faculty metrics
c1, c2, c3, c4 = st.columns(4)
with c1:
    metric_card("📚", "Approved Subjects", str(len(approved_assignments)), subtext=f"{len(all_assignments)} total requested", pill="Approved", pill_type="green")
with c2:
    metric_card(
        "⚡", "Active Sessions", str(len(active_sessions)),
        subtext="10s dynamic QR",
        pill="Live Now" if active_sessions else "Idle",
        pill_type="green" if active_sessions else "blue",
    )
with c3:
    total_eligible = sum(a["eligible_student_count"] for a in approved_assignments)
    metric_card("👥", "Class Seats", str(total_eligible), subtext="Across approved classes", pill="Eligible", pill_type="blue")
with c4:
    metric_card("🗓️", "Sessions Conducted", str(len(faculty_sessions)), subtext=f"{len(pending_manual_reqs)} manual reqs", pill="Logged", pill_type="green")

st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)

tab_subjects, tab_live, tab_reports = st.tabs([
    "📚 Approved Subjects & Live QR",
    "👥 Live Session Roster & Overrides",
    "📊 Attendance Reports & Export",
])

# =========================================================================
# TAB 1: APPROVED SUBJECT CARDS & LIVE 10s DYNAMIC QR PROJECTOR
# =========================================================================
with tab_subjects:
    if active_sessions:
        st_autorefresh(interval=1000, key="qr_timer_refresh")
        current_sess = active_sessions[0]
        sess_id = current_sess["id"]
        interval_sec = int(current_sess.get("qr_interval_seconds") or qr_service.QR_VALIDITY_SECONDS)
        tok_hash = str(current_sess.get("session_token_hash") or "")

        qr_image, current_token, seconds_left, full_qr_payload = qr_service.generate_qr_image(
            session_id=sess_id,
            session_name=current_sess.get("subject_name", ""),
            session_token_hash=tok_hash,
            interval_seconds=interval_sec,
        )
        breakdown = backend.get_session_attendance_breakdown(sess_id)
        present_cnt = breakdown["present_count"]
        eligible_cnt = breakdown["eligible_count"]
        att_pct = breakdown["attendance_pct"]
        sec_disp = backend.format_section_label(current_sess.get("section"))

        html(f"""
        <div class="ae-card" style="border: 2px solid #2E7D32; background:#F8FCF7; margin-bottom:18px;">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:14px;">
                <div>
                    <div style="display:inline-flex; align-items:center; gap:6px; padding:4px 12px; background:#D7EBD4; border-radius:100px; font-size:11px; font-weight:700; color:#1E382B;">
                        <span class="pulsing-dot"></span> ACTIVE SESSION • {current_sess.get('academic_year') or ''} {current_sess.get('branch') or ''} Sem {current_sess.get('semester') or ''} • {sec_disp}
                    </div>
                    <h2 style="font-size:25px; font-weight:800; color:#1E382B; margin:8px 0 4px 0;">{current_sess['subject_name']}</h2>
                    <div style="font-size:13px; color:#4E6355;">Topic: <b>{current_sess.get('topic', '')}</b> • Session ID: <code>{sess_id}</code></div>
                </div>
                <div style="text-align:center; background:#FFFFFF; border:1px solid #C8D9C5; border-radius:16px; padding:12px 24px;">
                    <div style="font-size:11px; font-weight:700; color:#69786E; text-transform:uppercase;">Live Attendance</div>
                    <div style="font-size:28px; font-weight:800; color:#2E7D32;">{present_cnt} / {eligible_cnt}</div>
                    <div style="font-size:11px; color:#4E6355;">{att_pct}% Present</div>
                </div>
            </div>
        </div>
        """)

        col_qr, col_lists = st.columns([1.0, 1.2], gap="large")

        with col_qr:
            buffered = io.BytesIO()
            qr_image.save(buffered, format="PNG")
            img_b64 = base64.b64encode(buffered.getvalue()).decode()

            html(f"""
            <div style="text-align:center; background:#FFFFFF; border:2px solid #1E382B; border-radius:22px; padding:20px; box-shadow:0 12px 35px rgba(30,56,43,0.12); margin-bottom:12px;">
                <div style="display:inline-flex; align-items:center; gap:8px; padding:4px 14px; background:#EBF2E9; border-radius:100px; font-size:12px; font-weight:700; color:#2E7D32; margin-bottom:10px;">
                    🛡️ DYNAMIC QR (AUTO-REFRESHES EVERY {interval_sec}s)
                </div>
                <div style="margin: 6px auto; max-width: 310px;">
                    <img src="data:image/png;base64,{img_b64}" style="width:100%; border-radius:14px;" alt="Dynamic QR" />
                </div>
                <div style="margin-top:10px; display:flex; justify-content:space-between; align-items:center; background:#F7F9F6; border:1px solid #DFE6DC; border-radius:12px; padding:10px 16px;">
                    <div style="text-align:left;">
                        <div style="font-size:10.5px; font-weight:700; color:#69786E; text-transform:uppercase;">Live Token</div>
                        <div style="font-size:14px; font-weight:800; font-family:monospace; color:#1E382B;">{current_token}</div>
                    </div>
                    <div style="text-align:right;">
                        <div style="font-size:10.5px; font-weight:700; color:#69786E; text-transform:uppercase;">Next Refresh In</div>
                        <div style="font-size:16px; font-weight:800; color:{'#DC2626' if seconds_left <= 3 else '#2E7D32'};">⏳ {seconds_left}s</div>
                    </div>
                </div>
            </div>
            """)

            with st.expander("📋 Signed QR Payload (Glare Fallback)"):
                st.code(full_qr_payload, language="text")

            if st.button("🛑 End Attendance Session", type="primary", use_container_width=True):
                if backend.end_faculty_session(sess_id, actor_faculty_id=user_id, actor_role=actor_role):
                    st.success("Attendance session ended!")
                    st.rerun()
                else:
                    st.error("Unauthorized: You can only end your own attendance session.")

        with col_lists:
            sub_tab_ver, sub_tab_pend = st.tabs([
                f"✅ Verified Students ({len(breakdown['present_students'])})",
                f"⏳ Pending Students ({len(breakdown['pending_students'])})",
            ])
            with sub_tab_ver:
                if not breakdown["present_students"]:
                    st.info("Waiting for students to scan QR & complete live face verification...")
                else:
                    st.dataframe(pd.DataFrame([
                        {
                            "Roll No": s["roll_no"],
                            "Student Name": s["name"],
                            "Section": s["section"],
                            "Cosine Sim": f"{float(s['confidence_score']):.3f}" if s.get("confidence_score") else "-",
                            "Timestamp": s.get("marked_at", ""),
                        }
                        for s in breakdown["present_students"]
                    ]), use_container_width=True, hide_index=True)

            with sub_tab_pend:
                if not breakdown["pending_students"]:
                    st.success("All eligible students have checked in!")
                else:
                    st.dataframe(pd.DataFrame([
                        {
                            "Roll No": s["roll_no"],
                            "Student Name": s["name"],
                            "Branch / Sem": f"{s['branch']} Sem {s['semester']}",
                            "Section": s["section"],
                            "Face Enrolled": "✅" if s.get("face_enrolled") else "⏳",
                        }
                        for s in breakdown["pending_students"]
                    ]), use_container_width=True, hide_index=True)

        st.divider()

    # Always show Approved Teaching Assignments as subject cards
    html("""
    <div style="margin-bottom:14px;">
        <h3 style="margin-bottom:4px; font-size:20px;">Your Approved Teaching Assignments</h3>
        <p style="font-size:13.5px; color:#69786E; margin:0;">
            Only Administrator-approved assignments appear below. Click <b>Start Attendance</b> on any subject card to launch a 10s dynamic QR session.
        </p>
    </div>
    """)

    if not approved_assignments:
        st.warning("You have no approved teaching assignments yet. Contact the Administrator to approve your subject assignments.")
    else:
        dur_choice = st.selectbox("Session Window Duration (for Start Attendance):", [10, 15, 20, 30, 45, 60], index=1, format_func=lambda m: f"{m} minutes")
        cols = st.columns(2, gap="large")
        for idx, asg in enumerate(approved_assignments):
            with cols[idx % 2]:
                sec_badge = asg["section_label"]
                sub_code_disp = asg.get("subject_code") or "TBD"
                html(f"""
                <div class="ae-card" style="padding:20px; margin-bottom:12px; border:1px solid #C8D9C5;">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                        <span style="font-size:11px; font-weight:700; color:#2E7D32; background:#EBF2E9; padding:3px 10px; border-radius:100px;">
                            {sub_code_disp} • APPROVED
                        </span>
                        <span class="ae-metric-pill pill-blue">{sec_badge}</span>
                    </div>
                    <div style="font-size:18px; font-weight:800; color:#1E382B; margin-bottom:4px;">{asg['subject_name']}</div>
                    <div style="font-size:13px; color:#4E6355; margin-bottom:10px;">
                        <b>{asg['academic_year']}</b> • <b>{asg['branch']}</b> • Semester <b>{asg['semester']}</b>
                    </div>
                    <div style="font-size:12.5px; color:#69786E; padding-top:8px; border-top:1px solid #EEF3EC;">
                        👥 Total Enrolled Eligible Students: <b>{asg['eligible_student_count']}</b>
                    </div>
                </div>
                """)
                topic_in = st.text_input("Lecture Topic (optional):", key=f"topic_{asg['id']}", placeholder=f"e.g. {asg['subject_name']} Lecture")
                if st.button(
                    f"🚀 Start Attendance ({sub_code_disp} — {sec_badge})",
                    key=f"start_{asg['id']}",
                    type="primary",
                    use_container_width=True,
                    disabled=bool(active_sessions),
                ):
                    ok_s, _, _, s_msg = backend.start_assignment_attendance_session(
                        faculty_id=user_id,
                        assignment_id=asg["id"],
                        topic=topic_in,
                        duration_minutes=dur_choice,
                        qr_interval_seconds=10,
                    )
                    if ok_s:
                        st.success(s_msg)
                        st.rerun()
                    else:
                        st.error(s_msg)

# =========================================================================
# TAB 2: LIVE ATTENDANCE ROSTER & ELIGIBLE OVERRIDES
# =========================================================================
with tab_live:
    if not faculty_sessions:
        st.info("No attendance sessions conducted yet.")
    else:
        sess_opts = {
            f"{s['subject_name']} [{backend.format_section_label(s.get('section'))}] — {s.get('status', '').upper()} ({str(s.get('created_at',''))[:16]})": s["id"]
            for s in faculty_sessions
        }
        sel_lbl = st.selectbox("Select Session:", list(sess_opts.keys()))
        target_sid = sess_opts[sel_lbl]
        bd = backend.get_session_attendance_breakdown(target_sid)

        c_r1, c_r2 = st.columns([1.6, 1], gap="large")
        with c_r1:
            st.markdown(f"**Attendance Count: {bd['present_count']} / {bd['eligible_count']} Eligible Students ({bd['attendance_pct']}%)**")
            if not bd["present_students"]:
                st.info("No students checked in for this session yet.")
            else:
                st.dataframe(pd.DataFrame([
                    {
                        "Roll No": s["roll_no"],
                        "Name": s["name"],
                        "Section": s["section"],
                        "Verification": s.get("verification_status", "VERIFIED"),
                        "Cosine Sim": f"{float(s['confidence_score']):.3f}" if s.get("confidence_score") else "-",
                        "Timestamp": s.get("marked_at", ""),
                    }
                    for s in bd["present_students"]
                ]), use_container_width=True, hide_index=True)

            sess_reqs = [r for r in pending_manual_reqs if r.get("session_id") == target_sid]
            if sess_reqs:
                st.markdown("**🛟 Pending In-Class Verification Requests**")
                for req in sess_reqs:
                    with st.container(border=True):
                        st.markdown(f"**{req['student_name']}** — *{req['reason']}*")
                        b1, b2 = st.columns(2)
                        with b1:
                            if st.button("✅ Approve Present", key=f"f_app_{req['id']}", use_container_width=True):
                                ok_m = backend.resolve_manual_verification_request(req["id"], True, name, actor_faculty_id=user_id)
                                if not ok_m:
                                    st.error("Student is not eligible or session belongs to another faculty.")
                                st.rerun()
                        with b2:
                            if st.button("❌ Reject", key=f"f_rej_{req['id']}", use_container_width=True):
                                backend.resolve_manual_verification_request(req["id"], False, name, actor_faculty_id=user_id)
                                st.rerun()

        with c_r2:
            st.markdown("**Manual Override (Eligible Students Only)**")
            if not bd["eligible_students"]:
                st.caption("No eligible students enrolled in this class/section.")
            else:
                with st.form("faculty_eligible_override_form"):
                    stu_map = {f"{s['name']} ({s['roll_no']} — Sec {s['section']})": s for s in bd["eligible_students"]}
                    pick_stu = st.selectbox("Eligible Student:", list(stu_map.keys()))
                    ov_stat = st.selectbox("Status:", ["Present", "Absent", "Late", "Excused"])
                    if st.form_submit_button("Apply Override →", use_container_width=True):
                        chosen = stu_map[pick_stu]
                        ok_ov = backend.manual_mark_student(target_sid, chosen["id"], chosen["name"], ov_stat.lower(), actor_faculty_id=user_id)
                        if ok_ov:
                            st.success(f"Updated {chosen['name']} to {ov_stat}.")
                            st.rerun()
                        else:
                            st.error("Cannot mark unauthorized students outside the session's class/section.")

# =========================================================================
# TAB 3: FACULTY ATTENDANCE REPORTS (SUBJECT-WISE & DATE-WISE)
# =========================================================================
with tab_reports:
    rep = backend.get_faculty_attendance_report(user_id)

    st.markdown("#### 📚 Subject-Wise Attendance Summary")
    if rep["subject_summary"]:
        df_sub = pd.DataFrame(rep["subject_summary"])
        st.dataframe(df_sub, use_container_width=True, hide_index=True)
    else:
        st.info("No approved subjects available yet.")

    st.markdown("#### 📅 Date-Wise Session History")
    if rep["date_history"]:
        df_hist = pd.DataFrame(rep["date_history"])
        st.dataframe(df_hist, use_container_width=True, hide_index=True)
        st.download_button(
            "📥 Download Faculty Attendance Report (CSV)",
            data=df_hist.to_csv(index=False).encode("utf-8"),
            file_name=f"faculty_report_{datetime.now().strftime('%Y%m%d')}.csv",
            mime="text/csv",
        )
    else:
        st.info("No sessions recorded yet.")
