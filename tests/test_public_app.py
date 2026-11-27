from pathlib import Path

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]


def test_public_entrypoint_shows_results_without_collection_details(monkeypatch):
    monkeypatch.delenv("ELECTION_CONFIG", raising=False)
    app = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()

    assert not app.exception
    overview = "\n".join(element.value for element in app.get("html"))
    assert 'class="urnivo-logo"' in overview and 'alt="Urnivo"' in overview
    assert "Ejemplo · Provincia Ejemplo" in overview
    assert "RESULTADOS" in overview
    assert "AVANCE DE JRV" in overview
    assert any(header.value == "PROGRESO POR RECINTO" for header in app.header)
    assert [tab.label for tab in app.tabs] == ["Alcaldes", "Concejales"]
    assert overview.count('class="urnivo-masthead"') == 1
    assert "data:image/png;base64," in overview
    for tab in app.tabs:
        assert not any('class="urnivo-masthead"' in item.value for item in tab.get('html'))
    assert not app.selectbox
    assert not app.sidebar.text_input
    assert not app.sidebar.header
    assert not any(button.label == "VER ACTA" for button in app.button)
    assert len(app.tabs[0].dataframe) == 1
    assert not any("/admin" in element.value for element in app.markdown)
    assert "usuario" not in app.dataframe[0].value.columns
    assert "MODO SIMULACIÓN" in overview
    assert "Última actualización de datos" in overview
    assert "Electores de referencia" not in overview
    assert "Electores" not in app.dataframe[0].value.columns
    assert "cifra provisional" not in overview
    assert "25" in overview
    assert overview.count('<li class="uv-candidate" ') == 9
    assert overview.count('class="uv-avatar"') == 9
    assert "uv-chart-ticks" in overview
    for name in ["Candidatura A", "Candidatura B", "Candidatura C", "Candidatura D",
                 "Candidatura E", "Candidatura F", "Candidatura G", "Candidatura H", "Candidatura I"]:
        assert name in overview
