import pandas as pd

from src.config import ValidationSettings
from src.processor import process_submissions
from tests.helpers import (
    assignments_frame,
    candidates_frame,
    collectors_frame,
    master_frame,
    submission,
    submissions_frame,
)


ASSIGNMENT_VALIDATION = ValidationSettings(check_collector_assignment=True)


def classify(username: str, assignments: pd.DataFrame, code: str = "EJM-R01-J001-M"):
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(submission(code=code, usuario_recolector=username)),
        candidates_frame(),
        validation_settings=ASSIGNMENT_VALIDATION,
        collectors=collectors_frame(),
        assignments=assignments,
    )
    return pipeline.submissions.iloc[0]


def test_known_active_collector_assigned_to_correct_recinto_is_valid():
    row = classify("delegado_1", assignments_frame())
    assert row["estado"] == "VALIDADA"


def test_inactive_collector_is_rejected():
    row = classify(
        "delegado_inactivo", assignments_frame(("V003", "RECINTO", "R01"))
    )
    assert row["estado"] == "RECHAZADA"
    assert "Recolector inactivo" in row["validation_errors"]


def test_unknown_collector_is_rejected():
    row = classify("usuario_no_registrado", assignments_frame())
    assert row["estado"] == "RECHAZADA"
    assert "Recolector desconocido" in row["validation_errors"]


def test_collector_outside_assigned_recinto_is_rejected():
    row = classify("delegado_2", assignments_frame(("V002", "RECINTO", "R02")))
    assert row["estado"] == "RECHAZADA"
    assert "Recolector no autorizado para esta JRV" in row["validation_errors"]


def test_direct_jrv_assignment_is_supported():
    row = classify(
        "delegado_2",
        assignments_frame(("V002", "JRV", "EJM-R01-J001-M")),
    )
    assert row["estado"] == "VALIDADA"


def test_missing_assignment_is_rejected():
    empty = pd.DataFrame(columns=["collector_id", "tipo", "objeto_id"])
    row = classify("delegado_2", empty)
    assert row["estado"] == "RECHAZADA"
    assert "Recolector no autorizado para esta JRV" in row["validation_errors"]


def test_assignment_rule_can_be_disabled():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(submission(usuario_recolector="usuario_no_registrado")),
        candidates_frame(),
        validation_settings=ValidationSettings(check_collector_assignment=False),
        collectors=collectors_frame(),
        assignments=pd.DataFrame(columns=["collector_id", "tipo", "objeto_id"]),
    )
    assert pipeline.submissions.iloc[0]["estado"] == "VALIDADA"


def test_photo_totals_and_negative_rules_can_be_disabled():
    settings = ValidationSettings(
        require_photo=False,
        validate_totals=False,
        reject_negative_votes=False,
        check_collector_assignment=False,
    )
    row = process_submissions(
        master_frame(),
        submissions_frame(submission(votos_candidato_01="-2", total_sufragantes="999", foto_acta="")),
        candidates_frame(),
        validation_settings=settings,
    ).submissions.iloc[0]
    assert row["estado"] == "VALIDADA"
