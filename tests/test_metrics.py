from pathlib import Path

import pytest

from src.config import ValidationSettings, load_config, validate_configuration
from src.data_loader import (
    load_assignments, load_candidates, load_collectors, load_master, load_submissions,
)
from src.metrics import build_summary, candidate_results, election_totals, progress_by_recinto
from src.processor import process_submissions
from tests.helpers import candidates_frame, master_frame, submission, submissions_frame
from tests.helpers import assignments_frame, collectors_frame


ROOT = Path(__file__).resolve().parents[1]


def test_simulation_metrics_match_manual_control_totals():
    config = load_config(ROOT / "config/election.demo.yaml")
    master = load_master(config.data_path("jrv"))
    candidates = load_candidates(config.data_path("candidates"))
    collectors = load_collectors(config.data_path("collectors"))
    assignments = load_assignments(config.data_path("assignments"))
    validate_configuration(config, candidates, master, collectors, assignments)
    raw = load_submissions(
        source="csv", candidates=candidates,
        csv_path=ROOT / "data/resultados_simulados.csv",
    )
    pipeline = process_submissions(
        master, raw, candidates, validation_settings=config.validation,
        collectors=collectors, assignments=assignments,
    )
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    totals = election_totals(pipeline.submissions)
    results = candidate_results(pipeline.submissions, candidates)

    assert summary.expected == 40
    assert summary.received == 35
    assert summary.validated == 32
    assert summary.observed == 3
    assert summary.duplicated == 2
    assert summary.rejected == 1
    assert summary.pending == 5
    assert summary.received_pct == 87.5
    assert summary.validated_pct == 80.0
    assert results["votos"].tolist() == [2279, 2016, 2156]
    assert totals == {
        "votos_validos": 6451, "votos_blancos": 150, "votos_nulos": 140,
        "total_contabilizado": 6741, "total_sufragantes_reportados": 6745,
        "diferencia_global": -4,
    }
    assert len(pipeline.nonexistent_submissions) == 0
    assert len(pipeline.rejected_submissions) == 1


def test_candidate_percentages_use_valid_votes_only():
    pipeline = process_submissions(
        master_frame(), submissions_frame(submission()), candidates_frame()
    )
    results = candidate_results(pipeline.submissions, candidates_frame())
    assert results["porcentaje"].tolist() == [40 / 60 * 100, 20 / 60 * 100]
    assert results["porcentaje"].sum() == pytest.approx(100.0)


def test_nine_candidate_catalog_counts_each_field_once():
    config = load_config(ROOT / "config/election.yaml")
    candidates = load_candidates(config.data_path("candidates"))
    assert len(candidates.loc[candidates.activo]) == 9
    row = submission(candidate_count=9, total_sufragantes="48")
    row.update({f"votos_candidato_{index:02d}": str(index) for index in range(1, 10)})
    pipeline = process_submissions(master_frame(), submissions_frame(row), candidates)
    assert pipeline.submissions.iloc[0]["estado"] == "VALIDADA"
    results = candidate_results(pipeline.submissions, candidates)
    assert results["votos"].tolist() == list(range(1, 10))
    assert election_totals(pipeline.submissions)["votos_validos"] == 45


def test_unknown_and_later_duplicate_are_excluded_from_results():
    rows = [
        submission("EJM-R01-J001-M", "VALID"),
        submission("EJM-R99-J999-M", "OBS-UNKNOWN", votos_candidato_01="7777", total_sufragantes="7800"),
        submission("EJM-R01-J001-F", "OBS", votos_candidato_01="9999", total_sufragantes="1"),
        submission("EJM-R01-J001-F", "DUP", votos_candidato_01="8888", total_sufragantes="8911"),
    ]
    pipeline = process_submissions(master_frame(), submissions_frame(*rows), candidates_frame())
    results = candidate_results(pipeline.submissions, candidates_frame())
    totals = election_totals(pipeline.submissions)
    assert results["votos"].tolist() == [10039, 40]
    assert totals["votos_validos"] == 10079
    assert totals["total_contabilizado"] == 10085


def test_progress_by_recinto_counts_codes_not_submission_rows():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(submission(submission_id="S1"), submission(submission_id="S2")),
        candidates_frame(),
    )
    progress = progress_by_recinto(pipeline.juntas).iloc[0]
    assert progress["jrv_esperadas"] == 2
    assert progress["jrv_recibidas"] == 1
    assert progress["jrv_duplicadas"] == 1
    assert progress["jrv_pendientes"] == 1
    assert progress["porcentaje_procesado"] == 50.0
    assert progress["sufragantes_reportados"] == 63


def test_rejected_submission_is_not_received_or_aggregated():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(
            submission(
                usuario_recolector="intruso", votos_candidato_01="9999",
                total_sufragantes="10022",
            )
        ),
        candidates_frame(),
        validation_settings=ValidationSettings(check_collector_assignment=True),
        collectors=collectors_frame(), assignments=assignments_frame(),
    )
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    totals = election_totals(pipeline.submissions)
    assert summary.received == 0
    assert summary.rejected == 1
    assert summary.pending == 2
    assert totals["votos_validos"] == 0
