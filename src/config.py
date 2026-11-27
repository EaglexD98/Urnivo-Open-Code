"""Single entry point for election settings and cross-catalog validation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import yaml


@dataclass(frozen=True)
class ElectionSettings:
    id: str
    name: str
    province: str
    canton: str
    office: str


@dataclass(frozen=True)
class SystemSettings:
    mode: str = "SIMULATION"
    data_source: str = "csv"


@dataclass(frozen=True)
class KoboSettings:
    enabled: bool = False
    server: str = "https://kf.kobotoolbox.org"
    asset_uid: str = ""
    api_token_env: str = "KOBO_API_TOKEN"
    local_token_file: str = "apikey.txt"
    timeout_seconds: int = 15
    collector_fallback_field: str = ""
    # Form field carrying the veedor's personal key; when filled it identifies the
    # sender even if the browser happens to be logged in to another Kobo account.
    collector_key_field: str = ""
    field_mapping: dict[str, str] | None = None


@dataclass(frozen=True)
class ValidationSettings:
    require_photo: bool = True
    validate_totals: bool = True
    reject_negative_votes: bool = True
    check_collector_assignment: bool = False
    reject_unknown_jrv: bool = True
    check_reference_register: bool = True


@dataclass(frozen=True)
class DashboardSettings:
    show_candidate_percentages: bool = True
    show_blank_votes: bool = True
    show_null_votes: bool = True
    show_global_consistency: bool = True
    refresh_seconds: int = 30
    auto_refresh_seconds: int = 0


@dataclass(frozen=True)
class DataSettings:
    candidates: str = "data/candidatos.csv"
    jrv: str = "data/juntas.csv"
    collectors: str = "data/recolectores.csv"
    assignments: str = "data/asignaciones.csv"
    submissions: str = "data/resultados_simulados.csv"
    mock_photo: str = "data/mock_actas/acta_simulada.svg"


@dataclass(frozen=True)
class AppConfig:
    election: ElectionSettings
    system: SystemSettings
    kobo: KoboSettings
    validation: ValidationSettings
    dashboard: DashboardSettings
    data: DataSettings
    project_root: Path

    def data_path(self, field: str) -> Path:
        return (self.project_root / getattr(self.data, field)).resolve()

    def kobo_token_path(self) -> Path:
        return (self.project_root / self.kobo.local_token_file).resolve()


class ConfigurationError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("Configuración inválida:\n- " + "\n- ".join(errors))


def _section(payload: dict[str, Any], name: str) -> dict[str, Any]:
    value = payload.get(name, {})
    if not isinstance(value, dict):
        raise ConfigurationError([f"La sección '{name}' debe ser un objeto YAML"])
    return value


def load_config(path: str | Path) -> AppConfig:
    source = Path(path).resolve()
    try:
        with source.open("r", encoding="utf-8") as handle:
            payload = yaml.safe_load(handle) or {}
    except yaml.YAMLError as error:
        raise ConfigurationError([f"YAML inválido en {source}: {error}"]) from error
    if not isinstance(payload, dict):
        raise ConfigurationError(["election.yaml debe contener un objeto raíz"])
    election_data = _section(payload, "election")
    required = ["id", "name", "province", "canton", "office"]
    missing = [field for field in required if not str(election_data.get(field, "")).strip()]
    if missing:
        raise ConfigurationError([f"Faltan campos election: {', '.join(missing)}"])
    try:
        return AppConfig(
            election=ElectionSettings(**{field: str(election_data[field]).strip() for field in required}),
            system=SystemSettings(**_section(payload, "system")),
            kobo=KoboSettings(**_section(payload, "kobo")),
            validation=ValidationSettings(**_section(payload, "validation")),
            dashboard=DashboardSettings(**_section(payload, "dashboard")),
            data=DataSettings(**_section(payload, "data")),
            project_root=source.parent.parent,
        )
    except TypeError as error:
        raise ConfigurationError([f"Campo de configuración no reconocido o ausente: {error}"]) from error


def validate_configuration(
    config: AppConfig,
    candidates: pd.DataFrame,
    master: pd.DataFrame,
    collectors: pd.DataFrame,
    assignments: pd.DataFrame,
) -> None:
    """Fail once with every coherence error found across settings and catalogs."""
    errors: list[str] = []
    active_candidates = candidates.loc[candidates["activo"]]
    active_jrv = master.loc[master["activa"]]
    if candidates["candidate_id"].duplicated().any():
        errors.append("candidate_id debe ser único en candidatos.csv")
    if candidates["orden"].duplicated().any():
        errors.append("orden debe ser único en candidatos.csv")
    if master["codigo_jrv"].duplicated().any():
        errors.append("codigo_jrv debe ser único en juntas.csv")
    if collectors["collector_id"].duplicated().any():
        errors.append("collector_id debe ser único en recolectores.csv")
    if collectors["usuario"].duplicated().any():
        errors.append("usuario debe ser único en recolectores.csv")
    if active_candidates.empty:
        errors.append("candidatos.csv debe contener al menos un candidato activo")
    if active_jrv.empty:
        errors.append("juntas.csv debe contener al menos una JRV activa")
    if config.system.mode.upper() not in {"SIMULATION", "PRODUCTION"}:
        errors.append("system.mode debe ser SIMULATION o PRODUCTION")
    data_source = config.system.data_source.strip().lower()
    if data_source not in {"csv", "kobo"}:
        errors.append("system.data_source debe ser csv o kobo")
    if config.system.mode.upper() == "PRODUCTION" and data_source != "kobo":
        errors.append("PRODUCTION requiere system.data_source: kobo")
    server = urlparse(config.kobo.server)
    if server.scheme != "https" or not server.netloc or server.username or server.password:
        errors.append("kobo.server debe ser una URL HTTPS válida y sin credenciales")
    if not isinstance(config.kobo.timeout_seconds, int) or config.kobo.timeout_seconds <= 0:
        errors.append("kobo.timeout_seconds debe ser un entero positivo")
    if config.kobo.field_mapping is not None and not isinstance(config.kobo.field_mapping, dict):
        errors.append("kobo.field_mapping debe ser un objeto clave/valor")
    elif isinstance(config.kobo.field_mapping, dict) and not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in config.kobo.field_mapping.items()
    ):
        errors.append("kobo.field_mapping solo admite nombres de campo de texto")
    if not config.kobo_token_path().is_relative_to(config.project_root):
        errors.append("kobo.local_token_file debe permanecer dentro de la raíz del proyecto")
    if not isinstance(config.dashboard.refresh_seconds, int) or config.dashboard.refresh_seconds <= 0:
        errors.append("dashboard.refresh_seconds debe ser un entero positivo")
    if (
        not isinstance(config.dashboard.auto_refresh_seconds, int)
        or config.dashboard.auto_refresh_seconds < 0
    ):
        errors.append("dashboard.auto_refresh_seconds debe ser un entero mayor o igual a cero")
    if data_source == "kobo" and not config.kobo.enabled:
        errors.append("La fuente Kobo requiere kobo.enabled: true")
    if not active_jrv.empty:
        provinces = set(active_jrv["provincia"])
        cantons = set(active_jrv["canton"])
        if provinces != {config.election.province}:
            errors.append("La provincia de las JRV activas no coincide con election.province")
        if cantons != {config.election.canton}:
            errors.append("El cantón de las JRV activas no coincide con election.canton")

    collector_ids = set(collectors["collector_id"])
    jrv_codes = set(master["codigo_jrv"])
    recinto_codes = set(master["codigo_recinto"])
    for row in assignments.itertuples(index=False):
        if row.collector_id not in collector_ids:
            errors.append(f"Asignación referencia recolector inexistente: {row.collector_id}")
        if row.tipo == "RECINTO" and row.objeto_id not in recinto_codes:
            errors.append(f"Asignación referencia recinto inexistente: {row.objeto_id}")
        elif row.tipo == "JRV" and row.objeto_id not in jrv_codes:
            errors.append(f"Asignación referencia JRV inexistente: {row.objeto_id}")
        elif row.tipo not in {"RECINTO", "JRV"}:
            errors.append(f"Tipo de asignación no soportado: {row.tipo}")
    if config.validation.check_collector_assignment and collectors.loc[collectors["activo"]].empty:
        errors.append("La validación de asignaciones requiere recolectores activos")
    if errors:
        raise ConfigurationError(list(dict.fromkeys(errors)))
