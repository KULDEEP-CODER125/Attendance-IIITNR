"""
AttendEase - Premium Botanical UI Design System
Provides reusable themes, components, cards, and custom CSS styling.
"""

import html as html_lib
import streamlit as st


def html(content: str):
    """Renders HTML safely by stripping line indentation so Markdown never treats it as code blocks."""
    cleaned = " ".join(line.strip() for line in content.strip().split("\n"))
    st.markdown(cleaned, unsafe_allow_html=True)


def apply_theme():
    """Applies the AttendEase signature botanical design theme."""
    st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=Playfair+Display:ital,wght@0,600;0,700;1,600&display=swap');

    :root {
        --cream: #F7F6F0;
        --cream-light: #FCFCF9;
        --cream-card: #FFFFFF;
        --forest-dark: #1E382B;
        --forest-mid: #2C4D3B;
        --forest-light: #3E6B52;
        --sage: #D8E4D5;
        --sage-soft: #EBF2E9;
        --mint-accent: #7EA172;
        --text-primary: #1C2621;
        --text-muted: #69786E;
        --text-subtle: #9AA79E;
        --border-soft: #E2EAE0;
        --border-mid: #CBD8C8;
        --success: #2E7D32;
        --warning: #D97706;
        --danger: #DC2626;
        --info: #2563EB;
    }

    /* Global reset */
    html, body, [class*="css"], .stApp {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
        background-color: var(--cream) !important;
        color: var(--text-primary);
    }

    #MainMenu, footer, header[data-testid="stHeader"] {
        background: transparent !important;
    }

    .block-container {
        max-width: 1220px !important;
        padding-top: 1.8rem !important;
        padding-bottom: 3.5rem !important;
    }

    /* Typography */
    h1, h2, h3, .brand-font {
        font-family: 'Playfair Display', Georgia, serif !important;
        color: var(--forest-dark) !important;
        letter-spacing: -0.02em;
    }

    /* Modern elevated cards */
    .ae-card {
        background: var(--cream-card);
        border: 1px solid var(--border-soft);
        border-radius: 20px;
        padding: 24px;
        box-shadow: 0 10px 30px -5px rgba(30, 56, 43, 0.05);
        transition: transform 0.25s ease, box-shadow 0.25s ease;
        margin-bottom: 20px;
    }

    .ae-card:hover {
        box-shadow: 0 16px 36px -6px rgba(30, 56, 43, 0.09);
    }

    /* Hero Banner */
    .ae-hero {
        background: linear-gradient(135deg, #1E382B 0%, #2E533F 65%, #3E6B52 100%);
        border-radius: 26px;
        padding: 38px 42px;
        color: white;
        position: relative;
        overflow: hidden;
        margin-bottom: 28px;
        box-shadow: 0 18px 45px -10px rgba(30, 56, 43, 0.25);
    }

    .ae-hero::after {
        content: "";
        position: absolute;
        top: -40px;
        right: -40px;
        width: 200px;
        height: 200px;
        border-radius: 50%;
        background: radial-gradient(circle, rgba(255,255,255,0.12) 0%, rgba(255,255,255,0) 70%);
        pointer-events: none;
    }

    .ae-hero h1 {
        color: #FFFFFF !important;
        font-size: 34px !important;
        font-weight: 700;
        margin: 6px 0 10px 0 !important;
    }

    .ae-hero p {
        color: #DDE8DA;
        font-size: 15px;
        line-height: 1.6;
        margin: 0;
        max-width: 650px;
    }

    .ae-tag {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 4px 12px;
        background: rgba(255, 255, 255, 0.15);
        border: 1px solid rgba(255, 255, 255, 0.22);
        border-radius: 100px;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1.5px;
        text-transform: uppercase;
        color: #E2EDE0;
        margin-bottom: 8px;
    }

    /* Metric Card */
    .ae-metric {
        background: #FFFFFF;
        border: 1px solid var(--border-soft);
        border-radius: 18px;
        padding: 20px 22px;
        box-shadow: 0 4px 20px -3px rgba(30, 56, 43, 0.05);
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        height: 100%;
        transition: transform 0.2s ease, border-color 0.2s ease;
    }

    .ae-metric:hover {
        transform: translateY(-3px);
        border-color: var(--mint-accent);
    }

    .ae-metric-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 12px;
    }

    .ae-metric-icon {
        width: 42px;
        height: 42px;
        border-radius: 12px;
        background: var(--sage-soft);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 20px;
    }

    .ae-metric-pill {
        font-size: 11px;
        font-weight: 700;
        padding: 3px 10px;
        border-radius: 100px;
    }

    .ae-metric-value {
        font-size: 32px;
        font-weight: 800;
        color: var(--forest-dark);
        line-height: 1.1;
        letter-spacing: -0.03em;
        margin-bottom: 4px;
    }

    .ae-metric-label {
        font-size: 13px;
        font-weight: 600;
        color: var(--text-muted);
    }

    .ae-metric-sub {
        font-size: 12px;
        color: var(--text-subtle);
        margin-top: 6px;
    }

    /* Pills & Status */
    .pill-green {
        background: #E8F5E9;
        color: #2E7D32;
        border: 1px solid #C8E6C9;
    }

    .pill-amber {
        background: #FEF3C7;
        color: #B45309;
        border: 1px solid #FDE68A;
    }

    .pill-red {
        background: #FEE2E2;
        color: #B91C1C;
        border: 1px solid #FECACA;
    }

    .pill-blue {
        background: #EFF6FF;
        color: #1D4ED8;
        border: 1px solid #BFDBFE;
    }

    .pill-slate {
        background: #F1F5F9;
        color: #475569;
        border: 1px solid #CBD5E1;
    }

    .pill-sage {
        background: #EBF2E9;
        color: #1E382B;
        border: 1px solid #C8DAC4;
    }

    /* Form and Inputs */
    [data-testid="stForm"] {
        background: #FFFFFF !important;
        border: 1px solid var(--border-soft) !important;
        border-radius: 20px !important;
        padding: 24px 26px !important;
        box-shadow: 0 10px 30px -6px rgba(30, 56, 43, 0.06) !important;
    }

    .stTextInput input, .stSelectbox [data-baseweb="select"], .stTextArea textarea, .stNumberInput input {
        background: #FAFAF7 !important;
        border: 1px solid #DFE6DC !important;
        border-radius: 12px !important;
        min-height: 44px !important;
        color: var(--text-primary) !important;
        font-size: 14px !important;
        transition: all 0.2s ease !important;
    }

    .stTextInput input:focus, .stTextArea textarea:focus {
        border-color: var(--forest-mid) !important;
        box-shadow: 0 0 0 3px rgba(44, 77, 59, 0.12) !important;
        background: #FFFFFF !important;
    }

    /* Primary & Secondary Buttons */
    .stButton > button, .stFormSubmitButton > button {
        background: linear-gradient(135deg, #1E382B 0%, #2C4D3B 100%) !important;
        color: #FFFFFF !important;
        border: none !important;
        border-radius: 12px !important;
        min-height: 44px !important;
        font-weight: 700 !important;
        font-size: 14px !important;
        letter-spacing: 0.01em !important;
        box-shadow: 0 6px 18px -3px rgba(30, 56, 43, 0.22) !important;
        transition: all 0.2s ease !important;
    }

    .stButton > button[kind="secondary"] {
        background: #FFFFFF !important;
        color: #1E382B !important;
        border: 1px solid #C8DAC4 !important;
        box-shadow: 0 2px 8px -2px rgba(30, 56, 43, 0.08) !important;
    }

    .stButton > button:hover, .stFormSubmitButton > button:hover {
        background: linear-gradient(135deg, #264737 0%, #355E48 100%) !important;
        transform: translateY(-1px) !important;
        box-shadow: 0 10px 22px -3px rgba(30, 56, 43, 0.28) !important;
    }

    .stButton > button[kind="secondary"]:hover {
        background: #EBF2E9 !important;
        border-color: #2C4D3B !important;
        box-shadow: 0 4px 12px -2px rgba(30, 56, 43, 0.14) !important;
    }

    /* Streamlit Tabs */
    .stTabs [data-baseweb="tab-list"] {
        gap: 6px !important;
        background-color: var(--sage-soft) !important;
        padding: 5px !important;
        border-radius: 14px !important;
        border: 1px solid var(--border-soft) !important;
        flex-wrap: wrap !important;
    }

    .stTabs [data-baseweb="tab"] {
        border-radius: 10px !important;
        padding: 8px 16px !important;
        font-weight: 700 !important;
        font-size: 13.5px !important;
        color: var(--text-muted) !important;
        border: none !important;
        background: transparent !important;
        transition: all 0.2s ease !important;
    }

    .stTabs [aria-selected="true"] {
        background-color: #FFFFFF !important;
        color: var(--forest-dark) !important;
        box-shadow: 0 4px 12px rgba(30, 56, 43, 0.08) !important;
    }

    /* Profile & Subject Breakdown Cards */
    .ae-profile-banner {
        background: #FFFFFF;
        border: 1px solid var(--border-soft);
        border-left: 5px solid #2C4D3B;
        border-radius: 18px;
        padding: 18px 22px;
        margin-bottom: 16px;
        box-shadow: 0 6px 20px -5px rgba(30, 56, 43, 0.06);
    }

    .ae-subject-row {
        background: #FFFFFF;
        border: 1px solid var(--border-soft);
        border-radius: 16px;
        padding: 16px 20px;
        margin-bottom: 12px;
        box-shadow: 0 4px 16px -4px rgba(30, 56, 43, 0.05);
        transition: border-color 0.2s ease;
    }
    .ae-subject-row:hover {
        border-color: var(--forest-light);
    }

    .ae-empty-box {
        background: #FFFFFF;
        border: 1px dashed #B9CEB4;
        border-radius: 18px;
        padding: 28px 22px;
        text-align: center;
        margin: 12px 0;
    }

    /* Mobile & Smaller-Screen Responsiveness */
    @media (max-width: 768px) {
        .block-container {
            padding: 1rem 0.9rem 2rem !important;
        }
        .ae-hero {
            padding: 20px 18px !important;
            border-radius: 18px !important;
        }
        .ae-hero h1 {
            font-size: 24px !important;
        }
        .ae-metric-value {
            font-size: 24px !important;
        }
        [data-testid="stForm"] {
            padding: 18px 16px !important;
        }
        [data-testid="column"] {
            width: 100% !important;
            flex: 1 1 100% !important;
        }
    }

    /* Sidebar Styling */
    [data-testid="stSidebar"] {
        background-color: #F1F4EE !important;
        border-right: 1px solid var(--border-soft) !important;
    }

    /* Biometric Viewfinder Frame */
    .biometric-frame {
        border: 2px dashed #3E6B52;
        border-radius: 20px;
        padding: 16px;
        background: rgba(235, 242, 233, 0.6);
        text-align: center;
        margin-top: 10px;
        margin-bottom: 15px;
        position: relative;
    }

    .biometric-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 5px 12px;
        border-radius: 100px;
        font-size: 12px;
        font-weight: 700;
        background: #1E382B;
        color: #EBF2E9;
        margin-bottom: 12px;
    }

    /* Animations */
    @keyframes pulseSoft {
        0%, 100% { transform: scale(1); opacity: 1; }
        50% { transform: scale(1.05); opacity: 0.85; }
    }

    .pulsing-dot {
        width: 9px;
        height: 9px;
        border-radius: 50%;
        display: inline-block;
        background-color: #10B981;
        box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.25);
        animation: pulseSoft 2s infinite ease-in-out;
    }

    /* Table & Dataframe Container */
    [data-testid="stDataFrame"] {
        border-radius: 16px !important;
        overflow: hidden !important;
        border: 1px solid var(--border-soft) !important;
    }
    </style>
    """, unsafe_allow_html=True)


def hero(title: str, subtitle: str, tag: str = "SMART ATTENDANCE", icon: str = "🌿"):
    """Renders the top elevated hero banner."""
    html(f"""
    <div class="ae-hero">
        <div class="ae-tag">{icon} {tag}</div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
    </div>
    """)


def metric_card(icon: str, label: str, value: str, subtext: str = "", pill: str = "", pill_type: str = "green"):
    """Renders an elevated metric card."""
    pill_html = ""
    if pill:
        pill_html = f'<div class="ae-metric-pill pill-{pill_type}">{pill}</div>'

    sub_html = f'<div class="ae-metric-sub">{subtext}</div>' if subtext else ""

    html(f"""
    <div class="ae-metric">
        <div class="ae-metric-top">
            <div class="ae-metric-icon">{icon}</div>
            {pill_html}
        </div>
        <div>
            <div class="ae-metric-value">{value}</div>
            <div class="ae-metric-label">{label}</div>
            {sub_html}
        </div>
    </div>
    """)


def empty_state(icon: str, title: str, subtitle: str):
    """Renders a cohesive empty state card in sage-green and white."""
    html(f"""
    <div class="ae-empty-box">
        <div style="font-size:32px; margin-bottom:8px;">{icon}</div>
        <div style="font-size:16px; font-weight:700; color:#1E382B; margin-bottom:4px;">{title}</div>
        <div style="font-size:13.5px; color:#4E5E56; max-width:520px; margin:0 auto;">{subtitle}</div>
    </div>
    """)


def attendance_threshold_guard(attended: int, total: int, required_pct: int = 75):
    """
    Renders an intelligent attendance safety guardrail.
    Calculates whether the student is safe, at risk (<75%), or has no sessions recorded yet.
    """
    if total <= 0:
        html("""
        <div class="ae-card" style="border-left: 6px solid #64748B;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                <div style="display:flex; align-items:center; gap:8px;">
                    <span style="font-size:22px;">📘</span>
                    <span style="font-weight:700; font-size:16px; color:#1E382B;">75% Attendance Guardrail</span>
                </div>
                <span class="ae-metric-pill pill-slate">No Records</span>
            </div>
            <p style="font-size:14px; color:#3D4E47; margin:0; line-height:1.5;">
                No attendance records yet for your enrolled curriculum subjects. Your live percentage and 75% eligibility standing will appear once faculty run sessions.
            </p>
        </div>
        """)
        return

    current_pct = round((attended / total) * 100, 1)

    is_safe = current_pct >= required_pct

    if is_safe:
        # Calculate how many future classes student can skip while staying >= 75%
        # (attended) / (total + x) >= 0.75  =>  total + x <= attended / 0.75  =>  x <= (attended / 0.75) - total
        allowed_miss = max(0, int((attended / (required_pct / 100.0)) - total))
        card_class = "pill-green"
        icon = "🛡️"
        status_text = "Good Standing"
        message = f"You are safely above the <b>{required_pct}%</b> mandatory threshold! You can afford to miss <b>{allowed_miss}</b> more class(es) without falling below."
    else:
        # Calculate how many consecutive classes student MUST attend to cross 75%
        # (attended + y) / (total + y) >= 0.75 => attended + y >= 0.75*total + 0.75*y => 0.25*y >= 0.75*total - attended
        req_fraction = required_pct / 100.0
        needed = max(1, int(((req_fraction * total) - attended) / (1.0 - req_fraction) + 0.999))
        card_class = "pill-red" if current_pct < 65 else "pill-amber"
        icon = "⚠️"
        status_text = "Attendance Warning"
        message = f"Your attendance is below <b>{required_pct}%</b>. You must attend the next <b>{needed} consecutive classes</b> to regain exam eligibility."

    html(f"""
    <div class="ae-card" style="border-left: 6px solid {'#2E7D32' if is_safe else '#D97706'};">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
            <div style="display:flex; align-items:center; gap:8px;">
                <span style="font-size:22px;">{icon}</span>
                <span style="font-weight:700; font-size:16px; color:#1E382B;">75% Attendance Guardrail</span>
            </div>
            <span class="ae-metric-pill {card_class}">{status_text}</span>
        </div>
        <p style="font-size:14px; color:#3D4E47; margin:0 0 12px 0; line-height:1.5;">
            {message}
        </p>
        <div style="display:flex; align-items:center; gap:12px;">
            <div style="flex-grow:1; background:#E5EDE1; height:8px; border-radius:99px; overflow:hidden;">
                <div style="background:{'#2E7D32' if is_safe else '#D97706'}; width:{min(100, current_pct)}%; height:100%; border-radius:99px;"></div>
            </div>
            <span style="font-size:13px; font-weight:700; color:#1E382B;">{current_pct}% / {required_pct}%</span>
        </div>
    </div>
    """)


def status_badge(status: str) -> str:
    """Returns HTML for a status badge."""
    s = str(status).strip().lower()
    if s in ["present", "verified", "active"]:
        return '<span class="ae-metric-pill pill-green">● Present</span>'
    elif s in ["late"]:
        return '<span class="ae-metric-pill pill-amber">▲ Late</span>'
    elif s in ["absent"]:
        return '<span class="ae-metric-pill pill-red">✕ Absent</span>'
    elif s in ["excused"]:
        return '<span class="ae-metric-pill pill-blue">◆ Excused</span>'
    else:
        return f'<span class="ae-metric-pill pill-green">{html_lib.escape(status.title())}</span>'


def clear_attendance_verification_state(state=None):
    """Clears all Stage 1/2/3 verification state keys on logout, user change, cancel, or completion."""
    target = st.session_state if state is None else state
    prefixes = ("wifi_res_", "qr_payload_", "qr_verified_", "face_attempts_", "live_frame1_", "receipt_")
    for k in list(target.keys()):
        if str(k).startswith(prefixes):
            target.pop(k, None)


def sidebar(role: str, name: str, user_email: str = ""):
    """Renders the AttendEase sidebar with navigation, profile info, and logout."""
    safe_name = html_lib.escape(str(name or "User"))
    safe_role = html_lib.escape(str(role or "user").title())
    with st.sidebar:
        html("""
        <div style="display:flex; align-items:center; gap:10px; margin-bottom:15px;">
            <span style="font-size:28px;">🌿</span>
            <div>
                <div style="font-weight:800; font-size:20px; color:#1E382B; letter-spacing:-0.5px;">AttendEase</div>
                <div style="font-size:11px; color:#69786E; letter-spacing:1px; font-weight:700;">SMART ATTENDANCE</div>
            </div>
        </div>
        """)

        html(f"""
        <div style="background:#FFFFFF; border:1px solid #DFE6DC; border-radius:14px; padding:14px; margin-bottom:18px;">
            <div style="display:flex; align-items:center; gap:10px;">
                <div style="width:38px; height:38px; border-radius:50%; background:#EBF2E9; display:flex; align-items:center; justify-content:center; font-size:18px;">
                    {'🎓' if role == 'student' else ('🏛️' if role == 'admin' else '👨‍🏫')}
                </div>
                <div style="overflow:hidden;">
                    <div style="font-weight:700; font-size:13.5px; color:#1E382B; text-overflow:ellipsis; white-space:nowrap;">{safe_name}</div>
                    <div style="font-size:11px; color:#69786E;">{safe_role} Account</div>
                </div>
            </div>
            <div style="margin-top:10px; padding-top:8px; border-top:1px solid #F0F4EE; display:flex; align-items:center; gap:6px;">
                <span class="pulsing-dot"></span>
                <span style="font-size:11px; font-weight:600; color:#2E7D32;">Online & Connected</span>
            </div>
        </div>
        """)

        st.divider()

        # Direct navigation button
        if st.button("🚪 Sign out", use_container_width=True):
            try:
                if "supabase" in st.session_state and st.session_state["supabase"] is not None:
                    st.session_state["supabase"].auth.sign_out()
            except Exception:
                pass

            clear_attendance_verification_state()
            for key in [
                "logged_in", "role", "user_id", "auth_user_id", "name", "email", "active_session",
                "department", "branch", "academic_year", "semester", "section", "roll_no",
                "approval_status", "supa_access_token", "supa_refresh_token", "supabase",
                "demo_admin_key",
                "_stu_portal_owner", "just_enrolled_face",
                "fac_reg_step", "fac_personal", "fac_assign_rows", "fac_registered_summary",
            ]:
                st.session_state.pop(key, None)
            for dyn_key in list(st.session_state.keys()):
                if str(dyn_key).startswith(("curr_sync_", "enroll_frames_")):
                    st.session_state.pop(dyn_key, None)

            st.switch_page("app.py")

        html("""
        <div style="text-align:center; margin-top:25px; font-size:11px; color:#9AA79E;">
            AttendEase v2.4 • Smart Biometrics
        </div>
        """)
