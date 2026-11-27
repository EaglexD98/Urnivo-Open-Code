"""Inspect and compare a Kobo form schema without reading submissions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from src.data_loader import candidate_vote_columns


BASE_FIELD_TYPES = {
    "codigo_jrv": {"text", "select_one"},
    "votos_blancos": {"integer"},
    "votos_nulos": {"integer"},
    "total_sufragantes": {"integer"},
    "foto_acta": {"image"},
    "observacion_delegado": {"text"},
}
STRUCTURAL_TYPES = {"begin_group", "end_group", "begin_repeat", "end_repeat"}
# Older deployed forms/responses remain readable; validate the new field when
# present instead of treating it as unexpected or rejecting historical schemas.
OPTIONAL_FIELD_TYPES = {
    "ausentes": {"integer"},
    "numero_acta": {"text", "integer"},
    "numero_control": {"text", "integer"},
    "clave_veedor": {"text"},
}


@dataclass(frozen=True)
class KoboSchemaReport:
    missing: tuple[str, ...]
    unexpected: tuple[str, ...]
    type_mismatches: tuple[str, ...]
    expected_candidate_fields: int
    found_candidate_fields: int

    @property
    def ok(self) -> bool:
        return not self.missing and not self.type_mismatches

    def as_text(self) -> str:
        lines = ["OK" if self.ok else "SCHEMA MISMATCH"]
        lines.append(f"Candidate fields: Expected {self.expected_candidate_fields}; Found {self.found_candidate_fields}")
        if self.missing:
            lines.append("Missing:")
            lines.extend(f"- {name}" for name in self.missing)
        if self.type_mismatches:
            lines.append("Type mismatches:")
            lines.extend(f"- {message}" for message in self.type_mismatches)
        if self.unexpected:
            lines.append("Unexpected:")
            lines.extend(f"- {name}" for name in self.unexpected)
        return "\n".join(lines)


def _label_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        values = [str(item).strip() for item in value if str(item).strip()]
        return " | ".join(values)
    if isinstance(value, dict):
        values = [str(item).strip() for item in value.values() if str(item).strip()]
        return " | ".join(values)
    return "" if value is None else str(value)


def extract_kobo_fields(asset: dict[str, Any]) -> pd.DataFrame:
    """Return only field name, type and label from an asset detail response."""
    content = asset.get("content", {})
    survey = content.get("survey", []) if isinstance(content, dict) else []
    if not isinstance(survey, list):
        raise ValueError("El asset Kobo no contiene content.survey válido")
    fields: list[dict[str, str]] = []
    for item in survey:
        if not isinstance(item, dict):
            continue
        field_type = str(item.get("type", "")).strip()
        if field_type in STRUCTURAL_TYPES:
            continue
        name = str(item.get("name") or item.get("$xpath") or "").strip()
        if not name:
            continue
        fields.append({
            "name": name,
            "type": field_type,
            "label": _label_text(item.get("label")),
        })
    return pd.DataFrame(fields, columns=["name", "type", "label"])


def expected_kobo_fields(
    candidates: pd.DataFrame, field_mapping: dict[str, str] | None = None
) -> dict[str, set[str]]:
    mapping = field_mapping or {}
    expected = {
        mapping.get(internal, internal): allowed
        for internal, allowed in BASE_FIELD_TYPES.items()
    }
    for internal in candidate_vote_columns(candidates):
        expected[mapping.get(internal, internal)] = {"integer"}
    return expected


def _matches(actual: str, expected: str) -> bool:
    return actual == expected or actual.endswith(f"/{expected}")


def validate_kobo_schema(
    fields: pd.DataFrame,
    candidates: pd.DataFrame,
    field_mapping: dict[str, str] | None = None,
) -> KoboSchemaReport:
    expected = expected_kobo_fields(candidates, field_mapping)
    actual_records = fields.to_dict("records")
    for field, allowed_types in OPTIONAL_FIELD_TYPES.items():
        name = (field_mapping or {}).get(field, field)
        if any(_matches(str(row["name"]), name) for row in actual_records):
            expected[name] = allowed_types
    matched_actual: set[str] = set()
    missing: list[str] = []
    mismatches: list[str] = []
    found_candidates = 0
    candidate_names = {
        (field_mapping or {}).get(name, name)
        for name in candidate_vote_columns(candidates)
    }
    for expected_name, allowed_types in expected.items():
        matches = [row for row in actual_records if _matches(str(row["name"]), expected_name)]
        if not matches:
            missing.append(expected_name)
            continue
        matched_actual.update(str(row["name"]) for row in matches)
        if expected_name in candidate_names:
            found_candidates += 1
        actual_type = str(matches[0]["type"])
        if actual_type not in allowed_types:
            mismatches.append(
                f"{expected_name}: esperado {sorted(allowed_types)}, encontrado {actual_type}"
            )
    unexpected = sorted(
        str(row["name"])
        for row in actual_records
        if str(row["name"]) not in matched_actual
        and str(row["type"]) not in {
            "note", "calculate", "start", "end", "today", "deviceid", "username"
        }
    )
    return KoboSchemaReport(
        missing=tuple(sorted(missing)),
        unexpected=tuple(unexpected),
        type_mismatches=tuple(mismatches),
        expected_candidate_fields=len(candidate_names),
        found_candidate_fields=found_candidates,
    )
