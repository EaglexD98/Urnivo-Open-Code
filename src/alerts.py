"""Operational collection metrics and alerts derived from catalogs and submissions."""

import pandas as pd

from src.assignments import assignment_scopes, build_assignment_context
from src.incidents import numeric_incident_report


ALERT_COLUMNS = ["tipo", "collector_id", "usuario", "codigo_jrv", "mensaje"]


def _last_submission(records: pd.DataFrame) -> str:
    if records.empty:
        return ""
    timestamps = pd.to_datetime(
        records["fecha_envio"].astype(str) + " " + records["hora_envio"].astype(str),
        errors="coerce",
    )
    if timestamps.isna().all():
        return ""
    return timestamps.max().isoformat(sep=" ")


def collection_audit(
    collectors: pd.DataFrame,
    assignments: pd.DataFrame,
    submissions: pd.DataFrame,
) -> pd.DataFrame:
    """Summarize what each configured collector actually submitted."""
    rows = []
    for collector in collectors.sort_values("collector_id").itertuples(index=False):
        records = submissions.loc[submissions["usuario_recolector"] == collector.usuario]
        trusted = records.loc[records["estado"] != "RECHAZADA"]
        known_active = trusted.loc[trusted["en_catalogo"] & trusted["jrv_activa"]]
        scopes = assignments.loc[assignments["collector_id"] == collector.collector_id]
        scope_text = " | ".join(
            f"{row.tipo}: {row.objeto_id}" for row in scopes.itertuples(index=False)
        )
        rows.append({
            "collector_id": collector.collector_id,
            "nombre": collector.nombre,
            "usuario": collector.usuario,
            "activo": collector.activo,
            "jrv_recibidas": known_active["codigo_jrv"].nunique(),
            "jrv_validadas": known_active.loc[
                known_active["estado"] == "VALIDADA", "codigo_jrv"
            ].nunique(),
            "jrv_observadas": known_active.loc[
                known_active["estado"] == "OBSERVADA", "codigo_jrv"
            ].nunique(),
            "jrv_duplicadas": known_active.loc[
                known_active["estado"] == "DUPLICADA", "codigo_jrv"
            ].nunique(),
            "envios_rechazados": int((records["estado"] == "RECHAZADA").sum()),
            "ultimo_envio": _last_submission(records),
            "ambitos_asignados": scope_text,
        })
    return pd.DataFrame(rows)


def assignment_progress(
    collectors: pd.DataFrame,
    assignments: pd.DataFrame,
    master: pd.DataFrame,
    juntas: pd.DataFrame,
) -> pd.DataFrame:
    """Calculate expected/received/pending JRV for each collector assignment."""
    scopes = assignment_scopes(master, assignments)
    received_codes = set(juntas.loc[juntas["estado"] != "PENDIENTE", "codigo_jrv"])
    rows = []
    for collector in collectors.sort_values("collector_id").itertuples(index=False):
        expected_codes = scopes.get(collector.collector_id, frozenset())
        received = expected_codes.intersection(received_codes)
        pending = expected_codes.difference(received_codes)
        assignment_rows = assignments.loc[
            assignments["collector_id"] == collector.collector_id
        ]
        rows.append({
            "collector_id": collector.collector_id,
            "nombre": collector.nombre,
            "usuario": collector.usuario,
            "activo": collector.activo,
            "asignado": " | ".join(
                f"{row.tipo}: {row.objeto_id}"
                for row in assignment_rows.itertuples(index=False)
            ),
            "jrv_esperadas": len(expected_codes),
            "jrv_recibidas": len(received),
            "jrv_pendientes": len(pending),
            "codigos_pendientes": " | ".join(sorted(pending)),
        })
    return pd.DataFrame(rows)


def operational_alerts(
    collectors: pd.DataFrame,
    assignments: pd.DataFrame,
    master: pd.DataFrame,
    juntas: pd.DataFrame,
    submissions: pd.DataFrame,
) -> pd.DataFrame:
    """Return data events only; delivery through Telegram belongs to another phase."""
    alerts: list[dict] = []
    context = build_assignment_context(master, collectors, assignments)
    for collector in collectors.loc[collectors["activo"]].itertuples(index=False):
        records = submissions.loc[
            submissions["usuario_recolector"] == collector.usuario
        ]
        if records.empty:
            alerts.append({
                "tipo": "RECOLECTOR_SIN_ENVIOS", "collector_id": collector.collector_id,
                "usuario": collector.usuario, "codigo_jrv": "",
                "mensaje": "Recolector activo sin ningún envío",
            })

    progress = assignment_progress(collectors, assignments, master, juntas)
    for row in progress.loc[
        progress["activo"] & (progress["jrv_pendientes"] > 0)
    ].itertuples(index=False):
        alerts.append({
            "tipo": "JRV_ASIGNADAS_PENDIENTES", "collector_id": row.collector_id,
            "usuario": row.usuario, "codigo_jrv": row.codigos_pendientes,
            "mensaje": f"{row.jrv_pendientes} JRV asignadas pendientes",
        })

    for row in submissions.itertuples(index=False):
        collector = context.collector_for_username(str(row.usuario_recolector))
        if collector is None:
            alerts.append({
                "tipo": "RECOLECTOR_DESCONOCIDO", "collector_id": "",
                "usuario": row.usuario_recolector, "codigo_jrv": row.codigo_jrv,
                "mensaje": "Submission enviado por usuario desconocido",
            })
        elif not context.is_authorized(str(collector["collector_id"]), row.codigo_jrv):
            alerts.append({
                "tipo": "FUERA_DE_ASIGNACION",
                "collector_id": collector["collector_id"],
                "usuario": row.usuario_recolector, "codigo_jrv": row.codigo_jrv,
                "mensaje": "Submission fuera del ámbito asignado",
            })
    for incident in numeric_incident_report(submissions).itertuples(index=False):
        collector = context.collector_for_username(str(incident.usuario_recolector))
        alerts.append({
            "tipo": incident.tipo,
            "collector_id": collector["collector_id"] if collector is not None else "",
            "usuario": incident.usuario_recolector, "codigo_jrv": incident.codigo_jrv,
            "mensaje": f"Envío {incident.submission_id}: {incident.mensaje}",
        })
    return pd.DataFrame(alerts, columns=ALERT_COLUMNS)
