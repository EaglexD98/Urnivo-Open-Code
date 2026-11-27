from pathlib import Path

from streamlit.testing.v1 import AppTest
import yaml
from tests.helpers import login_admin


ROOT = Path(__file__).resolve().parents[1]


def test_streamlit_app_renders_without_exceptions(monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=15), monkeypatch)
    assert not app.exception
    assert app.title[0].value == "CONTEO PRELIMINAR - ALCALDÍA EJEMPLO"
    progress_html = "\n".join(
        element.value for element in app.get("html")
        if 'class="jrv-progress"' in element.value
    )
    assert 'data-label="Esperadas"' in progress_html and ">25</strong>" in progress_html
    assert 'data-label="Validadas"' in progress_html and ">0</strong>" in progress_html
    assert 'data-label="Rechazadas"' in progress_html and ">0</strong>" in progress_html
    assert any(metric.label == "Diferencia global" and metric.value == "0" for metric in app.metric)
    assert [tab.label for tab in app.tabs[:2]] == [
        "📊 RESULTADOS EN VIVO", "📋 RECOLECCIÓN Y CONTROL",
    ]
    assert not any(selectbox.label == "Código de JRV" for selectbox in app.selectbox)
    assert any("Haga clic en una fila" in info.value for info in app.info)


def test_production_without_asset_uid_stops_without_csv_fallback(tmp_path, monkeypatch):
    payload = {
        "election": {
            "id": "test_kobo", "name": "Test Kobo", "province": "Provincia Ejemplo",
            "canton": "Ejemplo", "office": "Alcaldía",
        },
        "system": {"mode": "PRODUCTION", "data_source": "kobo"},
        "kobo": {
            "enabled": True, "server": "https://kf.kobotoolbox.org",
            "asset_uid": "", "api_token_env": "TOKEN_INEXISTENTE_PARA_TEST",
            "local_token_file": "apikey.txt", "timeout_seconds": 1,
        },
        "validation": {"check_collector_assignment": True},
        "dashboard": {"refresh_seconds": 30},
        "data": {
            "candidates": str(ROOT / "data/candidatos.csv"),
            "jrv": str(ROOT / "data/juntas.csv"),
            "collectors": str(ROOT / "data/recolectores.csv"),
            "assignments": str(ROOT / "data/asignaciones.csv"),
            "submissions": str(ROOT / "data/resultados_simulados.csv"),
            "mock_photo": str(ROOT / "data/mock_actas/acta_simulada.svg"),
        },
    }
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    config_path = config_dir / "election.yaml"
    config_path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    monkeypatch.setenv("ELECTION_CONFIG", str(config_path))
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=15), monkeypatch)
    assert not app.exception
    assert any("Falta `kobo.asset_uid`" in error.value for error in app.error)
    assert not app.metric
