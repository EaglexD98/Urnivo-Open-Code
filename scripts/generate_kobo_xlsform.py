"""Generate the importable Kobo XLSForm from the current election catalogs."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.data_loader import candidate_vote_columns, load_assignments, load_candidates, load_collectors, load_master


FORM_TITLE = "ACTA DE ESCRUTINIO - ALCALDÍA EJEMPLO"
FORM_ID = "acta_alcaldia"
JRV_LIST_NAME = "jrv_ejemplo"
SURVEY_COLUMNS = [
    "type", "name", "label", "hint", "required", "required_message",
    "constraint", "constraint_message", "calculation", "relevant", "appearance", "read_only",
]
CHOICE_COLUMNS = ["list_name", "name", "label"]
# Typing the key selects the mesa. The public form only carries the first three
# characters of a salted SHA-256 of each key: enough to pick the mesa, while
# tens of thousands of keys share each print, so the real key stays secret.
# Urnivo still checks the full key on every acta.
KEY_SALT = "urnivo-0:"
KEY_PRINT_LENGTH = 3
_LOWER = "abcdefghijklmnopqrstuvwxyz"
NORMALIZED_KEY = f"translate(translate(${{clave_veedor}}, ' ', ''), '{_LOWER}', '{_LOWER.upper()}')"
KEY_PRINT_CALCULATION = (
    f"if(string-length({NORMALIZED_KEY}) = 6, "
    f"substr(digest(concat('{KEY_SALT}', {NORMALIZED_KEY}), 'SHA-256', 'hex'), 0, {KEY_PRINT_LENGTH}), '')"
)
MESA_FROM_KEY = (
    f"if(${{huella_clave}} != '', instance('{{jrv}}')/root/item[huella = ${{huella_clave}}]/name, '')"
)


def key_print(key: str) -> str:
    normalized = str(key).replace(" ", "").upper()
    return hashlib.sha256((KEY_SALT + normalized).encode()).hexdigest()[:KEY_PRINT_LENGTH]


def key_prints_by_mesa(collectors: pd.DataFrame, assignments: pd.DataFrame) -> dict[str, str]:
    keys = dict(zip(collectors.loc[collectors["activo"], "collector_id"], collectors.loc[collectors["activo"], "usuario"]))
    prints = {row.objeto_id: key_print(keys[row.collector_id])
              for row in assignments.loc[assignments["tipo"] == "JRV"].itertuples() if row.collector_id in keys}
    if len(set(prints.values())) != len(prints):
        raise ValueError("Dos claves comparten huella; cambie KEY_SALT para que sean distintas.")
    return prints
SETTINGS_COLUMNS = ["form_title", "form_id", "instance_name"]
RANDOM_PART_CALCULATION = "once(substr(uuid(), 0, 8))"
REPORT_CODE_CALCULATION = "concat(${codigo_jrv}, '-', ${codigo_aleatorio})"
# Empty answers make the sum NaN, and NaN != 0 is true: only judge a complete sum.
SUM_READY = "string(number(${diferencia_acta})) != 'NaN'"
DIFFERENCE_RELEVANT = SUM_READY + " and ${diferencia_acta} != 0"
GENERAL_PIPELINE_FIELDS = {
    "codigo_jrv", "codigo_reporte", "clave_veedor", "votos_blancos",
    "votos_nulos", "total_sufragantes", "foto_acta", "observacion_delegado",
}
NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def _row(question_type: str, name: str = "", label: str = "", **values: str) -> dict[str, str]:
    row = {column: "" for column in SURVEY_COLUMNS}
    row.update({"type": question_type, "name": name, "label": label})
    row.update(values)
    return row


def _required_integer(name: str, label: str) -> dict[str, str]:
    return _row(
        "integer", name, label,
        required="yes",
        required_message="Este campo es obligatorio.",
        constraint=". >= 0",
        constraint_message="Ingrese un número entero mayor o igual a cero.",
    )


def _sex_label(value: object) -> str:
    normalized = str(value).strip().upper()
    return {"M": "Masculino", "F": "Femenino"}.get(normalized, normalized or "No especificado")


def build_survey(candidates: pd.DataFrame, *, mesa_from_key: bool = False) -> pd.DataFrame:
    active = candidates.loc[candidates["activo"]].sort_values("orden")
    candidate_rows = [
        _required_integer(
            candidate.campo_votos,
            # Same reading order as the printed acta: list first, then name.
            f"{candidate.lista} — {candidate.nombre}",
        )
        for candidate in active.itertuples(index=False)
    ]
    vote_names = candidate_vote_columns(candidates)
    total_formula = " + ".join(
        [*(f"${{{name}}}" for name in vote_names), "${votos_blancos}", "${votos_nulos}"]
    )
    rows = [
        # The random part is fixed once per report; the code follows the selected JRV.
        _row("calculate", "codigo_aleatorio", calculation=RANDOM_PART_CALCULATION),
        _row("calculate", "codigo_reporte", calculation=REPORT_CODE_CALCULATION),
        _row("start", "start_time"),
        _row("end", "end_time"),
        _row("deviceid", "device_id"),
        _row("username", "form_username"),
        _row(
            "note", "descripcion_sistema",
            "Sistema interno de conteo preliminar. No constituye un resultado oficial del CNE.",
        ),
        # Typed by the veedor (works like a password); the app matches it to the JRV.
        _row(
            "text", "clave_veedor", "Clave del veedor",
            hint="Escriba la clave de 6 caracteres que le entregaron. Solo sirve para su mesa.",
            required="yes", required_message="Escriba su clave de veedor.",
            constraint="regex(normalize-space(.), '^[A-Za-z0-9 ]{6,}$')" + (" and ${codigo_jrv} != ''" if mesa_from_key else ""),
            constraint_message="Clave no reconocida. Revise las 6 letras o números de su clave." if mesa_from_key
            else "La clave tiene 6 letras o números, sin espacios.",
        ),
        *([_row("calculate", "huella_clave", calculation=KEY_PRINT_CALCULATION)] if mesa_from_key else []),
        _row("begin group", "identificacion_jrv", "1. MESA DEL ACTA"),
        _row(
            f"select_one {JRV_LIST_NAME}", "codigo_jrv", "Su mesa (JRV)" if mesa_from_key else "Seleccione la mesa (JRV)",
            hint="Se completa sola con su clave. Compruebe que es la mesa del acta." if mesa_from_key
            else "Elija la mesa del acta que va a enviar.",
            required="yes", required_message="Escriba su clave para completar la mesa." if mesa_from_key else "Debe seleccionar una JRV.",
            appearance="minimal" if mesa_from_key else "autocomplete minimal",
            **({"calculation": MESA_FROM_KEY.replace("{jrv}", JRV_LIST_NAME), "read_only": "yes"} if mesa_from_key else {}),
        ),
        _row("end group"),
        _row("begin group", "resultados", "2. COPIE LOS RESULTADOS DEL ACTA"),
        {**_required_integer("total_sufragantes", "Total de sufragantes (personas que votaron)"),
         "hint": "Copie TOTAL DE SUFRAGANTES del acta: corresponde a firmas y huellas. No es el padrón de personas habilitadas."},
        _required_integer("votos_blancos", "Votos blancos"),
        _required_integer("votos_nulos", "Votos nulos"),
        *candidate_rows,
        _row("end group"),
        _row("begin group", "verificacion", "3. REVISE LA SUMA"),
        _row("calculate", "total_contabilizado", calculation=total_formula),
        _row(
            "calculate", "diferencia_acta",
            calculation="${total_contabilizado} - ${total_sufragantes}",
        ),
        _row(
            "note", "resumen_verificacion",
            "Suma de votos (candidatos + blancos + nulos): ${total_contabilizado}\n"
            "Personas que votaron según el acta: ${total_sufragantes}\n"
            "Diferencia (votos menos personas): ${diferencia_acta}",
            relevant=SUM_READY,
        ),
        _row(
            "note", "confirmacion_suma",
            "La suma coincide con el total de sufragantes. Compruebe también la fotografía antes de enviar.",
            relevant=SUM_READY + " and ${diferencia_acta} = 0",
        ),
        _row(
            "note", "advertencia_diferencia",
            "La suma de votos no coincide con los sufragantes. Compare los datos con la fotografía. "
            "Si los copió mal, corríjalos. Si el acta tiene esa misma diferencia, conserve las cifras, explique la novedad en Observaciones y envíe para revisión.",
            relevant=DIFFERENCE_RELEVANT,
        ),
        _row("end group"),
        _row("begin group", "evidencia", "4. FOTO Y ENVÍO"),
        _row(
            "image", "foto_acta",
            "Fotografía completa y legible del acta de escrutinio",
            hint="Asegúrese de que se observen claramente los resultados y la identificación de la JRV.",
            required="yes", required_message="Debe adjuntar una fotografía del acta.",
        ),
        _row(
            "text", "observacion_delegado", "Observaciones (opcional)",
            hint="Use este campo solamente si existe alguna novedad en el acta o durante el conteo.",
            appearance="multiline",
        ),
        _row("end group"),
    ]
    rows.append(_row("note", "comprobante_reporte", "Código de tu reporte: ${codigo_reporte}\nGuarda una captura para cualquier revisión. Este código identifica el reporte; comprueba también la confirmación de envío de Kobo."))
    return pd.DataFrame(rows, columns=SURVEY_COLUMNS)


def build_choices(master: pd.DataFrame, key_prints: dict[str, str] | None = None) -> pd.DataFrame:
    active = master.loc[master["activa"]].sort_values(
        ["codigo_recinto", "numero_junta", "sexo_junta"]
    )
    rows = [
        {
            "list_name": JRV_LIST_NAME,
            "name": row.codigo_jrv,
            "label": (
                f"{row.codigo_jrv} — {row.recinto} — Junta {row.numero_junta} — "
                f"{_sex_label(row.sexo_junta)}"
            ),
        }
        for row in active.itertuples(index=False)
    ]
    if key_prints:
        missing = [row["name"] for row in rows if row["name"] not in key_prints]
        if missing:
            raise ValueError("Mesas sin clave de veedor: " + ", ".join(missing))
        for row in rows:
            row["huella"] = key_prints[row["name"]]
        return pd.DataFrame(rows, columns=[*CHOICE_COLUMNS, "huella"])
    return pd.DataFrame(rows, columns=CHOICE_COLUMNS)


def build_settings() -> pd.DataFrame:
    return pd.DataFrame([{
        "form_title": FORM_TITLE,
        "form_id": FORM_ID,
        "instance_name": "${codigo_jrv}",
    }], columns=SETTINGS_COLUMNS)


def validate_xlsform_frames(
    survey: pd.DataFrame,
    choices: pd.DataFrame,
    settings: pd.DataFrame,
    candidates: pd.DataFrame,
    master: pd.DataFrame,
) -> None:
    errors: list[str] = []
    named = survey.loc[survey["name"] != "", "name"]
    if named.duplicated().any():
        errors.append("Existen nombres duplicados en survey")
    invalid_names = [name for name in named if not NAME_PATTERN.fullmatch(str(name))]
    if invalid_names:
        errors.append(f"Nombres internos inválidos: {', '.join(invalid_names)}")

    select_lists = {
        str(value).split(maxsplit=1)[1]
        for value in survey["type"]
        if str(value).startswith("select_one ")
    }
    available_lists = set(choices["list_name"])
    missing_lists = select_lists.difference(available_lists)
    if missing_lists:
        errors.append(f"Listas sin choices: {', '.join(sorted(missing_lists))}")
    if choices.duplicated(["list_name", "name"]).any():
        errors.append("Existen choices duplicadas")
    if (choices[["list_name", "name", "label"]].astype(str) == "").any().any():
        errors.append("Las choices contienen campos vacíos")
    invalid_choice_names = [
        str(name) for name in choices["name"]
        if not NAME_PATTERN.fullmatch(str(name))
    ]
    if invalid_choice_names:
        errors.append(f"Valores de choice inválidos: {', '.join(invalid_choice_names)}")

    group_stack: list[str] = []
    for row in survey.itertuples(index=False):
        if row.type == "begin group":
            group_stack.append(str(row.name))
        elif row.type == "end group":
            if not group_stack:
                errors.append("Existe un end group sin begin group")
            else:
                group_stack.pop()
    if group_stack:
        errors.append(f"Grupos sin cerrar: {', '.join(group_stack)}")

    active_candidates = candidates.loc[candidates["activo"]]
    expected_votes = set(candidate_vote_columns(candidates))
    actual_names = set(named)
    missing_pipeline = GENERAL_PIPELINE_FIELDS.union(expected_votes).difference(actual_names)
    if missing_pipeline:
        errors.append(f"Faltan campos del pipeline: {', '.join(sorted(missing_pipeline))}")
    by_name = {row["name"]: row for row in survey.to_dict("records") if row["name"]}
    receipt = by_name.get("codigo_reporte", {})
    random_part = by_name.get("codigo_aleatorio", {})
    if (receipt.get("type") != "calculate" or receipt.get("calculation") != REPORT_CODE_CALCULATION
            or random_part.get("type") != "calculate" or random_part.get("calculation") != RANDOM_PART_CALCULATION):
        errors.append("El código de reporte debe generarse automáticamente con la JRV y una parte fija")
    if "numero_acta" in actual_names or "numero_control" in actual_names:
        errors.append("El formulario no debe pedir número de acta ni de control: el acta no los trae")
    photo = by_name.get("foto_acta", {})
    if photo.get("type") != "image" or photo.get("required") != "yes":
        errors.append("La fotografía del acta debe ser obligatoria")
    if by_name.get("codigo_jrv", {}).get("required") != "yes":
        errors.append("La selección de mesa debe ser obligatoria")
    if by_name.get("observacion_delegado", {}).get("required") not in ("", None):
        errors.append("El campo observacion_delegado debe ser opcional")
    if "ausentes" in actual_names or "electores" in actual_names:
        errors.append("El formulario simplificado no debe pedir ausentes ni electores")
    actual_vote_rows = survey.loc[survey["name"].isin(expected_votes)]
    if len(actual_vote_rows) != len(active_candidates):
        errors.append("La cantidad de preguntas de candidatos no coincide con el catálogo")

    constrained = expected_votes.union({"votos_blancos", "votos_nulos", "total_sufragantes"})
    for row in survey.loc[survey["name"].isin(constrained)].itertuples(index=False):
        if row.type != "integer" or row.required != "yes" or row.constraint != ". >= 0":
            errors.append(f"Restricción inválida en {row.name}")

    expected_jrv = set(master.loc[master["activa"], "codigo_jrv"])
    actual_jrv = set(choices.loc[choices["list_name"] == JRV_LIST_NAME, "name"])
    if actual_jrv != expected_jrv:
        errors.append("Las choices JRV no coinciden exactamente con las JRV activas")

    total_row = survey.loc[survey["name"] == "total_contabilizado"]
    difference_row = survey.loc[survey["name"] == "diferencia_acta"]
    expected_formula_refs = expected_votes.union({"votos_blancos", "votos_nulos"})
    formula_refs = re.findall(r"\$\{([^}]+)\}", str(total_row.iloc[0]["calculation"])) if not total_row.empty else []
    if set(formula_refs) != expected_formula_refs or len(formula_refs) != len(expected_formula_refs):
        errors.append("La fórmula total_contabilizado debe sumar únicamente los votos de candidatos, blancos y nulos")
    if difference_row.empty or difference_row.iloc[0]["calculation"] != "${total_contabilizado} - ${total_sufragantes}":
        errors.append("La fórmula diferencia_acta es inválida")
    warning = survey.loc[survey["name"] == "advertencia_diferencia"]
    if warning.empty or warning.iloc[0]["relevant"] != DIFFERENCE_RELEVANT:
        errors.append("La advertencia de diferencia no tiene la condición esperada")

    referenced: set[str] = set()
    for column in ("label", "hint", "calculation", "relevant"):
        for value in survey[column]:
            referenced.update(re.findall(r"\$\{([^}]+)\}", str(value)))
    broken_references = referenced.difference(actual_names)
    if broken_references:
        errors.append(f"Referencias rotas: {', '.join(sorted(broken_references))}")

    if settings.iloc[0]["form_title"] != FORM_TITLE or settings.iloc[0]["form_id"] != FORM_ID:
        errors.append("settings no conserva título/form_id estables")
    if errors:
        raise ValueError("XLSForm inválido:\n- " + "\n- ".join(errors))


def _write_sheet(workbook: Workbook, title: str, frame: pd.DataFrame) -> None:
    sheet = workbook.create_sheet(title)
    sheet.append(frame.columns.tolist())
    for values in frame.itertuples(index=False, name=None):
        sheet.append(list(values))
    header_fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
    sheet.freeze_panes = "A2"
    for index, column in enumerate(frame.columns, start=1):
        values = [str(column), *(str(value) for value in frame[column].tolist())]
        sheet.column_dimensions[get_column_letter(index)].width = min(
            max(len(value) for value in values) + 2, 70
        )


def generate_xlsform(
    candidates: pd.DataFrame, master: pd.DataFrame, output_path: str | Path,
    key_prints: dict[str, str] | None = None,
) -> Path:
    survey = build_survey(candidates, mesa_from_key=bool(key_prints))
    choices = build_choices(master, key_prints)
    settings = build_settings()
    validate_xlsform_frames(survey, choices, settings, candidates, master)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_sheet(workbook, "survey", survey)
    _write_sheet(workbook, "choices", choices)
    _write_sheet(workbook, "settings", settings)
    workbook.save(output)
    validate_generated_workbook(output, candidates, master)
    return output


def _worksheet_frame(path: Path, sheet_name: str) -> pd.DataFrame:
    workbook = load_workbook(path, data_only=False, read_only=True)
    sheet = workbook[sheet_name]
    rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    headers = [str(value) for value in rows[0]]
    return pd.DataFrame(rows[1:], columns=headers).fillna("")


def validate_generated_workbook(
    path: str | Path, candidates: pd.DataFrame, master: pd.DataFrame
) -> None:
    source = Path(path)
    workbook = load_workbook(source, data_only=False, read_only=True)
    required_sheets = {"survey", "choices", "settings"}
    if not required_sheets.issubset(workbook.sheetnames):
        workbook.close()
        raise ValueError("El XLSForm no contiene survey, choices y settings")
    workbook.close()
    survey = _worksheet_frame(source, "survey")
    choices = _worksheet_frame(source, "choices")
    settings = _worksheet_frame(source, "settings")
    validate_xlsform_frames(survey, choices, settings, candidates, master)


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera el XLSForm Kobo para actas de Ejemplo")
    parser.add_argument("--config", default="config/election.yaml")
    parser.add_argument("--output", default="forms/acta_alcaldia.xlsx")
    args = parser.parse_args()
    config = load_config(args.config)
    candidates = load_candidates(config.data_path("candidates"))
    master = load_master(config.data_path("jrv"))
    output = Path(args.output)
    if not output.is_absolute():
        output = PROJECT_ROOT / output
    key_prints = None
    if config.kobo.collector_key_field:
        key_prints = key_prints_by_mesa(load_collectors(config.data_path("collectors")),
                                        load_assignments(config.data_path("assignments")))
    generated = generate_xlsform(candidates, master, output, key_prints)
    print(f"XLSForm generated: {generated}")
    print(f"Active candidates: {int(candidates['activo'].sum())}")
    print(f"Active JRV: {int(master['activa'].sum())}")
    print("Validation: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
