"""Session-scoped administration access; credentials live outside the repository."""

from hashlib import sha256
from hmac import compare_digest
import os
import time

import streamlit as st


SESSION_KEY = "urnivo_admin_session"
SESSION_SECONDS = 3600
MAX_ATTEMPTS = 5
COOLDOWN_SECONDS = 60


def _credentials() -> tuple[str, str]:
    username = os.environ.get("URNIVO_ADMIN_USERNAME", "")
    password = os.environ.get("URNIVO_ADMIN_PASSWORD", "")
    if username and password:
        return username, password
    try:
        admin = st.secrets.get("admin", {})
        return str(admin.get("username", "")), str(admin.get("password", ""))
    except (FileNotFoundError, KeyError):
        return "", ""


def _fingerprint(username: str, password: str) -> str:
    return sha256((username + "\0" + password).encode("utf-8")).hexdigest()


def admin_authenticated() -> bool:
    username, password = _credentials()
    session = st.session_state.get(SESSION_KEY)
    return bool(
        username and password and isinstance(session, dict)
        and compare_digest(session.get("credentials", ""), _fingerprint(username, password))
        and 0 <= time.time() - session.get("created_at", 0) < SESSION_SECONDS
    )


def logout_admin() -> None:
    # Remove private selections and retained submissions along with the login.
    st.session_state.clear()


def _submit_login() -> None:
    username, password = _credentials()
    entered_user = str(st.session_state.get("urnivo_login_user", ""))
    entered_password = str(st.session_state.pop("urnivo_login_password", ""))
    now = time.time()
    blocked_until = st.session_state.get("urnivo_login_blocked_until", 0)
    if now < blocked_until:
        return
    if blocked_until:
        st.session_state["urnivo_login_attempts"] = 0
        st.session_state.pop("urnivo_login_blocked_until", None)
    user_ok = compare_digest(entered_user.encode("utf-8"), username.encode("utf-8"))
    password_ok = compare_digest(entered_password.encode("utf-8"), password.encode("utf-8"))
    if username and password and user_ok and password_ok:
        logout_admin()
        st.session_state[SESSION_KEY] = {
            "credentials": _fingerprint(username, password), "created_at": now, "username": username,
        }
        return
    attempts = st.session_state.get("urnivo_login_attempts", 0) + 1
    st.session_state["urnivo_login_attempts"] = attempts
    st.session_state["urnivo_login_error"] = "Usuario o contraseña incorrectos."
    if attempts >= MAX_ATTEMPTS:
        st.session_state["urnivo_login_blocked_until"] = now + COOLDOWN_SECONDS


def require_admin() -> None:
    if admin_authenticated():
        with st.sidebar:
            st.caption("Administración · sesión de hasta 1 hora")
            st.button("Cerrar sesión", on_click=logout_admin, key="urnivo_logout")
            st.markdown("[Volver a resultados públicos](/)")
        return
    if SESSION_KEY in st.session_state:
        logout_admin()
    st.title("Urnivo · Administración")
    st.caption("Acceso privado a actas, evidencia y control de recolección.")
    username, password = _credentials()
    if not username or not password:
        st.info("El acceso administrativo está pendiente de configuración.")
        st.markdown("[Volver a resultados públicos](/)")
        st.stop()
    blocked = time.time() < st.session_state.get("urnivo_login_blocked_until", 0)
    if blocked:
        st.warning("Demasiados intentos en esta sesión. Espera un minuto antes de volver a intentar.")
    elif st.session_state.get("urnivo_login_error"):
        st.error(st.session_state["urnivo_login_error"])
    with st.form("urnivo_admin_login", clear_on_submit=True):
        st.text_input("Usuario", key="urnivo_login_user", autocomplete="username")
        st.text_input("Contraseña", type="password", key="urnivo_login_password", autocomplete="current-password")
        st.form_submit_button("Entrar", type="primary", on_click=_submit_login)
    st.markdown("[Volver a resultados públicos](/)")
    st.stop()
