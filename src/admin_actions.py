"""Reviewed administrative changes with immutable audit events and reversible decisions."""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

import pandas as pd

from src.config import validate_configuration
from src.data_loader import MASTER_COLUMNS, MAX_SAFE_INTEGER, candidate_vote_columns


CORRECTION_STALE_ERROR = "El envío original cambió después de la corrección administrativa; revise y guarde el acta otra vez."
ACTA_TEXT_FIELDS = ("numero_acta", "numero_control", "observacion_delegado")


def master_records(frame):
    return json.loads(frame.to_json(orient="records"))


def effective_master(original, state):
    records = state.get("master")
    return original.copy() if records is None else validate_master(pd.DataFrame(records))


def validate_master(frame):
    result = frame.copy()
    missing = MASTER_COLUMNS.difference(result.columns)
    if missing:
        raise ValueError("Faltan columnas de JRV: " + ", ".join(sorted(missing)))
    for column in MASTER_COLUMNS.difference({"activa"}):
        result[column] = result[column].fillna("").astype(str).str.strip()
    for column in ["codigo_jrv", "codigo_recinto", "sexo_junta"]:
        result[column] = result[column].str.upper()
    if not result.activa.map(lambda value: isinstance(value, bool)).all():
        raise ValueError("Activa debe ser verdadero o falso.")
    if not result.sexo_junta.isin(["M", "F"]).all():
        raise ValueError("El sexo de la JRV debe ser M o F.")
    for column in ["codigo_jrv", "codigo_recinto", "recinto", "numero_junta"]:
        if result[column].eq("").any():
            raise ValueError(f"{column} no puede estar vacío.")
    numbers = pd.to_numeric(result.numero_junta, errors="coerce")
    if numbers.isna().any() or (numbers <= 0).any() or (numbers > MAX_SAFE_INTEGER).any() or (numbers % 1 != 0).any():
        raise ValueError("El número de junta debe ser un entero positivo.")
    if result.codigo_jrv.duplicated().any() or pd.DataFrame({"numero": numbers, "sexo": result.sexo_junta}).duplicated().any():
        raise ValueError("La JRV o su número y sexo están repetidos.")
    result["numero_junta"] = numbers.astype(int).map(lambda n: f"{n:03d}")
    if "electores" in result:
        values = pd.to_numeric(result.electores, errors="coerce")
        if values.isna().any() or (values <= 0).any() or (values > MAX_SAFE_INTEGER).any() or (values % 1 != 0).any():
            raise ValueError("Los electores de cada JRV deben ser enteros positivos.")
        result["electores"] = values.astype(int)
    for column in ["direccion", "nota_padron"]:
        if column not in result:
            result[column] = ""
        result[column] = result[column].fillna("").astype(str).str.strip()
    if not result.activa.any():
        raise ValueError("Debe existir al menos una JRV activa.")
    return result.reset_index(drop=True)


def totals(master):
    active = master.loc[master.activa]
    return {"electores": int(active.electores.sum()) if "electores" in active else 0,
            "hombres": int(active.loc[active.sexo_junta == "M", "electores"].sum()) if "electores" in active else 0,
            "mujeres": int(active.loc[active.sexo_junta == "F", "electores"].sum()) if "electores" in active else 0,
            "juntas": len(active), "juntas_hombres": int((active.sexo_junta == "M").sum()),
            "juntas_mujeres": int((active.sexo_junta == "F").sum())}


def event(state, *, kind, target, before, after, actor, reason):
    if not str(reason).strip():
        raise ValueError("Escriba el motivo del cambio.")
    result = copy.deepcopy(state)
    result.setdefault("history", []).append({
        "id": str(uuid4()), "at": datetime.now(timezone.utc).isoformat(),
        "actor": str(actor), "kind": kind, "target": target,
        "reason": reason.strip(), "before": copy.deepcopy(before), "after": copy.deepcopy(after),
    })
    return result


def change_master(state, original, proposed, config, candidates, collectors, assignments, *, actor, reason):
    before = effective_master(original, state)
    proposed = validate_master(proposed)
    removed = set(before.codigo_jrv).difference(proposed.codigo_jrv)
    if removed:
        raise ValueError("No elimine JRV: desactívelas para conservar su historial.")
    validate_configuration(config, candidates, proposed, collectors, assignments)
    before_records, after_records = master_records(before), master_records(proposed)
    if before_records == after_records:
        raise ValueError("No hay cambios en el padrón.")
    result = event(state, kind="PADRON", target="padron", before=before_records, after=after_records, actor=actor, reason=reason)
    result["master"] = after_records
    return result


def submission_fingerprint(record, *, legacy=False):
    fields = ["codigo_jrv", "numero_acta", "numero_control", "votos_blancos", "votos_nulos", "total_sufragantes", "foto_acta", "usuario_recolector"]
    fields += sorted(key for key in record.keys() if key.startswith("votos_candidato_"))
    # Ignore an absent optional field so existing report decisions remain valid.
    if not legacy and pd.notna(record.get("ausentes")) and str(record.get("ausentes", "")).strip():
        fields.append("ausentes")
    values = {}
    for key in fields:
        value = record.get(key, "")
        if not legacy and (key.startswith("votos_") or key in {"total_sufragantes", "ausentes"}):
            try:
                number = float(value)
                value = str(int(number)) if number.is_integer() else str(value)
            except (ValueError, TypeError, OverflowError):
                pass
        values[key] = str(value)
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def acta_fields(candidates):
    return [*candidate_vote_columns(candidates), "votos_blancos", "votos_nulos", "total_sufragantes", "ausentes"]


def correct_acta(state, original, pipeline, candidates, config, collectors, assignments,
                 selected_key, values, electores, *, actor, reason, text_values=None, accept_difference=False):
    records = pipeline.submissions.loc[pipeline.submissions.submission_key == selected_key]
    if len(records) != 1 or bool(records.iloc[0].rechazada_seguridad) or not bool(records.iloc[0].en_catalogo) or not bool(records.iloc[0].jrv_activa):
        raise ValueError("El acta no existe o está rechazada por autorización. No puede corregirse desde aquí.")
    row = records.iloc[0]
    previous_text = state.get("corrections", {}).get(selected_key, {}).get("values", {})
    if text_values is None and any(field in previous_text for field in ACTA_TEXT_FIELDS):
        text_values = {field: str(row.get(field, "") or "") for field in ACTA_TEXT_FIELDS}
    fields = acta_fields(candidates)
    if set(values) != set(fields):
        raise ValueError("Complete los votos de todos los candidatos, blancos, nulos, sufragantes y ausentes.")
    clean = {}
    if not config.validation.check_reference_register:
        # Preserve reference data in storage without requiring or validating it.
        electores = None
    for field, value in {**values, "electores": electores}.items():
        if not config.validation.check_reference_register and field in {"ausentes", "electores"}:
            continue
        if field == "ausentes" and value is None:
            clean[field] = None
            continue
        try:
            number = float(value)
            if isinstance(value, bool) or not number.is_integer() or number > MAX_SAFE_INTEGER or number < (1 if field == "electores" else 0):
                raise ValueError
            clean[field] = int(number)
        except (ValueError, TypeError, OverflowError):
            raise ValueError("Las cifras del acta deben ser enteros no negativos y los electores mayores que cero.") from None
    electorate = clean.pop("electores", None)
    if text_values is not None:
        if set(text_values) != set(ACTA_TEXT_FIELDS) or not all(isinstance(value, str) for value in text_values.values()):
            raise ValueError("Los datos de identificación y observaciones del acta son inválidos.")
        fields = [*fields, *ACTA_TEXT_FIELDS]
        clean.update({field: value.strip() for field, value in text_values.items()})
    code = row.codigo_jrv
    master = effective_master(original, state)
    previous_electorate = int(master.loc[master.codigo_jrv == code, "electores"].iloc[0]) if "electores" in master else None
    # Do not manufacture a register for other JRV when the catalog has no electorate.
    if previous_electorate is None and config.validation.check_reference_register:
        raise ValueError("Configure los electores de las JRV en el padrón antes de corregir el acta.")
    if not config.validation.check_reference_register:
        electorate = previous_electorate
    if electorate is not None:
        master.loc[master.codigo_jrv == code, "electores"] = electorate
    validate_configuration(config, candidates, master, collectors, assignments)
    if not config.validation.check_reference_register:
        fields = [field for field in fields if field != "ausentes"]
    previous_values = json.loads(pd.DataFrame([row]).reindex(columns=fields).to_json(orient="records"))[0]
    old_correction = state.get("corrections", {}).get(selected_key)
    source = pipeline.source_submissions
    source_row = source.loc[source.submission_id.astype(str).str.strip() == str(row.submission_id).strip()]
    original_values = json.loads(source_row.reindex(columns=fields).to_json(orient="records"))[0]
    correction = {"codigo_jrv": code, "source_fingerprint": row.source_fingerprint,
                  "source_values": original_values, "values": clean}
    if accept_difference:
        # The printed acta itself has this difference: keep counting it, without alert.
        counted = sum(value for field, value in clean.items() if field.startswith("votos_"))
        correction["diferencia_aceptada"] = counted - clean["total_sufragantes"]
        if not correction["diferencia_aceptada"]:
            raise ValueError("Las cifras ya cuadran; no hay diferencia que aceptar.")
    if text_values is not None:
        correction["source_text"] = {field: str(source_row.iloc[0][field]) if pd.notna(source_row.iloc[0][field]) else "" for field in ACTA_TEXT_FIELDS}
    same_acceptance = (old_correction or {}).get("diferencia_aceptada") == correction.get("diferencia_aceptada")
    if previous_values == clean and previous_electorate == electorate and not row.correccion_desactualizada and same_acceptance:
        raise ValueError("No hay cambios en el acta.")
    previous_decision = state.get("decisions", {}).get(code)
    decision = copy.deepcopy(previous_decision)
    if decision:
        fingerprint = submission_fingerprint({**row.to_dict(), **clean})
        decision.setdefault("known", {})[selected_key] = fingerprint
        if decision.get("selected") == selected_key:
            decision["selected_fingerprint"] = fingerprint
    before = {"correction": old_correction, "electores": previous_electorate,
              "decision": previous_decision, "values": previous_values}
    after = {"correction": correction, "electores": electorate, "decision": decision, "values": clean}
    result = event(state, kind="ACTA", target=selected_key, before=before, after=after, actor=actor, reason=reason)
    result["history"][-1]["codigo_jrv"] = code
    result["history"][-1]["codigo_reporte"] = row.codigo_reporte
    result.setdefault("corrections", {})[selected_key] = correction
    if electorate != previous_electorate:
        result["master"] = master_records(master)
    if decision is not None:
        result.setdefault("decisions", {})[code] = decision
    return result


def choose_submission(state, submissions, code, selected_key, *, actor, reason):
    records = submissions.loc[(submissions.codigo_jrv == code) & ~submissions.rechazada_seguridad]
    selected = records.loc[records.submission_key == selected_key]
    if len(selected) != 1:
        raise ValueError("El envío seleccionado no pertenece a esta JRV o fue rechazado.")
    if not bool(selected.iloc[0].numeros_contabilizables):
        raise ValueError("El envío contiene cifras inválidas u otros errores que impiden contabilizarlo.")
    selection = {"selected": selected_key, "known": {row.submission_key: row.content_fingerprint for row in records.itertuples()}, "selected_fingerprint": selected.iloc[0].content_fingerprint}
    previous = state.get("decisions", {}).get(code)
    result = event(state, kind="SELECCION", target=code, before=previous, after=selection, actor=actor, reason=reason)
    result.setdefault("decisions", {})[code] = selection
    return result


def _event_fields(item):
    """Fields written by an event, including events made before this metadata existed."""
    before, after = item["before"], item["after"]
    if item["kind"] == "PADRON" or (item["kind"] == "REVERSION" and item["target"] == "padron"):
        old = {row["codigo_jrv"]: row for row in before or []}
        new = {row["codigo_jrv"]: row for row in after or []}
        return {
            ("padron", code, field)
            for code in old.keys() | new.keys()
            for field in old.get(code, {}).keys() | new.get(code, {}).keys()
            if old.get(code, {}).get(field) != new.get(code, {}).get(field)
        }
    if item["kind"] == "ACTA" or (isinstance(before, dict) and "correction" in before and "values" in before):
        fields = set()
        if before["correction"] != after["correction"]:
            fields.add(("acta", item["target"]))
        if before["electores"] != after["electores"]:
            fields.add(("padron", item["codigo_jrv"], "electores"))
        if before["decision"] != after["decision"]:
            fields.add(("decision", item["codigo_jrv"]))
        return fields
    return {("decision", item["target"])} if before != after else set()


def undo_event(state, event_id, *, actor, reason):
    original = next((item for item in state.get("history", []) if item["id"] == event_id), None)
    if original is None or original["kind"] == "REVERSION":
        raise ValueError("No se puede revertir ese evento.")
    position = next(index for index, item in enumerate(state["history"]) if item["id"] == event_id)
    fields = _event_fields(original)
    if any(fields.intersection(_event_fields(item)) for item in state["history"][position + 1:]):
        raise ValueError("Hay cambios posteriores sobre este elemento. Revise el historial antes de revertir.")
    if original["kind"] == "ACTA":
        code, key = original["codigo_jrv"], original["target"]
        after, before = original["after"], original["before"]
        current_master = state.get("master")
        current_jrv = next((row for row in current_master or [] if row["codigo_jrv"] == code), None)
        # An unchanged electorate may still be inherited from the base catalog.
        electorate_changed = after["electores"] != before["electores"]
        if (state.get("corrections", {}).get(key) != after["correction"]
                or state.get("decisions", {}).get(code) != after["decision"]
                or (current_jrv is not None and current_jrv.get("electores") != after["electores"])
                or (electorate_changed and current_jrv is None)):
            raise ValueError("Hay cambios posteriores sobre este elemento. Revise el historial antes de revertir.")
        result = event(state, kind="REVERSION", target=key, before=after, after=before, actor=actor, reason=reason)
        result["history"][-1]["codigo_jrv"] = code
        if before["correction"] is None:
            result.setdefault("corrections", {}).pop(key, None)
        else:
            result.setdefault("corrections", {})[key] = copy.deepcopy(before["correction"])
        if before["decision"] is None:
            result.setdefault("decisions", {}).pop(code, None)
        else:
            result.setdefault("decisions", {})[code] = copy.deepcopy(before["decision"])
        if electorate_changed:
            for row in result["master"]:
                if row["codigo_jrv"] == code:
                    row["electores"] = before["electores"]
        return result
    if original["kind"] == "PADRON":
        current = state.get("master")
    else:
        current = state.get("decisions", {}).get(original["target"])
    if current != original["after"]:
        raise ValueError("Hay cambios posteriores sobre este elemento. Revise el historial antes de revertir.")
    result = event(state, kind="REVERSION", target=original["target"], before=current, after=original["before"], actor=actor, reason=reason)
    if original["kind"] == "PADRON":
        result["master"] = copy.deepcopy(original["before"])
    elif original["before"] is None:
        result["decisions"].pop(original["target"], None)
    else:
        result["decisions"][original["target"]] = copy.deepcopy(original["before"])
    return result


def alert_snapshot(pipeline):
    alerts = []
    for row in pipeline.submissions.to_dict("records"):
        if row["estado"] == "DESCARTADA":
            continue
        for incident in row.get("numeric_incidents", []):
            alerts.append({"id": row["submission_key"] + ":" + incident["tipo"], "codigo_reporte": row["codigo_reporte"],
                           "codigo_jrv": row["codigo_jrv"], "motivo": incident["mensaje"]})
        numeric_messages = {incident["mensaje"] for incident in row.get("numeric_incidents", [])}
        for message in row.get("validation_errors", []):
            if message in numeric_messages or message == CORRECTION_STALE_ERROR:
                continue
            error_id = hashlib.sha256(message.encode()).hexdigest()[:16]
            alerts.append({"id": row["submission_key"] + ":VALIDACION:" + error_id, "codigo_reporte": row["codigo_reporte"],
                           "codigo_jrv": row["codigo_jrv"], "motivo": message})
        if row.get("correccion_desactualizada", False):
            alerts.append({"id": row["submission_key"] + ":CORRECCION_DESACTUALIZADA", "codigo_reporte": row["codigo_reporte"],
                           "codigo_jrv": row["codigo_jrv"], "motivo": "El envío original cambió después de la corrección administrativa"})
    for row in pipeline.juntas.loc[pipeline.juntas.conflicto_duplicado].itertuples():
        alerts.append({"id": "duplicado:" + row.codigo_jrv, "codigo_reporte": row.codigo_reporte,
                       "codigo_jrv": row.codigo_jrv, "motivo": "Varios envíos pendientes de resolución"})
    return alerts


def attach_effects(state, before, after):
    if not state.get("history"):
        return
    previous, current = alert_snapshot(before), alert_snapshot(after)
    current_ids = {item["id"] for item in current}
    state["history"][-1]["effects"] = {"alerts_before": previous, "alerts_after": current,
        "resolved": [item for item in previous if item["id"] not in current_ids]}
