from src.config import ValidationSettings
from src.processor import process_submissions
from src.simulator import generate_submissions
from tests.helpers import (
    assignments_frame,
    candidates_frame,
    collectors_frame,
    master_frame,
)


def test_simulator_uses_dynamic_catalogs_and_scenarios():
    master = master_frame()
    candidates = candidates_frame(8)
    collectors = collectors_frame()
    assignments = assignments_frame()
    submissions = generate_submissions(
        master, candidates, collectors, assignments,
        photo_reference="data/mock_actas/acta_simulada.svg",
        pending=0, observed=0, duplicates=0, invalid_assignment=1,
        unknown_collector=1, unknown_jrv=1, seed=7,
    )
    assert len(submissions) == 3
    assert all(f"votos_candidato_{index:02d}" in submissions for index in range(1, 9))
    pipeline = process_submissions(
        master, submissions, candidates, collectors=collectors,
        assignments=assignments,
        validation_settings=ValidationSettings(check_collector_assignment=True),
    )
    assert len(pipeline.nonexistent_submissions) == 1
    assert int((pipeline.submissions["estado"] == "RECHAZADA").sum()) == 3
