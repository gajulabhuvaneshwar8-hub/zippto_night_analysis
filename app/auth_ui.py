"""
app/auth_ui.py
Streamlit Login / Register / Guest gate and Account Sidebar card for Zippto Night Owl.
Delegates all hashing, PostgreSQL/SQLite storage, lockout, and RBAC logic to app/auth.py.
"""

from __future__ import annotations

import html

import streamlit as st

import auth

AUTH_SESSION_KEY = "auth_user"
_LOGOUT_CLEAR_KEYS = (
    AUTH_SESSION_KEY,
    "analyst_history",
    "analyst_context",
    "pending_analyst_prompt",
    "switch_to_analyst",
    "voice_confirm_txt",
)

_ROLE_BADGE_COLORS = {
    "guest": "#64748b",
    "viewer": "#0072B2",
    "analyst": "#009E73",
    "admin": "#D55E00",
}


def clear_auth_session() -> None:
    """Clear auth and user-scoped AI Analyst state cleanly on logout."""
    for key in _LOGOUT_CLEAR_KEYS:
        st.session_state.pop(key, None)


def render_auth_gate() -> dict:
    """
    Show Login / Register / Guest screen when unauthenticated and call st.stop().
    Returns the authenticated user dict when signed in (or guest when allowed/disabled).
    """
    cfg = auth.get_auth_config()
    if not cfg["auth_required"]:
        user = st.session_state.get(AUTH_SESSION_KEY)
        if not isinstance(user, dict) or not user.get("role"):
            user = auth.make_guest_user()
            st.session_state[AUTH_SESSION_KEY] = user
        return user

    existing = st.session_state.get(AUTH_SESSION_KEY)
    if isinstance(existing, dict) and existing.get("role") in auth.VALID_ROLES:
        return existing

    health = auth.check_db_health()
    backend = health["backend"]

    # Centered card layout matching the dashboard theme
    st.markdown("<div style='height: 1.5rem;'></div>", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 2.2, 1])
    with mid:
        st.markdown(
            """
            <div style="text-align:center;padding:10px 0 6px 0;">
              <h1 style="margin:0;font-size:2rem;">🌙 Zippto Night Owl</h1>
              <p style="margin:4px 0 0 0;color:#475569;font-size:0.95rem;">
                Night Delivery Analytics · AI Analyst · ML &amp; Drift Monitor
              </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if not health["ok"]:
            st.error(health["error"] or auth.GENERIC_DB_ERROR)

        with st.container(border=True):
            tab_in, tab_reg = st.tabs(["Sign In", "Create Account"])

            with tab_in:
                with st.form("auth_login_form", clear_on_submit=False):
                    login_email = st.text_input("Email", placeholder="you@company.com", key="login_email")
                    login_pwd = st.text_input("Password", type="password", placeholder="Enter password", key="login_pwd")
                    login_submit = st.form_submit_button("Sign In", type="primary", use_container_width=True)
                if login_submit:
                    res = auth.authenticate_user(login_email, login_pwd)
                    if res["ok"] and res["user"] is not None:
                        st.session_state[AUTH_SESSION_KEY] = res["user"]
                        st.rerun()
                    else:
                        st.error(res["error"] or auth.GENERIC_LOGIN_ERROR)

            with tab_reg:
                with st.form("auth_register_form", clear_on_submit=False):
                    reg_name = st.text_input("Display Name", placeholder="Your Name", key="reg_name")
                    reg_email = st.text_input("Email", placeholder="you@company.com", key="reg_email")
                    reg_pwd = st.text_input("Password", type="password", placeholder="Create a password", key="reg_pwd")
                    reg_pwd2 = st.text_input("Confirm Password", type="password", placeholder="Re-enter password", key="reg_pwd2")
                    st.caption(
                        f"Password rules: at least {cfg['min_password_len']} characters, including 1 letter and 1 digit. "
                        "New accounts start with the `viewer` role."
                    )
                    reg_submit = st.form_submit_button("Create Account", type="primary", use_container_width=True)
                if reg_submit:
                    if reg_pwd != reg_pwd2:
                        st.error("Passwords do not match.")
                    else:
                        res = auth.register_user(reg_email, reg_name, reg_pwd)
                        if res["ok"] and res["user"] is not None:
                            st.session_state[AUTH_SESSION_KEY] = res["user"]
                            st.success("Account created — signing you in as Viewer...")
                            st.rerun()
                        else:
                            st.error(res["error"] or "Could not create account.")

        if cfg["allow_guest"]:
            st.markdown("<div style='text-align:center;color:#64748b;font-size:0.82rem;margin:10px 0 6px 0;'>— or —</div>", unsafe_allow_html=True)
            if st.button("🚀 Continue as Guest (Demo Viewer)", use_container_width=True, key="auth_guest_btn"):
                st.session_state[AUTH_SESSION_KEY] = auth.make_guest_user()
                st.rerun()

        if backend == "postgres":
            st.caption(
                "Storage: **Supabase PostgreSQL** (persistent across restarts/redeploys; SSL-enforced). "
                "Passwords are hashed with PBKDF2-SHA256 (600,000 iterations + per-user random salt)."
            )
        else:
            st.caption(
                "Storage: **Local SQLite fallback** (`.auth_local/users.db`, PBKDF2-SHA256 salted hashes). "
                "Set `DATABASE_URL` in Streamlit Secrets to enable persistent Supabase PostgreSQL; "
                "local SQLite resets when ephemeral hosts reboot/redeploy."
            )

    st.stop()


def render_account_sidebar(user: dict) -> None:
    """Render compact signed-in account card, Change Password form, and Logout button."""
    role = str(user.get("role", "guest")).lower()
    badge_color = _ROLE_BADGE_COLORS.get(role, "#64748b")
    name = str(user.get("display_name", "User"))
    email = str(user.get("email", ""))
    backend = auth.active_backend()
    store_lbl = "PostgreSQL" if backend == "postgres" else "SQLite (local)"

    with st.sidebar.container(border=True):
        st.markdown(
            f"<div style='display:flex;justify-content:space-between;align-items:center;gap:6px;'>"
            f"<strong style='font-size:0.9rem;'>{html.escape(name)}</strong>"
            f"<span style='background:{badge_color};color:#fff;padding:1px 7px;border-radius:8px;font-size:0.68rem;font-weight:700;'>{html.escape(role.upper())}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        if role != "guest" and email:
            st.caption(f"{email} · `{store_lbl}`")
        else:
            st.caption(f"Demo session · `{store_lbl}`")

        if role != "guest":
            with st.expander("Change Password", expanded=False):
                with st.form("sidebar_change_pwd_form", clear_on_submit=True):
                    cur_p = st.text_input("Current password", type="password", key="cp_cur")
                    new_p = st.text_input("New password", type="password", key="cp_new")
                    new_p2 = st.text_input("Confirm new password", type="password", key="cp_new2")
                    cp_submit = st.form_submit_button("Update Password", use_container_width=True)
                if cp_submit:
                    if new_p != new_p2:
                        st.error("New passwords do not match.")
                    else:
                        res = auth.change_password(email, cur_p, new_p)
                        if res["ok"]:
                            st.success("Password updated.")
                        else:
                            st.error(res["error"] or "Could not update password.")

        if st.button("Log Out", key="sidebar_logout_btn", use_container_width=True):
            clear_auth_session()
            st.rerun()
