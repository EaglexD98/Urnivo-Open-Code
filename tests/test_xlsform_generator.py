from pathlib import Path
import re

from openpyxl import load_workbook
import pytest

from scripts.generate_kobo_xlsform import (
    FORM_ID,
    FORM_TITLE,
    generate_xlsform,
    validate_generated_workbook,
)
from src.data_loader import load_candidates, load_master
from tests.helpers import candidates_frame, master_frame


ROOT = Path(__file__).resolve().parents[1]


def sheet_records(path: Path, sheet_name: str) -> list[dict]:
    workbook = load_workbook(path, data_only=False, read_only=True)
    sheet = workbook[sheet_name]
    rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    headers = [str(value) for value in rows[0]]
    return [dict(zip(headers, ("" if value is None else value for value in row))) for row in rows[1:]]


def test_generated_repository_xlsform_has_required_sheets_and_catalog_counts():
    path = ROOT / "forms/acta_alcaldia.xlsx"
    candidates = load_candidates(ROOT / "data/candidatos.csv")
    master = load_master(ROOT / "data/juntas.csv")
    validate_generated_workbook(path, candidates, master)
    workbook = load_workbook(path, read_only=True)
    assert workbook.sheetnames == ["survey", "choices", "settings"]
    workbook.close()
    choices = sheet_records(path, "choices")
    assert len(choices) == int(master["activa"].sum()) == 25
    assert {row["name"] for row in choices} == set(master.loc[master["activa"], "codigo_jrv"])


@pytest.mark.parametrize("candidate_count", [3, 8, 9])
def test_same_generator_supports_variable_candidates(tmp_path, candidate_count):
    candidates = candidates_frame(candidate_count)
    master = master_frame()
    output = generate_xlsform(candidates, master, tmp_path / f"form-{candidate_count}.xlsx")
    survey = sheet_records(output, "survey")
    vote_rows = [row for row in survey if re.fullmatch(r"votos_candidato_\d+", str(row["name"]))]
    assert [row["name"] for row in vote_rows] == [
        f"votos_candidato_{index:02d}" for index in range(1, candidate_count + 1)
    ]
    assert all(row["type"] == "integer" for row in vote_rows)
    assert all(row["required"] == "yes" for row in vote_rows)
    assert all(row["constraint"] == ". >= 0" for row in vote_rows)
    total = next(row for row in survey if row["name"] == "total_contabilizado")
    assert all(f"${{votos_candidato_{index:02d}}}" in total["calculation"] for index in range(1, candidate_count + 1))


def test_vote_photo_warning_and_optional_fields_match_contract(tmp_path):
    output = generate_xlsform(candidates_frame(), master_frame(), tmp_path / "form.xlsx")
    survey = {row["name"]: row for row in sheet_records(output, "survey") if row["name"]}
    for name in ["votos_blancos", "votos_nulos", "total_sufragantes"]:
        assert survey[name]["type"] == "integer"
        assert survey[name]["required"] == "yes"
        assert survey[name]["constraint"] == ". >= 0"
    assert "ausentes" not in survey
    assert "${ausentes}" not in survey["resumen_verificacion"]["label"]
    assert "${ausentes}" not in survey["total_contabilizado"]["calculation"]
    assert survey["codigo_reporte"]["type"] == "calculate"
    assert survey["codigo_reporte"]["calculation"] == "concat(${codigo_jrv}, '-', ${codigo_aleatorio})"
    assert survey["codigo_aleatorio"]["calculation"] == "once(substr(uuid(), 0, 8))"
    assert "${codigo_reporte}" in survey["comprobante_reporte"]["label"]
    assert survey["foto_acta"]["type"] == "image"
    assert survey["foto_acta"]["required"] == "yes"
    assert "numero_acta" not in survey and "numero_control" not in survey
    assert survey["observacion_delegado"]["appearance"] == "multiline"
    assert survey["diferencia_acta"]["calculation"] == "${total_contabilizado} - ${total_sufragantes}"
    assert survey["advertencia_diferencia"]["relevant"] == (
        "string(number(${diferencia_acta})) != 'NaN' and ${diferencia_acta} != 0")
    assert survey["confirmacion_suma"]["relevant"].startswith("string(number(${diferencia_acta})) != 'NaN' and ")
    assert survey["resumen_verificacion"]["relevant"] == "string(number(${diferencia_acta})) != 'NaN'"
    assert survey["advertencia_diferencia"]["constraint"] == ""


def test_jrv_choices_exclude_inactive_and_keep_exact_code(tmp_path):
    output = generate_xlsform(candidates_frame(), master_frame(), tmp_path / "form.xlsx")
    choices = sheet_records(output, "choices")
    assert {row["name"] for row in choices} == {
        "EJM-R01-J001-M", "EJM-R01-J001-F",
    }
    assert all(str(row["label"]).startswith(str(row["name"])) for row in choices)
    assert any("Masculino" in str(row["label"]) for row in choices)
    assert any("Femenino" in str(row["label"]) for row in choices)


def test_settings_and_metadata_are_stable(tmp_path):
    output = generate_xlsform(candidates_frame(), master_frame(), tmp_path / "form.xlsx")
    settings = sheet_records(output, "settings")[0]
    survey = {row["name"]: row for row in sheet_records(output, "survey") if row["name"]}
    assert settings["form_title"] == FORM_TITLE
    assert settings["form_id"] == FORM_ID
    assert settings["instance_name"] == "${codigo_jrv}"
    assert {survey[name]["type"] for name in ["start_time", "end_time", "device_id", "form_username"]} == {
        "start", "end", "deviceid", "username",
    }


def test_form_validation_rejects_counting_absent_as_votes(tmp_path):
    candidates, master = candidates_frame(), master_frame()
    output = generate_xlsform(candidates, master, tmp_path / "form.xlsx")
    workbook = load_workbook(output)
    sheet = workbook["survey"]
    headers = [cell.value for cell in sheet[1]]
    name_column, calculation_column = headers.index("name"), headers.index("calculation")
    for row in sheet.iter_rows(min_row=2):
        if row[name_column].value == "total_contabilizado":
            row[calculation_column].value += " + ${ausentes}"
    workbook.save(output)
    workbook.close()
    with pytest.raises(ValueError, match="únicamente los votos"):
        validate_generated_workbook(output, candidates, master)


@pytest.mark.parametrize('field,column,value,error', [
    ('codigo_reporte', 'calculation', "uuid()", 'automáticamente'),
    ('foto_acta', 'required', '', 'fotografía'),
    ('codigo_jrv', 'required', '', 'mesa'),
    ('codigo_aleatorio', 'calculation', 'uuid()', 'automáticamente'),
    ('observacion_delegado', 'required', 'yes', 'opcional'),
    ('total_contabilizado', 'calculation', '${votos_candidato_01} + ${votos_candidato_01} + ${votos_candidato_02} + ${votos_blancos} + ${votos_nulos}', 'únicamente los votos'),
])
def test_form_audit_rejects_broken_capture_contract(tmp_path, field, column, value, error):
    output = generate_xlsform(candidates_frame(), master_frame(), tmp_path / 'form.xlsx')
    workbook = load_workbook(output)
    sheet = workbook['survey']
    headers = [cell.value for cell in sheet[1]]
    for row in sheet.iter_rows(min_row=2):
        if row[headers.index('name')].value == field:
            row[headers.index(column)].value = value
    workbook.save(output)
    workbook.close()
    with pytest.raises(ValueError, match=error):
        validate_generated_workbook(output, candidates_frame(), master_frame())


def test_questions_follow_the_printed_acta_order(tmp_path):
    output = generate_xlsform(candidates_frame(3), master_frame(), tmp_path / "form.xlsx")
    survey = sheet_records(output, "survey")
    names = [row["name"] for row in survey if row["type"] == "integer"]
    assert names == ["total_sufragantes", "votos_blancos", "votos_nulos",
                     "votos_candidato_01", "votos_candidato_02", "votos_candidato_03"]
    first = next(row for row in survey if row["name"] == "votos_candidato_01")
    lista = candidates_frame(3).sort_values("orden").iloc[0]
    assert first["label"] == f"{lista['lista']} — {lista['nombre']}"


def test_veedor_key_is_typed_by_hand_with_a_format_check():
    from scripts.generate_kobo_xlsform import build_survey
    from tests.helpers import candidates_frame
    row = build_survey(candidates_frame(9)).set_index("name").loc["clave_veedor"]
    assert row.read_only == "" and row.required == "yes"
    assert "{6," in row.constraint


def test_typing_the_key_selects_the_mesa_without_publishing_keys(tmp_path):
    import hashlib
    from openpyxl import load_workbook
    from scripts.generate_kobo_xlsform import KEY_SALT, generate_xlsform, key_print, key_prints_by_mesa
    from src.data_loader import load_assignments, load_candidates, load_collectors, load_master
    collectors = load_collectors(ROOT / "data/veedores.csv")
    assignments = load_assignments(ROOT / "data/asignaciones_veedores.csv")
    prints = key_prints_by_mesa(collectors, assignments)
    assert len(prints) == 25 and len(set(prints.values())) == 25
    assert key_print(" 5pgy 2u") == hashlib.sha256((KEY_SALT + "5PGY2U").encode()).hexdigest()[:3]
    output = generate_xlsform(load_candidates(ROOT / "data/candidatos.csv"), load_master(ROOT / "data/juntas.csv"),
                              tmp_path / "form.xlsx", prints)
    workbook = load_workbook(output)
    text = " ".join(str(cell.value) for sheet in workbook for row in sheet.iter_rows() for cell in row if cell.value)
    assert not any(key in text for key in collectors["usuario"])  # keys never appear in the public form
    survey = {row[1].value: row for row in workbook["survey"].iter_rows(min_row=2)}
    header = [cell.value for cell in next(workbook["survey"].iter_rows(max_row=1))]
    mesa = dict(zip(header, [cell.value for cell in survey["codigo_jrv"]]))
    assert mesa["read_only"] == "yes" and "huella" in mesa["calculation"]
    assert "digest(" in dict(zip(header, [cell.value for cell in survey["huella_clave"]]))["calculation"]
