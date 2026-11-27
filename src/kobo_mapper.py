"""Map raw Kobo submissions into the source-independent internal schema."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import pandas as pd


ECUADOR_TZ = ZoneInfo("America/Guayaquil")


class KoboMappingError(ValueError):
    pass


def _field_value(raw: Mapping[str, Any], configured_name: str) -> Any:
    if configured_name in raw:
        return raw[configured_name]
    matches = [value for key, value in raw.items() if key.endswith(f"/{configured_name}")]
    return matches[0] if len(matches) == 1 else ""


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value).strip()


def _username(raw: Mapping[str, Any], fallback_value: Any) -> str:
    for key in ("_submitted_by", "_username"):
        value = raw.get(key)
        if isinstance(value, Mapping):
            value = value.get("username") or value.get("name")
        cleaned = _clean(value)
        if cleaned:
            return cleaned
    return _clean(fallback_value)


def _submission_date_time(raw: Mapping[str, Any]) -> tuple[str, str]:
    value = _clean(raw.get("_submission_time"))
    if not value:
        return "", ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = pd.Timestamp(value).to_pydatetime()
        except (ValueError, TypeError, OverflowError):
            return "", ""
    # Kobo reports server time in UTC, frequently without an explicit offset.
    # fecha_envio/hora_envio are shown and interpreted as Ecuador local time.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    local = parsed.astimezone(ECUADOR_TZ)
    return local.date().isoformat(), local.time().replace(tzinfo=None).isoformat(timespec="seconds")


def _photo_name(value: str) -> str:
    return value.rsplit("/", 1)[-1].replace(" ", "_")


def _attachment_for_photo(
    raw: Mapping[str, Any], photo_field: str, photo_value: str
) -> dict[str, Any] | None:
    attachments = raw.get("_attachments") or []
    if not isinstance(attachments, list):
        return None
    candidates: list[dict[str, Any]] = []
    for item in attachments:
        if not isinstance(item, Mapping) or _clean(item.get("is_deleted")).lower() in {"true", "1"}:
            continue
        question = _clean(item.get("question_xpath") or item.get("question_name"))
        filename = _clean(item.get("filename") or item.get("media_file_basename"))
        # Kobo stores the file with spaces turned into underscores while the
        # answer keeps the original name, so compare both spellings.
        names = {
            _photo_name(filename), _photo_name(_clean(item.get("media_file_basename")))
        } - {""}
        same_file = _photo_name(photo_value) in names
        if photo_value and names and not same_file:
            continue
        if question == photo_field or question.endswith(f"/{photo_field}") or (photo_value and same_file):
            candidates.append(dict(item))
    return candidates[0] if candidates else None


def _photo_available(attachment: Mapping[str, Any] | None) -> bool:
    """Check metadata without downloading a private image on every refresh."""
    if attachment is None:
        return False
    mime = _clean(attachment.get("mimetype") or attachment.get("content_type"))
    if mime and not mime.lower().startswith("image/"):
        return False
    url = attachment.get("download_url") or attachment.get("download_small_url")
    try:
        parsed = urlparse(_clean(url))
        return bool(
            parsed.scheme == "https" and parsed.netloc
            and not parsed.username and not parsed.password
        )
    except ValueError:
        return False


class KoboMapper:
    def __init__(
        self,
        candidates: pd.DataFrame,
        *,
        field_mapping: dict[str, str] | None = None,
        collector_fallback_field: str = "",
        collector_key_field: str = "",
    ) -> None:
        active = candidates.loc[candidates["activo"]].sort_values("orden")
        if active.empty:
            raise KoboMappingError("No existen candidatos activos para mapear Kobo")
        self.candidate_fields = list(
            active[["candidate_id", "campo_votos"]].itertuples(index=False, name=None)
        )
        self.field_mapping = field_mapping or {}
        self.collector_fallback_field = str(collector_fallback_field).strip()
        self.collector_key_field = str(collector_key_field).strip()

    def _name(self, internal_name: str) -> str:
        return self.field_mapping.get(internal_name, internal_name)

    def map_submission(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(raw, Mapping):
            raise KoboMappingError("El submission Kobo debe ser un objeto")
        mapped: dict[str, Any] = {}
        submission_id = raw.get("_id") or raw.get("_uuid") or raw.get("meta/instanceID")
        mapped["submission_id"] = _clean(submission_id)
        for name in (
            "codigo_jrv", "codigo_reporte", "numero_acta", "numero_control", "votos_blancos",
            "votos_nulos", "total_sufragantes", "observacion_delegado", "ausentes",
        ):
            mapped[name] = _clean(_field_value(raw, self._name(name)))
        for _, internal_field in self.candidate_fields:
            mapped[internal_field] = _clean(
                _field_value(raw, self._name(internal_field))
            )

        photo_field = self._name("foto_acta")
        photo_value = _clean(_field_value(raw, photo_field))
        attachment = _attachment_for_photo(raw, photo_field, photo_value)
        if attachment and not photo_value:
            photo_value = _clean(
                attachment.get("filename") or attachment.get("media_file_basename") or attachment.get("uid")
            )
        mapped["foto_acta"] = photo_value
        mapped["kobo_attachment"] = attachment
        # Keep the original filename for audit, but a filename alone is not evidence.
        mapped["photo_available"] = _photo_available(attachment)

        fallback = (
            _field_value(raw, self.collector_fallback_field)
            if self.collector_fallback_field else ""
        )
        # Typed by hand: ignore case and stray spaces.
        key = _clean(_field_value(raw, self.collector_key_field)).replace(" ", "").upper() if self.collector_key_field else ""
        mapped["usuario_recolector"] = key or _username(raw, fallback)
        date, time = _submission_date_time(raw)
        mapped["fecha_envio"] = date or _clean(_field_value(raw, self._name("fecha_envio")))
        mapped["hora_envio"] = time or _clean(_field_value(raw, self._name("hora_envio")))
        mapped["kobo_uuid"] = _clean(raw.get("_uuid"))
        mapped["kobo_root_uuid"] = _clean(raw.get("_root_uuid") or raw.get("root_uuid"))
        mapped["kobo_submission_time"] = _clean(raw.get("_submission_time"))
        mapped["kobo_formhub_uuid"] = _clean(raw.get("_formhub_uuid"))
        return mapped

    def map_submissions(self, rows: list[dict[str, Any]]) -> pd.DataFrame:
        mapped = [self.map_submission(row) for row in rows]
        if mapped:
            return pd.DataFrame(mapped)
        columns = [
            "submission_id", "codigo_jrv", "numero_acta", "numero_control",
            *(field for _, field in self.candidate_fields),
            "votos_blancos", "votos_nulos", "total_sufragantes", "ausentes", "foto_acta",
            "observacion_delegado", "usuario_recolector", "fecha_envio", "hora_envio",
            "kobo_attachment", "photo_available", "kobo_uuid", "kobo_root_uuid",
            "kobo_submission_time", "kobo_formhub_uuid",
        ]
        return pd.DataFrame(columns=columns)
