from dataclasses import replace

import pandas as pd
import pytest

from src.config import ConfigurationError, load_config, validate_configuration
from src.data_loader import load_submissions
from src.kobo_mapper import KoboMapper
from src.processor import process_submissions
from src.config import ValidationSettings
from src.metrics import election_totals
from tests.helpers import (
    assignments_frame,
    candidates_frame,
    collectors_frame,
    master_frame,
    submission,
)


class Provider:
    def __init__(self, rows):
        self.rows = rows

    def fetch_submissions(self):
        return self.rows


def test_kobo_loader_feeds_same_pipeline_without_csv():
    raw = {
        "_id": 9, "_submitted_by": "delegado_1",
        "_submission_time": "2026-09-03T18:00:00Z",
        "codigo_jrv": "EJM-R01-J001-M", "numero_acta": "A1",
        "numero_control": "N1", "votos_candidato_01": "40",
        "votos_candidato_02": "20", "votos_blancos": "2",
        "votos_nulos": "1", "total_sufragantes": "63",
        "foto_acta": "acta.jpg", "observacion_delegado": "",
        "_attachments": [{
            "filename": "acta.jpg", "question_xpath": "foto_acta",
            "download_url": "https://kf.kobotoolbox.org/acta.jpg",
        }],
    }
    candidates = candidates_frame()
    submissions = load_submissions(
        source="kobo", candidates=candidates,
        provider=Provider([raw]), mapper=KoboMapper(candidates),
    )
    pipeline = process_submissions(
        master_frame(), submissions, candidates,
        collectors=collectors_frame(), assignments=assignments_frame(),
    )
    assert pipeline.submissions.iloc[0]["estado"] == "VALIDADA"
    assert pipeline.submissions.iloc[0]["votos_validos"] == 60


def test_empty_kobo_source_yields_all_active_jrv_pending():
    candidates = candidates_frame(3)
    submissions = load_submissions(
        source="kobo", candidates=candidates,
        provider=Provider([]), mapper=KoboMapper(candidates),
    )
    pipeline = process_submissions(master_frame(), submissions, candidates)
    assert submissions.empty
    assert set(pipeline.juntas["estado"]) == {"PENDIENTE"}
    assert "ausentes" in submissions


def test_grouped_absent_reaches_pipeline_and_does_not_add_votes():
    candidates, master = candidates_frame(), master_frame()
    master["electores"] = 350
    raw = submission(usuario_recolector="delegado_1")
    raw.update(_id=1, _submitted_by="delegado_1", **{"resultados/ausentes": "288"})
    def run():
        mapped = KoboMapper(candidates).map_submissions([raw])
        return process_submissions(master, mapped, candidates, validation_settings=ValidationSettings(require_photo=False),
                                   collectors=collectors_frame(), assignments=assignments_frame())
    pipeline = run()
    assert pipeline.submissions.iloc[0].ausentes == 288
    assert pipeline.submissions.iloc[0].estado == "OBSERVADA"
    assert election_totals(pipeline.submissions)["total_contabilizado"] == 63
    assert {item["tipo"] for item in pipeline.submissions.iloc[0].numeric_incidents} == {"SUFRAGANTES_Y_AUSENTES_NO_COINCIDEN_CON_PADRON"}
    raw["resultados/ausentes"] = "287"
    assert run().submissions.iloc[0].estado == "VALIDADA"


def test_data_source_requires_mapper_and_never_falls_back_to_csv():
    with pytest.raises(ValueError, match="mapper Kobo"):
        load_submissions(
            source="kobo", candidates=candidates_frame(), provider=Provider([]),
            csv_path="data/resultados_simulados.csv",
        )


def test_production_requires_kobo_source_and_enabled_flag():
    config = load_config("config/election.yaml")
    invalid = replace(
        config,
        system=replace(config.system, mode="PRODUCTION", data_source="csv"),
    )
    with pytest.raises(ConfigurationError, match="PRODUCTION requiere"):
        validate_configuration(
            invalid, candidates_frame(), master_frame(),
            collectors_frame(), assignments_frame(),
        )


@pytest.mark.parametrize("attachment,expected", [
    (None, "OBSERVADA"),
    ({"is_deleted": True}, "OBSERVADA"),
    ({"is_deleted": "true"}, "OBSERVADA"),
    ({"is_deleted": 1}, "OBSERVADA"),
    ({"download_url": ""}, "OBSERVADA"),
    ({"download_url": "http://kf.kobotoolbox.org/photo.jpg"}, "OBSERVADA"),
    ({"mimetype": "application/pdf"}, "OBSERVADA"),
    ({"filename": "otra_acta.jpg"}, "OBSERVADA"),
    ({}, "VALIDADA"),
    ({"filename": "attachments/acta.jpg"}, "VALIDADA"),
    ({"mimetype": "image/jpeg"}, "VALIDADA"),
    ({"download_url": "", "download_small_url": "https://kf.kobotoolbox.org/small.jpg"}, "VALIDADA"),
])
def test_photo_requires_available_attachment_before_counting(attachment, expected):
    raw = submission(foto_acta="acta.jpg")
    raw.update({"_id": 1, "_submitted_by": "delegado_1"})
    raw["_attachments"] = [] if attachment is None else [{
        "filename": "acta.jpg", "question_xpath": "foto_acta",
        "download_url": "https://kf.kobotoolbox.org/photo.jpg", **attachment,
    }]
    candidates = candidates_frame()
    rows = load_submissions(
        source="kobo", candidates=candidates, provider=Provider([raw]),
        mapper=KoboMapper(candidates),
    )
    result = process_submissions(
        master_frame(), rows, candidates,
        validation_settings=ValidationSettings(check_collector_assignment=True),
        collectors=collectors_frame(), assignments=assignments_frame(),
    )
    record = result.submissions.iloc[0]
    assert record["estado"] == expected
    assert record["foto_acta"] == "acta.jpg"  # Keep the original reference for audit.
    if expected == "OBSERVADA":
        assert "sin adjunto disponible" in record["motivos_validacion"]
        assert election_totals(result.submissions)["total_contabilizado"] == 0
    else:
        assert election_totals(result.submissions)["total_contabilizado"] == 63


def test_photo_requirement_can_still_be_disabled_explicitly():
    candidates = candidates_frame()
    raw = {**submission(foto_acta="acta.jpg"), "_id": 1, "_submitted_by": "delegado_1"}
    rows = load_submissions(
        source="kobo", candidates=candidates, provider=Provider([raw]), mapper=KoboMapper(candidates),
    )
    result = process_submissions(
        master_frame(), rows, candidates,
        validation_settings=ValidationSettings(require_photo=False),
    )
    assert result.submissions.iloc[0]["estado"] == "VALIDADA"
