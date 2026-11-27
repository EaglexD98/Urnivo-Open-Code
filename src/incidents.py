"""Numeric inconsistencies against signatures and the JRV reference register."""

import pandas as pd


INCIDENT_COLUMNS = [
    "submission_id", "numero_acta", "numero_control", "incluida_en_conteo", "codigo_jrv", "tipo", "reportado", "referencia", "diferencia",
    "padron_provisional", "mensaje", "estado", "usuario_recolector", "fecha_envio", "hora_envio",
]


def _integer(value):
    if value is None or pd.isna(value) or isinstance(value, bool):
        return None
    try:
        number = float(value)
        return int(number) if number.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None


def numeric_incidents(submission, master_record=None):
    """Return factual differences; any nonzero discrepancy needs review."""
    incidents = []
    counted = _integer(submission.get("total_contabilizado"))
    signed = _integer(submission.get("total_sufragantes"))
    absent = _integer(submission.get("ausentes"))
    master = master_record or {}
    limit = _integer(master.get("electores"))
    note = master.get("nota_padron", "")
    note = "" if pd.isna(note) else str(note).strip()

    def add(kind, reported, reference, message, provisional=False):
        incidents.append({
            "tipo": kind, "reportado": reported, "referencia": reference,
            "diferencia": reported - reference, "padron_provisional": provisional,
            "mensaje": message,
        })

    if counted is not None and signed is not None and counted != signed:
        add(
            "VOTOS_NO_COINCIDEN_CON_FIRMAS", counted, signed,
            "Diferencia entre total contabilizado y total de sufragantes: "
            f"{counted} votos frente a {signed} firmas/huellas; diferencia {counted - signed:+d}.",
        )
    if limit is not None and limit > 0:
        if signed is not None and absent is not None and signed + absent != limit:
            add(
                "SUFRAGANTES_Y_AUSENTES_NO_COINCIDEN_CON_PADRON", signed + absent, limit,
                f"Sufragantes ({signed}) más ausentes ({absent}): {signed + absent}; "
                f"electores: {limit}; diferencia {signed + absent - limit:+d}.",
                bool(note),
            )
        for kind, value, label in [
            ("VOTOS_SUPERAN_PADRON", counted, "Votos contabilizados"),
            ("SUFRAGANTES_SUPERAN_PADRON", signed, "Sufragantes reportados"),
        ]:
            if value is not None and value > limit:
                message = f"{label}: {value}; electores de referencia: {limit}; exceso de {value - limit}."
                if note:
                    message += f" Padrón provisional: {note}"
                add(kind, value, limit, message, bool(note))
    return incidents


def numeric_incident_report(submissions):
    rows = []
    for record in submissions.to_dict("records"):
        if record.get("estado") == "DESCARTADA":
            continue
        for incident in record.get("numeric_incidents", []):
            rows.append({
                **{key: record.get(key, "") for key in INCIDENT_COLUMNS}, **incident,
            })
    result = pd.DataFrame(rows, columns=INCIDENT_COLUMNS)
    if not result.empty:
        result = result.sort_values(["fecha_envio", "hora_envio"], ascending=False, kind="stable")
    return result
