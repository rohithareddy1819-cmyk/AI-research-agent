"""Google Sign-In authentication using Streamlit's native OIDC support (`Authlib`).

How this works (in simple language):
1. When a visitor opens the app, `require_google_auth()` checks `st.user`.
2. If not signed in, they see a clean **Continue with Google** login page and
   cannot access any research page or saved database records.
3. Clicking the button calls `st.login("google")`, redirecting safely to Google's
   official sign-in page.
4. After sign-in, Google sends back a signed identity token. Streamlit stores a
   signed session cookie (protected by `cookie_secret` in `.streamlit/secrets.toml`).
5. Every saved research run and idea session is tagged with that user's unique
   Google `sub` ID so each user ONLY sees their own private data.

Security rules:
- Google OAuth Client Secret lives ONLY in `.streamlit/secrets.toml` (gitignored).
- Secrets are never printed, logged, or rendered in the UI.
- Uses Google's immutable `sub` claim (not display name) as the primary `user_id`.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

import streamlit as st
from pydantic import BaseModel

_SECRETS_PATH = Path(__file__).resolve().parent / ".streamlit" / "secrets.toml"
_GOOGLE_METADATA_URL = "https://accounts.google.com/.well-known/openid-configuration"

_PLACEHOLDER_MARKERS = (
    "replace_with_",
    "your_google_client_id",
    "your_google_client_secret",
    "your_client_id",
    "your_client_secret",
)


class AuthUser(BaseModel):
    """Validated identity for the currently signed-in Google user."""

    user_id: str
    email: str = ""
    name: str = ""
    picture: str = ""


def _is_real_secret_value(value: object) -> bool:
    """Return True if value is a non-empty, non-placeholder string."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    lower = cleaned.lower()
    return not any(marker in lower for marker in _PLACEHOLDER_MARKERS)


def is_google_auth_configured() -> bool:
    """Safely verify Google OAuth secrets exist without exposing secret values."""
    if not _SECRETS_PATH.exists():
        return False
    try:
        auth_cfg = st.secrets.get("auth")
        if not auth_cfg:
            return False
        google_cfg = auth_cfg.get("google")
        if not google_cfg:
            return False

        redirect_ok = _is_real_secret_value(auth_cfg.get("redirect_uri"))
        cookie_ok = _is_real_secret_value(auth_cfg.get("cookie_secret")) and len(
            str(auth_cfg.get("cookie_secret", "")).strip()
        ) >= 16
        client_id_ok = _is_real_secret_value(google_cfg.get("client_id"))
        client_secret_ok = _is_real_secret_value(google_cfg.get("client_secret"))
        metadata_ok = _is_real_secret_value(google_cfg.get("server_metadata_url"))
        return all((redirect_ok, cookie_ok, client_id_ok, client_secret_ok, metadata_ok))
    except Exception:  # noqa: BLE001
        return False


def get_google_auth_status() -> dict[str, bool]:
    """Return safe boolean diagnostics (never includes secrets)."""
    return {
        "secrets_file_exists": _SECRETS_PATH.exists(),
        "configured": is_google_auth_configured(),
    }


def get_authenticated_user() -> AuthUser | None:
    """Return the signed-in Google user from `st.user`, or None if signed out."""
    try:
        user_obj: Any = st.user
        is_logged_in = bool(getattr(user_obj, "is_logged_in", False))
        if not is_logged_in:
            return None

        raw_sub = str(user_obj.get("sub") or "").strip()
        raw_email = str(user_obj.get("email") or "").strip().lower()
        # Prefer Google's immutable `sub` claim; fall back to email only if absent.
        user_id = f"google:{raw_sub}" if raw_sub else (f"email:{raw_email}" if raw_email else "")
        if not user_id:
            return None

        return AuthUser(
            user_id=user_id,
            email=raw_email,
            name=str(user_obj.get("name") or raw_email or "Google User").strip(),
            picture=str(user_obj.get("picture") or "").strip(),
        )
    except Exception:  # noqa: BLE001
        return None


def _inject_login_styles() -> None:
    st.markdown(
        """
        <style>
            .auth-card {
                max-width: 520px;
                margin: 2.2rem auto 1rem auto;
                padding: 2.1rem 2rem 1.7rem 2rem;
                border-radius: 16px;
                border: 1px solid rgba(148, 163, 184, 0.28);
                background: rgba(148, 163, 184, 0.06);
                box-shadow: 0 14px 36px rgba(15, 23, 42, 0.16);
                text-align: center;
            }
            .auth-badge {
                display: inline-block;
                padding: 0.2rem 0.65rem;
                border-radius: 999px;
                font-size: 0.72rem;
                font-weight: 700;
                letter-spacing: 0.06em;
                text-transform: uppercase;
                background: rgba(37, 99, 235, 0.16);
                color: #60A5FA;
                border: 1px solid rgba(59, 130, 246, 0.35);
                margin-bottom: 0.85rem;
            }
            .auth-title {
                font-size: 1.65rem;
                font-weight: 700;
                color: inherit;
                margin: 0 0 0.45rem 0;
            }
            .auth-desc {
                font-size: 0.94rem;
                opacity: 0.78;
                line-height: 1.5;
                margin: 0 0 0.6rem 0;
            }
            .auth-feature-row {
                display: flex;
                justify-content: center;
                gap: 0.75rem;
                flex-wrap: wrap;
                font-size: 0.8rem;
                opacity: 0.76;
                margin-top: 0.75rem;
            }
            .user-pill {
                border: 1px solid rgba(148, 163, 184, 0.26);
                border-radius: 12px;
                padding: 0.62rem 0.75rem;
                margin-bottom: 0.45rem;
                background: rgba(148, 163, 184, 0.06);
                display: flex;
                align-items: center;
                gap: 0.65rem;
            }
            .user-avatar {
                width: 34px;
                height: 34px;
                border-radius: 50%;
                object-fit: cover;
                flex-shrink: 0;
                border: 1px solid rgba(148, 163, 184, 0.35);
            }
            .user-avatar-fallback {
                width: 34px;
                height: 34px;
                border-radius: 50%;
                background: linear-gradient(135deg, #2563EB, #1D4ED8);
                color: #FFFFFF;
                font-weight: 700;
                font-size: 0.9rem;
                display: flex;
                align-items: center;
                justify-content: center;
                flex-shrink: 0;
            }
            .user-meta {
                min-width: 0;
                overflow: hidden;
            }
            .user-name {
                font-size: 0.86rem;
                font-weight: 600;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .user-email {
                font-size: 0.73rem;
                opacity: 0.7;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_google_login_page() -> None:
    """Render a clean, professional Google Sign-In screen."""
    _inject_login_styles()

    st.markdown(
        """
        <div class="auth-card">
            <div class="auth-badge">Secure Sign-In</div>
            <div class="auth-title">🚀 AI Startup Research Agent</div>
            <p class="auth-desc">
                Sign in with your Google account to access live market research,
                AI validation scorecards, deterministic revenue models, and your own
                private saved research history.
            </p>
            <div class="auth-feature-row">
                <span>🔒 Private per-user history</span>
                <span>•</span>
                <span>🌐 Real live sources</span>
                <span>•</span>
                <span>📄 PDF &amp; Excel exports</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, center, _ = st.columns([1.2, 1.6, 1.2])
    with center:
        configured = is_google_auth_configured()
        if configured:
            if st.button(
                "Sign in with Google",
                key="btn_google_signin",
                type="primary",
                icon=":material/login:",
                width="stretch",
            ):
                st.login("google")
            st.caption("Uses official Google OpenID Connect. Your password is never shared with this app.")
        else:
            st.button(
                "Sign in with Google (Setup Required)",
                key="btn_google_signin_disabled",
                type="primary",
                icon=":material/lock:",
                width="stretch",
                disabled=True,
            )
            st.warning(
                "Google OAuth credentials are not configured yet in `.streamlit/secrets.toml`."
            )
            with st.expander("How to enable Google Sign-In (5-minute setup)", expanded=True):
                st.markdown(
                    f"""
                    1. Open [Google Cloud Console](https://console.cloud.google.com/) and create/select a project.
                    2. Configure **OAuth consent screen** (choose **External**, add your email as a **Test user**).
                    3. Create an **OAuth Client ID** → type **Web application**:
                       - Authorized JavaScript origin: `http://localhost:8501`
                       - Authorized redirect URI: `http://localhost:8501/oauth2callback`
                    4. Copy `.streamlit/secrets.toml.example` → `.streamlit/secrets.toml`.
                    5. Generate a random cookie secret:
                       ```powershell
                       .\\.venv\\Scripts\\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
                       ```
                    6. Paste `client_id`, `client_secret`, and `cookie_secret` into `.streamlit/secrets.toml`
                       (never share or commit that file!).
                    7. Keep `server_metadata_url = "{_GOOGLE_METADATA_URL}"` and restart Streamlit.
                    """
                )


def render_sidebar_user_card(user: AuthUser) -> None:
    """Display the signed-in user's profile badge and Sign out button in the sidebar."""
    _inject_login_styles()
    safe_name = html.escape(user.name or "Google User")
    safe_email = html.escape(user.email or "")
    initial = html.escape((user.name or user.email or "U")[:1].upper())

    if user.picture and user.picture.startswith(("https://", "http://")):
        safe_pic = html.escape(user.picture, quote=True)
        avatar_html = f'<img class="user-avatar" src="{safe_pic}" alt="avatar" referrerpolicy="no-referrer">'
    else:
        avatar_html = f'<div class="user-avatar-fallback">{initial}</div>'

    st.markdown(
        f"""
        <div class="user-pill">
            {avatar_html}
            <div class="user-meta">
                <div class="user-name">{safe_name}</div>
                <div class="user-email">{safe_email}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.button(
        "Sign out",
        key="btn_google_signout",
        icon=":material/logout:",
        width="stretch",
    ):
        st.logout()


def require_google_auth() -> AuthUser:
    """Protect the entire app: require Google Sign-In before rendering any page."""
    user = get_authenticated_user()
    if user is None:
        render_google_login_page()
        st.stop()
    return user
