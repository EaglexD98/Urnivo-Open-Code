import pytest

from src.kobo_mapper import KoboMapper
from tests.helpers import candidates_frame


@pytest.mark.parametrize("candidate_count", [3, 8])
def test_raw_kobo_submission_maps_dynamic_candidates_and_metadata(candidate_count):
    raw = {
        "_id": 123,
        "_uuid": "uuid-123",
        "_root_uuid": "root-123",
        "_formhub_uuid": "form-123",
        "_submission_time": "2026-09-03T18:42:11Z",
        "_submitted_by": "delegado_1",
        "codigo_jrv": "EJM-R01-J001-M",
        "numero_acta": "A-1",
        "numero_control": "CTRL-1",
        "votos_blancos": "2",
        "votos_nulos": "1",
        "total_sufragantes": "100",
        "foto_acta": "acta.jpg",
        "observacion_delegado": "Sin novedad",
        "_attachments": [{
            "uid": "attachment-1", "filename": "acta.jpg",
            "question_xpath": "foto_acta",
            "download_url": "https://kf.kobotoolbox.org/api/v2/assets/a/data/123/attachments/x/",
        }],
    }
    for index in range(1, candidate_count + 1):
        raw[f"votos_candidato_{index:02d}"] = str(index * 10)

    mapped = KoboMapper(candidates_frame(candidate_count)).map_submission(raw)
    assert mapped["submission_id"] == "123"
    assert mapped["codigo_jrv"] == "EJM-R01-J001-M"
    assert mapped["usuario_recolector"] == "delegado_1"
    assert mapped["fecha_envio"] == "2026-09-03"
    assert mapped["hora_envio"] == "13:42:11"  # 18:42:11 UTC in Ecuador (UTC-5)
    assert mapped["foto_acta"] == "acta.jpg"
    assert mapped["kobo_attachment"]["uid"] == "attachment-1"
    assert mapped["kobo_uuid"] == "uuid-123"
    assert mapped["kobo_root_uuid"] == "root-123"
    assert mapped["kobo_formhub_uuid"] == "form-123"
    assert [mapped[f"votos_candidato_{i:02d}"] for i in range(1, candidate_count + 1)] == [
        str(i * 10) for i in range(1, candidate_count + 1)
    ]


def test_server_username_precedes_configured_text_fallback():
    mapper = KoboMapper(
        candidates_frame(), collector_fallback_field="delegado_escrito"
    )
    raw = {
        "_id": 1, "_submitted_by": "usuario_kobo",
        "delegado_escrito": "otro", "foto_acta": "foto.jpg",
    }
    assert mapper.map_submission(raw)["usuario_recolector"] == "usuario_kobo"


def test_personal_key_identifies_the_veedor_even_when_logged_in():
    mapper = KoboMapper(candidates_frame(), collector_key_field="clave_veedor")
    raw = {"_id": 1, "_submitted_by": "dueno_del_proyecto", "clave_veedor": " K7M2QX ", "foto_acta": "f.jpg"}
    assert mapper.map_submission(raw)["usuario_recolector"] == "K7M2QX"
    raw.pop("clave_veedor")
    assert mapper.map_submission(raw)["usuario_recolector"] == "dueno_del_proyecto"


def test_unknown_username_is_not_invented_without_fallback():
    mapped = KoboMapper(candidates_frame()).map_submission({"_id": 1})
    assert mapped["usuario_recolector"] == ""


def test_grouped_kobo_names_are_resolved_by_unique_suffix():
    raw = {"_id": 1, "identificacion/codigo_jrv": "EJM-R01-J001-M"}
    mapped = KoboMapper(candidates_frame()).map_submission(raw)
    assert mapped["codigo_jrv"] == "EJM-R01-J001-M"


def test_empty_kobo_project_returns_internal_columns():
    mapped = KoboMapper(candidates_frame(3)).map_submissions([])
    assert mapped.empty
    assert "votos_candidato_03" in mapped.columns
    assert "codigo_jrv" in mapped.columns


@pytest.mark.parametrize(("submission_time", "expected"), [
    # Kobo sends UTC, often without an explicit offset.
    ("2027-02-16T02:30:00", ("2027-02-15", "21:30:00")),
    ("2027-02-16T02:30:00Z", ("2027-02-15", "21:30:00")),
    ("2027-02-16T02:30:00.123456", ("2027-02-15", "21:30:00")),
    # An explicit offset is honored instead of being assumed to be UTC.
    ("2027-02-15T21:30:00-05:00", ("2027-02-15", "21:30:00")),
    ("2027-02-16T03:30:00+01:00", ("2027-02-15", "21:30:00")),
])
def test_submission_time_is_reported_in_ecuador_local_time(submission_time, expected):
    raw = {"_id": 1, "_submission_time": submission_time, "codigo_jrv": "EJM-R01-J001-M"}
    mapped = KoboMapper(candidates_frame(2)).map_submission(raw)
    assert (mapped["fecha_envio"], mapped["hora_envio"]) == expected
    assert mapped["kobo_submission_time"] == submission_time


def test_local_kobo_time_and_server_receipt_describe_the_same_instant():
    import pandas as pd
    from src.submission_identity import identify_submissions

    raw = {"_id": 1, "_submission_time": "2027-02-16T02:30:00", "codigo_jrv": "EJM-R01-J001-M"}
    mapped = KoboMapper(candidates_frame(2)).map_submission(raw)
    with_remote = identify_submissions(pd.DataFrame([mapped]))
    # The fallback path localizes fecha/hora as Ecuador; it must agree with the UTC source.
    without_remote = identify_submissions(pd.DataFrame([{**mapped, "kobo_submission_time": ""}]))
    assert with_remote.iloc[0]["recibido_utc"] == "2027-02-16T02:30:00+00:00"
    assert without_remote.iloc[0]["recibido_utc"] == with_remote.iloc[0]["recibido_utc"]
    assert with_remote.iloc[0]["recibido_ecuador"] == "15/02/2027 21:30:00"


def test_photo_with_spaces_matches_kobo_underscored_attachment():
    # Real case: a screenshot named with spaces, stored by Kobo with underscores.
    raw = {
        "_id": 7,
        "evidencia/foto_acta": "Screenshot from 2026-11-19 16-38-01-22_36_23.png",
        "_attachments": [{
            "uid": "att-7", "mimetype": "image/png", "question_xpath": "evidencia/foto_acta",
            "filename": "u/attachments/x/y/Screenshot_from_2026-11-19_16-38-01-22_36_23.png",
            "media_file_basename": "Screenshot from 2026-11-19 16-38-01-22_36_23.png",
            "download_url": "https://kf.kobotoolbox.org/api/v2/assets/a/data/7/attachments/att-7/",
        }],
    }
    mapped = KoboMapper(candidates_frame()).map_submission(raw)
    assert mapped["kobo_attachment"]["uid"] == "att-7"
    assert mapped["photo_available"]


def test_photo_answer_never_borrows_another_files_attachment():
    raw = {
        "_id": 8, "foto_acta": "acta real.jpg",
        "_attachments": [{
            "uid": "otra", "question_xpath": "foto_acta", "filename": "u/otra_foto.jpg",
            "download_url": "https://kf.kobotoolbox.org/api/v2/assets/a/data/8/attachments/otra/",
        }],
    }
    assert KoboMapper(candidates_frame()).map_submission(raw)["kobo_attachment"] is None


def test_typed_key_ignores_case_and_spaces():
    mapper = KoboMapper(candidates_frame(), collector_key_field="clave_veedor")
    raw = {"_id": 1, "clave_veedor": " k7m 2qx", "foto_acta": "f.jpg"}
    assert mapper.map_submission(raw)["usuario_recolector"] == "K7M2QX"
