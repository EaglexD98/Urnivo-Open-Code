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


def state_for(row: dict) -> tuple[str, list[str]]:
    result = process_submissions(
        master_frame(), submissions_frame(row), candidates_frame()
    ).submissions.iloc[0]
    return result["estado"], result["validation_errors"]


def test_valid_jrv_is_validated_and_calculates_valid_votes():
    pipeline = process_submissions(
        master_frame(), submissions_frame(submission()), candidates_frame()
    )
    row = pipeline.submissions.iloc[0]
    assert row["estado"] == "VALIDADA"
    assert row["votos_validos"] == 60
    assert row["total_contabilizado"] == 63
    assert row["diferencia"] == 0


def test_nonexistent_jrv_is_rejected_and_does_not_count_as_received():
    pipeline = process_submissions(
        master_frame(), submissions_frame(submission("EJM-R99-J999-M")), candidates_frame()
    )
    row = pipeline.submissions.iloc[0]
    assert row["estado"] == "RECHAZADA"
    assert "inexistente" in " ".join(row["validation_errors"]).lower()
    assert len(pipeline.nonexistent_submissions) == 1
    assert set(pipeline.juntas["estado"]) == {"PENDIENTE"}


def test_missing_jrv_code_is_rejected():
    state, errors = state_for(submission(code=""))
    assert state == "RECHAZADA"
    assert "Código de JRV obligatorio" in errors


def test_negative_votes_are_observed():
    state, errors = state_for(submission(votos_candidato_01="-1", total_sufragantes="22"))
    assert state == "OBSERVADA"
    assert any("mayor o igual a cero" in error for error in errors)


def test_sum_mismatch_is_observed():
    state, errors = state_for(submission(total_sufragantes="70"))
    assert state == "OBSERVADA"
    assert any("Diferencia entre total" in error for error in errors)


def test_missing_photo_is_observed():
    state, errors = state_for(submission(foto_acta=""))
    assert state == "OBSERVADA"
    assert "Fotografía del acta ausente" in errors


def test_duplicate_preserves_first_and_marks_only_later_submission():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(submission(submission_id="S1"), submission(submission_id="S2")),
        candidates_frame(),
    )
    assert pipeline.submissions["estado"].tolist() == ["VALIDADA", "DUPLICADA"]
    assert pipeline.submissions["incluida_en_conteo"].tolist() == [True, False]
    junta = pipeline.juntas.loc[pipeline.juntas["codigo_jrv"] == "EJM-R01-J001-M"].iloc[0]
    assert junta["estado"] == "VALIDADA"
    assert junta["conflicto_duplicado"]
    assert junta["cantidad_envios"] == 2
    assert "S1" in junta["submission_ids"] and "S2" in junta["submission_ids"]


def test_inactive_jrv_is_rejected():
    state, errors = state_for(submission(code="EJM-R01-J002-M"))
    assert state == "RECHAZADA"
    assert any("inactiva" in error for error in errors)


def test_pending_jrv_is_derived_from_master_difference():
    pipeline = process_submissions(
        master_frame(), submissions_frame(submission()), candidates_frame()
    )
    pending = pipeline.juntas.loc[pipeline.juntas["estado"] == "PENDIENTE"]
    assert pending["codigo_jrv"].tolist() == ["EJM-R01-J001-F"]


def test_rejected_submission_keeps_catalog_jrv_pending():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(submission(usuario_recolector="intruso")),
        candidates_frame(),
        validation_settings=ValidationSettings(check_collector_assignment=True),
        collectors=collectors_frame(), assignments=assignments_frame(),
    )
    rejected = pipeline.submissions.iloc[0]
    junta = pipeline.juntas.loc[
        pipeline.juntas["codigo_jrv"] == "EJM-R01-J001-M"
    ].iloc[0]
    assert rejected["estado"] == "RECHAZADA"
    assert junta["estado"] == "PENDIENTE"
    assert junta["cantidad_envios"] == 0


def test_rejected_submission_cannot_poison_later_authorized_submission_as_duplicate():
    pipeline = process_submissions(
        master_frame(),
        submissions_frame(
            submission(submission_id="REJECTED", usuario_recolector="intruso"),
            submission(submission_id="AUTHORIZED", usuario_recolector="delegado_1"),
        ),
        candidates_frame(),
        validation_settings=ValidationSettings(check_collector_assignment=True),
        collectors=collectors_frame(), assignments=assignments_frame(),
    )
    states = pipeline.submissions.set_index("submission_id")["estado"].to_dict()
    assert states == {"REJECTED": "RECHAZADA", "AUTHORIZED": "VALIDADA"}
    junta = pipeline.juntas.loc[
        pipeline.juntas["codigo_jrv"] == "EJM-R01-J001-M"
    ].iloc[0]
    assert junta["estado"] == "VALIDADA"
    assert junta["cantidad_envios"] == 1
