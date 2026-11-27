"""Pure, configurable validation rules for normalized submissions."""

from collections.abc import Mapping

import pandas as pd

from src.assignments import AssignmentContext
from src.config import ValidationSettings
from src.incidents import numeric_incidents
from src.data_loader import MAX_SAFE_INTEGER


FIELD_LABELS = {
    "votos_blancos": "Votos blancos",
    "votos_nulos": "Votos nulos",
    "total_sufragantes": "Total de sufragantes",
}

MISSING_JRV_ERROR = "Código de JRV obligatorio"
UNKNOWN_JRV_ERROR = "Código de JRV inexistente en el catálogo maestro"
INACTIVE_JRV_ERROR = "La JRV está inactiva en el catálogo maestro"
UNKNOWN_COLLECTOR_ERROR = "Recolector desconocido"
INACTIVE_COLLECTOR_ERROR = "Recolector inactivo"
UNAUTHORIZED_COLLECTOR_ERROR = "Recolector no autorizado para esta JRV"
SECURITY_VALIDATION_ERRORS = frozenset({
    MISSING_JRV_ERROR,
    UNKNOWN_JRV_ERROR,
    INACTIVE_JRV_ERROR,
    UNKNOWN_COLLECTOR_ERROR,
    INACTIVE_COLLECTOR_ERROR,
    UNAUTHORIZED_COLLECTOR_ERROR,
})


def has_security_error(errors: list[str]) -> bool:
    """Return whether a submission must be isolated from the JRV lifecycle."""
    return any(error in SECURITY_VALIDATION_ERRORS for error in errors)


def _numeric_error(value: object, reject_negative: bool) -> str | None:
    if pd.isna(value) or isinstance(value, bool):
        return "debe ser un número entero"
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return "debe ser un número entero"
    if not numeric.is_integer():
        return "debe ser un número entero"
    if abs(numeric) > MAX_SAFE_INTEGER:
        return "está fuera del rango numérico admitido"
    if reject_negative and numeric < 0:
        return "debe ser un número entero mayor o igual a cero"
    return None


def validate_submission(
    submission: Mapping[str, object],
    master_by_code: Mapping[str, Mapping[str, object]],
    settings: ValidationSettings,
    assignment_context: AssignmentContext | None = None,
) -> list[str]:
    """Return all enabled validation failures; never mutate the submission."""
    errors: list[str] = []
    raw_code = submission.get("codigo_jrv", "")
    code = "" if pd.isna(raw_code) else str(raw_code).strip().upper()
    master_record = master_by_code.get(code)
    if not code:
        errors.append(MISSING_JRV_ERROR)
    elif master_record is None and settings.reject_unknown_jrv:
        errors.append(UNKNOWN_JRV_ERROR)
    elif master_record is not None and not bool(master_record.get("activa", False)):
        errors.append(INACTIVE_JRV_ERROR)

    candidate_votes = submission.get("candidate_votes", {})
    if not isinstance(candidate_votes, Mapping):
        errors.append("Estructura de votos por candidato inválida")
        candidate_votes = {}
    for candidate_id, value in candidate_votes.items():
        error = _numeric_error(value, settings.reject_negative_votes)
        if error:
            errors.append(f"Votos de {candidate_id} {error}")
    for field in ["votos_blancos", "votos_nulos", "total_sufragantes"]:
        error = _numeric_error(submission.get(field), settings.reject_negative_votes)
        if error:
            errors.append(f"{FIELD_LABELS[field]} {error}")
    absent = submission.get("ausentes")
    if settings.check_reference_register and (pd.notna(absent) or submission.get("ausentes_reportados", False)):
        error = _numeric_error(absent, True)
        if error:
            errors.append(f"Ausentes {error}")

    if settings.require_photo:
        photo = submission.get("foto_acta", "")
        if pd.isna(photo) or not str(photo).strip():
            errors.append("Fotografía del acta ausente")
        elif "photo_available" in submission:
            available = submission["photo_available"]
            if pd.isna(available) or not bool(available):
                errors.append("Fotografía del acta sin adjunto disponible")

    if settings.validate_totals:
        errors.extend(incident["mensaje"] for incident in numeric_incidents(submission, master_record if settings.check_reference_register else None))

    if settings.check_collector_assignment:
        username = str(submission.get("usuario_recolector", "") or "").strip()
        collector = (
            assignment_context.collector_for_username(username)
            if assignment_context is not None
            else None
        )
        if collector is None:
            errors.append(UNKNOWN_COLLECTOR_ERROR)
        elif not bool(collector.get("activo", False)):
            errors.append(INACTIVE_COLLECTOR_ERROR)
        elif assignment_context is None or not assignment_context.is_authorized(
            str(collector["collector_id"]), code
        ):
            errors.append(UNAUTHORIZED_COLLECTOR_ERROR)
    return errors
