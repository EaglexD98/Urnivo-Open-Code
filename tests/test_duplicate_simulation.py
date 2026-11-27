from pathlib import Path

from scripts.run_duplicate_simulation import build_scenario
from src import admin_actions as actions
from src.config import load_config
from src.incidents import numeric_incident_report
from src.metrics import election_totals
from src.processor import process_submissions
from src.simulator import load_simulation_catalogs

ROOT = Path(__file__).resolve().parents[1]


def test_bad_first_arrival_then_duplicate_and_manual_replacement():
    config = load_config(ROOT / 'config/election.yaml')
    master, candidates, collectors, assignments = load_simulation_catalogs(config)
    rows, plan = build_scenario()

    def process(raw, state=None):
        return process_submissions(master, raw, candidates, validation_settings=config.validation,
                                   collectors=collectors, assignments=assignments,
                                   decisions=(state or {}).get('decisions', {}))

    first = process(rows.iloc[:1])
    assert first.submissions.iloc[0].estado == 'OBSERVADA'
    assert not first.submissions.iloc[0].conflicto_duplicado
    assert first.submissions.iloc[0].total_contabilizado == 393
    assert first.submissions.iloc[0].total_sufragantes == 293
    duplicate = process(rows.iloc[:2])
    assert duplicate.submissions.estado.tolist() == ['OBSERVADA', 'DUPLICADA']
    assert duplicate.submissions.conflicto_duplicado.all()
    assert election_totals(duplicate.submissions)['total_contabilizado'] == 393
    assert duplicate.submissions.iloc[0].foto_acta == duplicate.submissions.iloc[1].foto_acta
    state = actions.choose_submission({}, duplicate.submissions, rows.iloc[0].codigo_jrv,
                                      duplicate.submissions.iloc[1].submission_key,
                                      actor='admin-test', reason='Segunda versión cotejada con la foto')
    resolved = process(rows.iloc[:2], state)
    assert resolved.submissions.estado.tolist() == ['DESCARTADA', 'VALIDADA']
    assert resolved.submissions.incluida_en_conteo.tolist() == [False, True]
    assert not resolved.submissions.conflicto_duplicado.any()
    assert numeric_incident_report(resolved.submissions).empty
    assert election_totals(resolved.submissions)['total_contabilizado'] == 293
    assert len(resolved.source_submissions) == 2

    all_rows = process(rows)
    assert len(rows) == 28 and rows.codigo_jrv.nunique() == 25
    duplicate_codes = rows.loc[rows.codigo_jrv.duplicated(keep=False), 'codigo_jrv'].unique()
    assert len(duplicate_codes) == 3
    state = {}
    for code in duplicate_codes:
        current = process(rows, state)
        correct = current.submissions.loc[current.submissions.codigo_jrv == code].iloc[-1]
        state = actions.choose_submission(state, current.submissions, code, correct.submission_key,
                                          actor='admin-test', reason='Reenvío correcto')
    final = process(rows, state)
    assert final.submissions.estado.value_counts().to_dict() == {'VALIDADA': 25, 'DESCARTADA': 3}
    assert final.submissions.incluida_en_conteo.sum() == 25
    assert not final.submissions.conflicto_duplicado.any()
    assert numeric_incident_report(final.submissions).empty
    assert election_totals(final.submissions)['total_contabilizado'] == 7276
    assert not plan.loc[plan.version == 2, 'diferencia'].any()


def test_duplicate_rehearsal_renders_numeric_alert_then_resolution_ui(tmp_path, monkeypatch):
    import yaml
    from streamlit.testing.v1 import AppTest
    from tests.helpers import login_admin

    payload = yaml.safe_load((ROOT / 'config/election.yaml').read_text())
    for name, value in payload['data'].items():
        payload['data'][name] = str(ROOT / value)
    payload['dashboard']['auto_refresh_seconds'] = 3
    path = tmp_path / 'config/election.yaml'
    path.parent.mkdir()
    source = tmp_path / 'incoming.csv'
    payload['data']['submissions'] = str(source)
    path.write_text(yaml.safe_dump(payload))
    monkeypatch.setenv('ELECTION_CONFIG', str(path))
    rows, _ = build_scenario()
    rows.iloc[:1].to_csv(source, index=False)
    app = login_admin(AppTest.from_file(str(ROOT / 'app.py'), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any('100 votos más' in message.value for message in app.warning)
    assert not any(button.label.startswith('Usar envío') for button in app.button)
    rows.iloc[:2].to_csv(source, index=False)
    app.run()
    assert not app.exception
    assert [button.label for button in app.button if button.label.startswith('Usar envío')] == ['Usar envío 1', 'Usar envío 2']
    assert any('llegaron 2 envíos' in expander.label for expander in app.expander)
