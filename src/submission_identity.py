"""Stable report identities and deterministic server-receipt ordering."""
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

import pandas as pd


def identify_submissions(raw, namespace="csv"):
    result = raw.copy().reset_index(drop=True)
    identifiers = result["submission_id"].fillna("").astype(str).str.strip()
    if identifiers.eq("").any() or identifiers.duplicated().any():
        raise ValueError("Cada respuesta de la fuente debe tener un identificador único y no vacío.")
    result["submission_key"] = identifiers.map(lambda value: str(uuid5(NAMESPACE_URL, namespace + ":" + value)))
    def receipt(row):
        value = row.get("codigo_reporte", "")
        if pd.notna(value) and str(value).strip():
            return str(value).strip()
        return "URN-" + row["submission_key"]
    result["codigo_reporte"] = [receipt(row) for _, row in result.iterrows()]
    def received(row):
        remote = row.get("kobo_submission_time", "")
        if pd.notna(remote) and str(remote).strip():
            return pd.to_datetime(remote, utc=True, errors="coerce")
        value = f"{row.get('fecha_envio', '')} {row.get('hora_envio', '')}".strip()
        parsed = pd.to_datetime(value, errors="coerce") if value else pd.NaT
        if pd.isna(parsed):
            return pd.NaT
        if parsed.tzinfo is None:
            parsed = parsed.tz_localize(ZoneInfo("America/Guayaquil"))
        return parsed.tz_convert("UTC")
    timestamps = [received(row) for _, row in result.iterrows()]
    result["recibido_utc"] = [value.isoformat() if pd.notna(value) else "" for value in timestamps]
    result["recibido_ecuador"] = [value.tz_convert("America/Guayaquil").strftime("%d/%m/%Y %H:%M:%S") if pd.notna(value) else "Sin fecha de recepción" for value in timestamps]
    # Numeric source IDs disambiguate equal-second Kobo reception timestamps.
    result["_receipt_sort"] = pd.to_datetime(result["recibido_utc"], utc=True, errors="coerce")
    result["_id_sort"] = [f"{int(value):030d}" if value.isdecimal() else f"{index:030d}" for index, value in enumerate(identifiers)]
    result = result.sort_values(["_receipt_sort", "_id_sort", "submission_key"], kind="stable", na_position="last").reset_index(drop=True)
    result["orden_envio"] = result.groupby("codigo_jrv", sort=False).cumcount() + 1
    return result.drop(columns=["_receipt_sort", "_id_sort"])
