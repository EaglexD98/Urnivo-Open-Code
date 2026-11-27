import pandas as pd
import pytest

from src.metrics import build_summary, candidate_results, progress_by_recinto
from src.processor import process_submissions
from tests.helpers import candidates_frame, submission, submissions_frame


def variable_master(jrv_count: int, recinto_count: int) -> pd.DataFrame:
    rows = []
    for index in range(jrv_count):
        recinto_number = index % recinto_count + 1
        rows.append({
            "codigo_jrv": f"ELE-R{recinto_number:02d}-J{index + 1:03d}-M",
            "provincia": "P", "canton": "C", "parroquia": "Parroquia",
            "recinto": f"Recinto {recinto_number}",
            "codigo_recinto": f"R{recinto_number:02d}",
            "numero_junta": f"{index + 1:03d}", "sexo_junta": "M", "activa": True,
        })
    return pd.DataFrame(rows)


@pytest.mark.parametrize("candidate_count", [2, 8])
def test_dynamic_candidates_are_processed_and_aggregated(candidate_count: int):
    master = variable_master(1, 1)
    candidates = candidates_frame(candidate_count)
    raw = submissions_frame(
        submission(
            code=master.iloc[0]["codigo_jrv"], candidate_count=candidate_count
        )
    )
    pipeline = process_submissions(master, raw, candidates)
    results = candidate_results(pipeline.submissions, candidates)
    assert len(results) == candidate_count
    assert results["candidate_id"].tolist() == [f"C{index:02d}" for index in range(1, candidate_count + 1)]
    assert results["porcentaje"].sum() == pytest.approx(100.0)


@pytest.mark.parametrize(
    ("jrv_count", "recinto_count"), [(5, 2), (80, 15)]
)
def test_variable_jrv_and_multiple_recintos(jrv_count: int, recinto_count: int):
    master = variable_master(jrv_count, recinto_count)
    candidates = candidates_frame()
    rows = [
        submission(code=code, submission_id=f"S{index}")
        for index, code in enumerate(master["codigo_jrv"].iloc[:-1], start=1)
    ]
    pipeline = process_submissions(master, submissions_frame(*rows), candidates)
    summary = build_summary(pipeline.juntas)
    progress = progress_by_recinto(pipeline.juntas)
    assert summary.expected == jrv_count
    assert summary.received == jrv_count - 1
    assert summary.pending == 1
    assert len(progress) == recinto_count

