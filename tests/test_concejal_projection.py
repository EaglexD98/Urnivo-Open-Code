from pathlib import Path

from streamlit.testing.v1 import AppTest

from src import admin_actions
from src.config import load_config
from src.dashboard_data import load_catalogs, load_csv_data
from src.dhondt import allocate_seats
from src.metrics import candidate_results
from src.processor import process_submissions
from tests.helpers import candidates_frame, master_frame, submission, submissions_frame

ROOT = Path(__file__).resolve().parents[1]


def test_nine_loaded_candidates_remain_distinct_despite_unknown_list_labels():
    path = str(ROOT / 'config/election.yaml')
    config, _, candidates, _, _ = load_catalogs(path)
    pipeline = load_csv_data(path, config.data_path('submissions').stat().st_mtime_ns)
    results = candidate_results(pipeline.submissions, candidates)
    allocation = allocate_seats(dict(zip(results.candidate_id, results.votos)), 5)
    assert len(allocation.seats) == 9
    assert sum(allocation.seats.values()) == 5
    assert allocation.seats == {'C01': 1, 'C02': 1, 'C03': 2, 'C04': 1, 'C05': 0, 'C06': 0, 'C07': 0, 'C08': 0, 'C09': 0}


def test_projection_follows_duplicate_resolution_and_excludes_blanks_and_nulls():
    rows = submissions_frame(
        submission(submission_id='1', votos_candidato_01='100', votos_candidato_02='0', total_sufragantes='103'),
        submission(submission_id='2', votos_candidato_01='0', votos_candidato_02='120', total_sufragantes='123', hora_envio='18:31:00'),
    )
    def pipeline(state=None):
        return process_submissions(master_frame(), rows, candidates_frame(), decisions=(state or {}).get('decisions', {}))
    def project(current):
        results = candidate_results(current.submissions, candidates_frame())
        return allocate_seats(dict(zip(results.candidate_id, results.votos)), 5)
    before = pipeline()
    assert project(before).seats == {'C01': 5, 'C02': 0}
    state = admin_actions.choose_submission({}, before.submissions, rows.iloc[0].codigo_jrv,
                                           before.submissions.iloc[1].submission_key,
                                           actor='admin-test', reason='Segunda versión correcta')
    after = pipeline(state)
    assert project(after).seats == {'C01': 0, 'C02': 5}
    assert after.submissions.incluida_en_conteo.sum() == 1


def test_projection_is_a_separate_tab_with_positive_seat_cards(monkeypatch):
    import re
    monkeypatch.delenv('ELECTION_CONFIG', raising=False)
    app = AppTest.from_file(str(ROOT / 'public_app.py'), default_timeout=20).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == ['Alcaldes', 'Concejales']
    assert any(header.value == 'PROGRESO POR RECINTO' for header in app.tabs[0].header)
    assert not any(header.value == 'PROGRESO POR RECINTO' for header in app.tabs[1].header)
    cards = next(item.value for item in app.tabs[1].get('html') if 'cp-shell' in item.value)
    assert 'Resultados concejales' in cards
    assert 'D’HONDT · ESTIMACIÓN' not in cards
    assert 'Distribución estimada de concejalías' not in cards
    assert 'MC · Lista 101' in cards
    assert 'CONCEJAL B1' in cards
    assert 'CONCEJAL A1' in cards
    assert 'CONCEJAL A2' not in cards  # ADN only receives one seat here
    assert '<li>CONCEJAL C1</li>' in cards
    assert '<li>CONCEJAL C2</li>' in cards
    assert 'CONCEJAL C3' not in cards  # MCC only receives two seats here
    assert cards.index('<li>CONCEJAL C1</li>') < cards.index('<li>CONCEJAL C2</li>')
    assert cards.count('<li class="cp-missing">Nombre pendiente</li>') == 1
    assert 'Candidatura B' not in cards and 'Candidatura A' not in cards
    assert sorted(map(int, re.findall(r'data-seats="(\d+)"', cards))) == [1, 1, 1, 2]
    assert 'Votos de alcalde' not in cards
    assert 'C05' not in cards and 'Candidatura E' not in cards
    assert 'C09' not in cards and 'Candidatura I' not in cards
    assert len(app.tabs[1].dataframe) == 2  # detailed calculation remains available
    assert len(app.tabs[1].dataframe[0].value) == 9
    assert any('mismos votos' in item.value for item in app.tabs[1].info)
    assert any('Falta confirmar' in item.value for item in app.tabs[1].warning)
    assert 'Datos simulados' in cards
    assert not any('/admin' in item.value for item in app.markdown)


def test_council_names_follow_registered_order_and_missing_seats_stay_na():
    from types import SimpleNamespace
    from src.candidate_visuals import candidate_visuals
    from src.concejal_projection import load_council_candidates, projection_cards

    config, _, candidates, _, _ = load_catalogs(str(ROOT / 'config/election.yaml'))
    results = candidates.copy()
    results['votos'] = results.candidate_id.map({'C01': 500, 'C02': 0}).fillna(0)
    allocation = allocate_seats(dict(zip(results.candidate_id, results.votos.astype(int))), 5)
    cards = projection_cards(results, allocation, SimpleNamespace(included=25, expected=25),
                             5, candidate_visuals(candidates), roster=load_council_candidates(config))
    names = ['CONCEJAL A1', 'CONCEJAL A2', 'CONCEJAL A3', 'CONCEJAL A4', 'CONCEJAL A5']
    assert [cards.index(f'<li>{name}</li>') for name in names] == sorted(cards.index(f'<li>{name}</li>') for name in names)
    assert 'Candidatura A' not in cards
    assert '<li>N/A</li>' not in cards


def test_legacy_projection_link_keeps_admin_access_hidden(monkeypatch):
    monkeypatch.delenv('ELECTION_CONFIG', raising=False)
    app = AppTest.from_file(str(ROOT / 'views/projection.py'), default_timeout=20).run()
    assert not app.exception
    assert not any('/admin' in item.value for item in app.markdown)
    assert any('cp-shell' in item.value for item in app.get('html'))
