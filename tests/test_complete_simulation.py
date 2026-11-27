"""Verify the published fictional scenario and every matching acta."""
from pathlib import Path
import xml.etree.ElementTree as ET

from streamlit.testing.v1 import AppTest

from src.alerts import operational_alerts
from src.config import load_config
from src.dashboard_data import load_catalogs, load_csv_data
from src.metrics import candidate_results, election_totals, build_summary
from tests.helpers import login_admin

ROOT = Path(__file__).resolve().parents[1]


def test_complete_simulation_has_all_jrv_no_alerts_and_requested_podium():
    config_path = str(ROOT / "config/election.yaml")
    config, master, candidates, collectors, assignments = load_catalogs(config_path)
    assert config.system.mode == "SIMULATION" and config.system.data_source == "csv"
    assert config.data_path("submissions").name == "resultados_simulacion_completa.csv"
    pipeline = load_csv_data(config_path, config.data_path("submissions").stat().st_mtime_ns)
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    assert summary.expected == summary.received == summary.validated == summary.included == 25
    assert summary.pending == summary.observed == summary.duplicated == summary.rejected == 0
    assert operational_alerts(collectors, assignments, master, pipeline.juntas, pipeline.submissions).empty
    assert pipeline.submissions.codigo_reporte.is_unique
    assert pipeline.submissions.numero_acta.is_unique
    assert set(pipeline.submissions.codigo_jrv) == set(master.loc[master.activa, "codigo_jrv"])
    assert (pipeline.juntas.total_contabilizado <= pipeline.juntas.electores).all()
    results = candidate_results(pipeline.submissions, candidates).sort_values(["votos", "orden"], ascending=[False,True])
    assert results.candidate_id.head(3).tolist() == ["C03", "C02", "C01"]
    assert results.votos.head(3).tolist() == [2051,1595,1225]
    totals = election_totals(pipeline.submissions)
    assert totals == {"votos_validos":7160,"votos_blancos":74,"votos_nulos":42,"total_contabilizado":7276,"total_sufragantes_reportados":7276,"diferencia_global":0}
    for row in pipeline.submissions.itertuples():
        path = ROOT / row.foto_acta
        assert path.is_file() and path.is_relative_to(ROOT / "data/mock_actas/completa")
        texts = [node.text for node in ET.parse(path).iter("{http://www.w3.org/2000/svg}text")]
        assert any("SIMULACIÓN" in text for text in texts)
        assert any("NO ES UN DOCUMENTO OFICIAL" in text for text in texts)
        assert any(row.codigo_jrv in text for text in texts)
        assert any(row.numero_acta in text for text in texts)
        for candidate in candidates.loc[candidates.activo].itertuples():
            index = texts.index(candidate.nombre)
            assert int(texts[index+1]) == row.candidate_votes[candidate.candidate_id]
        index = texts.index("Total de sufragantes / firmas y huellas (simulado)")
        assert int(texts[index+1]) == row.total_contabilizado == row.total_sufragantes


def test_public_view_shows_complete_simulation_in_requested_order(monkeypatch):
    monkeypatch.delenv("ELECTION_CONFIG", raising=False)
    app = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    assert not app.exception
    overview = "\n".join(element.value for element in app.get("html"))
    assert overview.index('data-candidate-id="C03"') < overview.index('data-candidate-id="C02"') < overview.index('data-candidate-id="C01"')
    assert "MODO SIMULACIÓN" in overview and "100,00%" in overview
    assert "2.051" in overview and "1.595" in overview and "1.225" in overview


def test_admin_can_open_a_complete_fictional_acta(monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"),default_timeout=20),monkeypatch)
    assert not app.exception
    # The row selection event is handled through Streamlit's dataframe state.
    table = next(element for element in app.dataframe if "numero_junta" in element.value and "incluida_en_conteo" in element.value)
    app.session_state[table.key] = {"selection":{"rows":[0],"columns":[],"cells":[]}}
    app.run()
    assert not app.exception
    buttons = [button for button in app.button if button.label == "VER ACTA"]
    assert len(buttons) == 1
    app.session_state[table.key] = {"selection":{"rows":[0],"columns":[],"cells":[]}}
    buttons[0].click().run()
    assert not app.exception
    assert app.get("image")
