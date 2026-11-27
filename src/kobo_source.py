"""Compose Kobo HTTP + mapping while preserving the common submission contract."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from src.config import AppConfig
from src.data_loader import load_submissions
from src.kobo_client import KoboClient
from src.kobo_mapper import KoboMapper
from src.kobo_schema import KoboSchemaReport, extract_kobo_fields, validate_kobo_schema
from src.token_loader import load_kobo_token


@dataclass(frozen=True)
class KoboSourceResult:
    submissions: pd.DataFrame
    asset_name: str
    asset_uid: str
    submission_count: int
    synchronized_at: datetime
    form_fields: pd.DataFrame
    schema_report: KoboSchemaReport


def build_kobo_client(
    config: AppConfig, secret_values: Mapping[str, object] | None = None
) -> KoboClient:
    token = load_kobo_token(
        env_name=config.kobo.api_token_env,
        local_file=config.kobo_token_path(),
        secret_values=secret_values,
    )
    return KoboClient(
        server=config.kobo.server,
        token=token,
        asset_uid=config.kobo.asset_uid,
        timeout_seconds=config.kobo.timeout_seconds,
    )


def list_configured_account_assets(
    config: AppConfig, secret_values: Mapping[str, object] | None = None
) -> list[dict[str, Any]]:
    return build_kobo_client(config, secret_values).list_assets()


def load_kobo_submissions(
    config: AppConfig,
    candidates: pd.DataFrame,
    secret_values: Mapping[str, object] | None = None,
) -> KoboSourceResult:
    if not config.kobo.asset_uid:
        raise ValueError("Configure kobo.asset_uid antes de cargar submissions")
    client = build_kobo_client(config, secret_values)
    asset = client.fetch_asset()
    fields = extract_kobo_fields(asset)
    report = validate_kobo_schema(fields, candidates, config.kobo.field_mapping)
    mapper = KoboMapper(
        candidates,
        field_mapping=config.kobo.field_mapping,
        collector_fallback_field=config.kobo.collector_fallback_field,
        collector_key_field=config.kobo.collector_key_field,
    )
    submissions = load_submissions(
        source="kobo", candidates=candidates, provider=client, mapper=mapper,
    )
    return KoboSourceResult(
        submissions=submissions,
        asset_name=str(asset.get("name") or "(sin nombre)"),
        asset_uid=config.kobo.asset_uid,
        submission_count=len(submissions),
        synchronized_at=datetime.now(timezone.utc),
        form_fields=fields,
        schema_report=report,
    )
