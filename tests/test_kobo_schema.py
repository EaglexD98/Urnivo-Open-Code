import pandas as pd

from src.kobo_schema import extract_kobo_fields, validate_kobo_schema
from tests.helpers import candidates_frame


def fields_for(candidate_count: int) -> pd.DataFrame:
    fields = [
        ("codigo_jrv", "select_one"), ("numero_acta", "text"),
        ("numero_control", "text"), ("votos_blancos", "integer"),
        ("votos_nulos", "integer"), ("total_sufragantes", "integer"),
        ("foto_acta", "image"), ("observacion_delegado", "text"),
    ]
    fields.extend((f"votos_candidato_{i:02d}", "integer") for i in range(1, candidate_count + 1))
    return pd.DataFrame([{"name": name, "type": kind, "label": name} for name, kind in fields])


def test_extract_form_fields_exposes_only_name_type_label():
    asset = {"content": {"survey": [
        {"name": "grupo", "type": "begin_group", "label": ["Grupo"]},
        {"name": "codigo_jrv", "type": "text", "label": ["Código JRV"], "required": True},
    ]}}
    fields = extract_kobo_fields(asset)
    assert fields.to_dict("records") == [
        {"name": "codigo_jrv", "type": "text", "label": "Código JRV"}
    ]


def test_schema_validates_dynamic_candidate_count():
    report = validate_kobo_schema(fields_for(8), candidates_frame(8))
    assert report.ok
    assert report.expected_candidate_fields == 8
    assert report.found_candidate_fields == 8


def test_schema_reports_missing_unexpected_and_candidate_count():
    fields = fields_for(3)
    fields = fields.loc[fields["name"] != "total_sufragantes"].reset_index(drop=True)
    fields.loc[len(fields)] = {"name": "campo_extra", "type": "text", "label": "Extra"}
    report = validate_kobo_schema(fields, candidates_frame(5))
    assert not report.ok
    assert "total_sufragantes" in report.missing
    assert "votos_candidato_05" in report.missing
    assert "campo_extra" in report.unexpected
    assert report.expected_candidate_fields == 5
    assert report.found_candidate_fields == 3


def test_absent_is_recognized_and_old_forms_remain_compatible():
    fields = fields_for(3)
    assert validate_kobo_schema(fields, candidates_frame(3)).ok
    fields.loc[len(fields)] = {"name": "resultados/ausentes", "type": "integer", "label": "Ausentes"}
    report = validate_kobo_schema(fields, candidates_frame(3))
    assert report.ok and not report.unexpected
    fields.loc[fields.name == "resultados/ausentes", "type"] = "text"
    report = validate_kobo_schema(fields, candidates_frame(3))
    assert not report.ok
    assert any("ausentes" in issue for issue in report.type_mismatches)
