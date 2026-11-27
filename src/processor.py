"""Source-independent normalization, validation and JRV classification pipeline."""

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from src.assignments import build_assignment_context
from src.admin_actions import ACTA_TEXT_FIELDS, CORRECTION_STALE_ERROR, acta_fields, submission_fingerprint
from src.submission_identity import identify_submissions
from src.config import ValidationSettings
from src.data_loader import candidate_vote_columns
from src.incidents import numeric_incidents
from src.validators import _numeric_error, has_security_error, validate_submission


PENDING_REASON = "Sin submission recibido"
DUPLICATE_REASON = "Múltiples submissions para el mismo código de JRV"


@dataclass(frozen=True)
class PipelineResult:
    submissions: pd.DataFrame
    juntas: pd.DataFrame
    nonexistent_submissions: pd.DataFrame
    rejected_submissions: pd.DataFrame
    source_submissions: pd.DataFrame


def _join_unique(values: pd.Series) -> str:
    clean = [str(value) for value in values if str(value).strip()]
    return " | ".join(dict.fromkeys(clean))


def _complete_sum(values: Iterable[object]) -> object:
    items = list(values)
    if any(pd.isna(value) for value in items):
        return pd.NA
    return sum(items)


def _empty_collectors() -> pd.DataFrame:
    return pd.DataFrame(columns=["collector_id", "nombre", "usuario", "activo"])


def _empty_assignments() -> pd.DataFrame:
    return pd.DataFrame(columns=["collector_id", "tipo", "objeto_id"])


def process_submissions(
    master: pd.DataFrame,
    raw_submissions: pd.DataFrame,
    candidates: pd.DataFrame,
    *,
    validation_settings: ValidationSettings | None = None,
    collectors: pd.DataFrame | None = None,
    assignments: pd.DataFrame | None = None,
    decisions: dict | None = None,
    corrections: dict | None = None,
    source_namespace: str = "csv",
) -> PipelineResult:
    """Normalize, derive, validate and classify without knowing the data source."""
    settings = validation_settings or ValidationSettings()
    collectors = _empty_collectors() if collectors is None else collectors
    assignments = _empty_assignments() if assignments is None else assignments
    assignment_context = build_assignment_context(master, collectors, assignments)
    submissions = identify_submissions(raw_submissions, source_namespace)
    for field in ACTA_TEXT_FIELDS:
        submissions[field] = submissions[field].fillna("").astype(str)
    submissions["source_fingerprint"] = [submission_fingerprint(row) for row in submissions.to_dict("records")]
    decisions = decisions or {}
    active_candidates = candidates.loc[candidates["activo"]].sort_values("orden")
    vote_columns = candidate_vote_columns(candidates)
    numeric_columns = [*vote_columns, "votos_blancos", "votos_nulos", "total_sufragantes"]
    if "ausentes" not in submissions:
        submissions["ausentes"] = float("nan")
    submissions["ausentes_reportados"] = submissions.ausentes.notna() & submissions.ausentes.astype(str).str.strip().ne("")
    submissions["ausentes"] = pd.to_numeric(submissions["ausentes"], errors="coerce")
    for column in numeric_columns:
        submissions[column] = pd.to_numeric(submissions[column], errors="coerce")
    submissions["corregida"] = False
    submissions["correccion_desactualizada"] = False
    submissions["diferencia_aceptada"] = None
    for index, row in submissions.iterrows():
        correction = (corrections or {}).get(row.submission_key)
        if not correction:
            continue
        stale = correction.get("source_fingerprint") != row.source_fingerprint or correction.get("codigo_jrv") != row.codigo_jrv
        if correction.get("source_text") is not None:
            stale = stale or correction["source_text"] != {field: str(row.get(field, "") or "") for field in ACTA_TEXT_FIELDS}
        submissions.at[index, "correccion_desactualizada"] = stale
        if not stale:
            for field in [*acta_fields(candidates), *ACTA_TEXT_FIELDS]:
                if field in correction.get("values", {}):
                    submissions.at[index, field] = correction["values"][field]
            submissions.at[index, "corregida"] = True
            submissions.at[index, "diferencia_aceptada"] = correction.get("diferencia_aceptada")
            submissions.at[index, "ausentes_reportados"] = pd.notna(correction["values"].get("ausentes")) if "ausentes" in correction.get("values", {}) else row.ausentes_reportados

    candidate_definitions = list(
        active_candidates[["candidate_id", "campo_votos"]].itertuples(index=False, name=None)
    )
    submissions["candidate_votes"] = submissions.apply(
        lambda row: {
            candidate_id: row[field] for candidate_id, field in candidate_definitions
        },
        axis=1,
    )
    submissions["votos_validos"] = submissions["candidate_votes"].map(
        lambda votes: _complete_sum(votes.values())
    )
    submissions["total_contabilizado"] = submissions.apply(
        lambda row: _complete_sum(
            [row["votos_validos"], row["votos_blancos"], row["votos_nulos"]]
        ),
        axis=1,
    )
    submissions["diferencia"] = submissions.apply(
        lambda row: pd.NA
        if pd.isna(row["total_contabilizado"]) or pd.isna(row["total_sufragantes"])
        else row["total_contabilizado"] - row["total_sufragantes"],
        axis=1,
    )
    submissions["estado"] = "RECIBIDA"

    master_records = {
        str(row["codigo_jrv"]): row.to_dict() for _, row in master.iterrows()
    }
    submissions["en_catalogo"] = submissions["codigo_jrv"].isin(master_records).astype(bool)
    submissions["jrv_activa"] = submissions["codigo_jrv"].map(
        lambda code: bool(master_records.get(code, {}).get("activa", False))
    ).astype(bool)
    submissions["numeric_incidents"] = [
        numeric_incidents(row, master_records.get(row["codigo_jrv"]) if settings.check_reference_register else None)
        if settings.validate_totals else []
        for _, row in submissions.iterrows()
    ]
    submissions["validation_errors"] = [
        validate_submission(row, master_records, settings, assignment_context)
        for _, row in submissions.iterrows()
    ]
    # An administrator confirmed this exact votes-vs-voters difference on the photo.
    for index, row in submissions.iterrows():
        accepted = row["diferencia_aceptada"]
        if accepted is None or pd.isna(accepted):
            continue
        dropped = {incident["mensaje"] for incident in row["numeric_incidents"]
                   if incident["tipo"] == "VOTOS_NO_COINCIDEN_CON_FIRMAS" and incident["diferencia"] == accepted}
        if dropped:
            submissions.at[index, "numeric_incidents"] = [item for item in row["numeric_incidents"] if item["mensaje"] not in dropped]
            submissions.at[index, "validation_errors"] = [item for item in row["validation_errors"] if item not in dropped]
    for index in submissions.index[submissions.correccion_desactualizada]:
        submissions.at[index, "validation_errors"] = [*submissions.at[index, "validation_errors"],
            CORRECTION_STALE_ERROR]
    submissions["rechazada_seguridad"] = submissions["validation_errors"].map(
        has_security_error
    ).astype(bool)

    submissions["numeros_contabilizables"] = [
        not row["rechazada_seguridad"]
        and bool(row["en_catalogo"]) and bool(row["jrv_activa"])
        and all(error in {incident["mensaje"] for incident in row["numeric_incidents"]}
                for error in row["validation_errors"])
        and all(_numeric_error(row[column], True) is None for column in numeric_columns)
        for _, row in submissions.iterrows()
    ]
    submissions["content_fingerprint"] = [submission_fingerprint(row) for row in submissions.to_dict("records")]
    submissions["incluida_en_conteo"] = False
    submissions["seleccionada"] = False
    submissions["conflicto_duplicado"] = False
    submissions["decision_desactualizada"] = False
    for index, row in submissions.iterrows():
        submissions.at[index, "estado"] = (
            "RECHAZADA" if row["rechazada_seguridad"] else
            "OBSERVADA" if row["validation_errors"] else "VALIDADA"
        )

    trusted = submissions.loc[~submissions["rechazada_seguridad"] & submissions["en_catalogo"] & submissions["jrv_activa"]]
    def matches_fingerprint(row, expected):
        return expected == row.content_fingerprint or (
            not row.corregida and pd.isna(row.ausentes)
            and expected == submission_fingerprint(row._asdict() if hasattr(row, "_asdict") else row, legacy=True)
        )
    chosen_by_code = {}
    for code, records in trusted.groupby("codigo_jrv", sort=False):
        decision = decisions.get(code, {})
        selected = records.loc[records["submission_key"] == decision.get("selected")]
        stale = bool(decision) and (len(selected) != 1 or not matches_fingerprint(selected.iloc[0], decision.get("selected_fingerprint")))
        # A selection with changed/missing source data must be reviewed again.
        chosen_index = selected.index[0] if len(selected) == 1 else records.index[0]
        chosen_by_code[code] = chosen_index
        known = decision.get("known", {})
        unresolved = stale or (len(records) > 1 and (not decision or any(not matches_fingerprint(row, known.get(row.submission_key)) for row in records.itertuples())))
        for index, row in records.iterrows():
            submissions.at[index, "conflicto_duplicado"] = unresolved
            submissions.at[index, "decision_desactualizada"] = stale
            if index == chosen_index:
                submissions.at[index, "seleccionada"] = True
                # A changed selected source is held for explicit re-approval.
                submissions.at[index, "incluida_en_conteo"] = bool(row["numeros_contabilizables"]) and not stale
                continue
            discarded = bool(decision) and matches_fingerprint(row, known.get(row["submission_key"]))
            submissions.at[index, "estado"] = "DESCARTADA" if discarded else "DUPLICADA"
            if not discarded:
                submissions.at[index, "validation_errors"] = [*row["validation_errors"], DUPLICATE_REASON]
    submissions["motivos_validacion"] = submissions["validation_errors"].map(
        lambda errors: "; ".join(errors) if errors else "Sin observaciones"
    )
    for index, row in submissions.iterrows():
        notes = list(row["validation_errors"])
        accepted = row["diferencia_aceptada"]
        if accepted is not None and pd.notna(accepted) and row["diferencia"] == accepted:
            notes.append(f"Diferencia de {int(accepted):+d} confirmada en el acta por administración")
        if row["decision_desactualizada"]:
            notes.append("La selección revisada cambió o falta en la fuente; requiere nueva aprobación")
        elif row["conflicto_duplicado"] and row["seleccionada"]:
            notes.append("Conflicto de envíos pendiente: se conserva este envío en el conteo si es contabilizable")
        submissions.at[index, "motivos_validacion"] = "; ".join(notes) if notes else "Sin observaciones"
    catalog_rows = []
    for _, master_row in master.loc[master["activa"]].iterrows():
        base = master_row.to_dict()
        code = master_row["codigo_jrv"]
        records = trusted.loc[trusted["codigo_jrv"] == code]
        base.update({"incluida_en_conteo": False, "conflicto_duplicado": False,
                     "decision_desactualizada": False, "cantidad_envios": len(records)})
        if records.empty:
            base.update({
                "estado": "PENDIENTE", "submission_ids": "", "codigo_reporte": "",
                "usuario_recolector": "", "fecha_envio": "", "hora_envio": "",
                "numero_acta": "", "numero_control": "", "votos_validos": pd.NA,
                "votos_blancos": pd.NA, "votos_nulos": pd.NA,
                "total_contabilizado": pd.NA, "total_sufragantes": pd.NA,
                "diferencia": pd.NA, "validation_errors": [PENDING_REASON],
                "motivos_validacion": PENDING_REASON,
            })
        else:
            record = submissions.loc[chosen_by_code[code]]
            for field in ["estado", "incluida_en_conteo", "conflicto_duplicado", "decision_desactualizada",
                          "codigo_reporte", "usuario_recolector", "fecha_envio", "hora_envio",
                          "numero_acta", "numero_control", "votos_validos", "votos_blancos",
                          "votos_nulos", "total_contabilizado", "total_sufragantes", "diferencia",
                          "validation_errors", "motivos_validacion"]:
                base[field] = record[field]
            base["submission_ids"] = _join_unique(records["submission_id"])
        catalog_rows.append(base)
    juntas = pd.DataFrame(catalog_rows).sort_values(
        ["codigo_recinto", "numero_junta", "sexo_junta"]
    ).reset_index(drop=True)
    nonexistent = submissions.loc[~submissions["en_catalogo"]].copy()
    rejected = submissions.loc[submissions["estado"] == "RECHAZADA"].copy()
    return PipelineResult(
        submissions=submissions,
        juntas=juntas,
        nonexistent_submissions=nonexistent,
        rejected_submissions=rejected,
        source_submissions=raw_submissions.copy(deep=True),
    )
