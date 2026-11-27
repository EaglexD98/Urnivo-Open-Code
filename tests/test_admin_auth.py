from pathlib import Path

from streamlit.testing.v1 import AppTest
from streamlit.proto.TextInput_pb2 import TextInput

from src import admin_auth, dashboard_data
from tests.helpers import login_admin


ROOT = Path(__file__).resolve().parents[1]


def admin_page():
    app = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    return app.switch_page("views/admin.py")


def submit(app, username, password):
    app.text_input(key="urnivo_login_user").set_value(username)
    app.text_input(key="urnivo_login_password").set_value(password)
    next(button for button in app.button if button.label == "Entrar").click().run()


def configure(monkeypatch):
    monkeypatch.setenv("URNIVO_ADMIN_USERNAME", "test-admin")
    monkeypatch.setenv("URNIVO_ADMIN_PASSWORD", "test-password")


def test_direct_admin_url_demands_login_before_loading_private_data(monkeypatch):
    configure(monkeypatch)
    app = admin_page()
    calls = []
    monkeypatch.setattr(dashboard_data, "load_catalogs", lambda *args: calls.append(1))
    app.run()
    assert not app.exception
    assert not calls
    assert app.title[0].value == "Urnivo · Administración"
    assert not app.dataframe
    assert not app.tabs
    assert not app.metric
    assert app.text_input(key="urnivo_login_password").proto.type == TextInput.PASSWORD


def test_correct_login_exposes_review_and_logout_removes_it(monkeypatch):
    app = login_admin(admin_page(), monkeypatch)
    assert not app.exception
    assert any(header.value == "RECOLECCIÓN" for header in app.header)
    assert any(tab.label == "Actividad por recolector" for tab in app.tabs)
    assert app.dataframe
    assert not app.session_state.filtered_state.get("urnivo_login_password")
    app.button(key="urnivo_logout").click().run()
    assert not app.exception
    assert not app.tabs
    assert not app.dataframe
    assert admin_auth.SESSION_KEY not in app.session_state


def test_wrong_credentials_never_expose_private_data(monkeypatch):
    configure(monkeypatch)
    app = admin_page().run()
    submit(app, "test-admin", "incorrect")
    assert not app.exception
    assert any("incorrectos" in error.value for error in app.error)
    assert not app.dataframe
    assert admin_auth.SESSION_KEY not in app.session_state


def test_login_is_not_shared_between_visitors(monkeypatch):
    first = login_admin(admin_page(), monkeypatch)
    second = admin_page().run()
    assert first.dataframe
    assert not second.dataframe
    assert admin_auth.SESSION_KEY not in second.session_state


def test_changing_credentials_revokes_existing_session(monkeypatch):
    app = login_admin(admin_page(), monkeypatch)
    monkeypatch.setenv("URNIVO_ADMIN_PASSWORD", "replacement-test-password")
    app.run()
    assert not app.exception
    assert not app.dataframe
    assert admin_auth.SESSION_KEY not in app.session_state


def test_expired_session_requires_login_again(monkeypatch):
    app = login_admin(admin_page(), monkeypatch)
    app.session_state[admin_auth.SESSION_KEY]["created_at"] -= admin_auth.SESSION_SECONDS + 1
    app.run()
    assert not app.exception
    assert not app.dataframe
    assert admin_auth.SESSION_KEY not in app.session_state


def test_repeated_failed_logins_block_the_session_temporarily(monkeypatch):
    configure(monkeypatch)
    app = admin_page().run()
    for _ in range(admin_auth.MAX_ATTEMPTS):
        submit(app, "test-admin", "incorrect")
    assert any("Demasiados intentos" in warning.value for warning in app.warning)
    submit(app, "test-admin", "test-password")
    assert not app.dataframe
    assert admin_auth.SESSION_KEY not in app.session_state
    app.session_state["urnivo_login_blocked_until"] = 1
    submit(app, "test-admin", "test-password")
    assert app.dataframe


def test_unconfigured_admin_is_closed_but_public_results_work(monkeypatch):
    monkeypatch.setattr(admin_auth, "_credentials", lambda: ("", ""))
    app = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    assert any('class="uv-overview"' in element.value for element in app.get("html"))
    app.switch_page("views/admin.py").run()
    assert not app.exception
    assert not app.dataframe
    assert not app.text_input
    assert any("pendiente de configuración" in info.value for info in app.info)


def test_standalone_internal_entrypoint_is_also_protected(monkeypatch):
    configure(monkeypatch)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not app.exception
    assert not app.dataframe
    assert app.title[0].value == "Urnivo · Administración"
