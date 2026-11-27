"""Load and normalize catalog/configuration data from replaceable sources."""

from pathlib import Path
from typing import Any, Protocol

import pandas as pd


# Streamlit/browser integer inputs cannot represent larger integers exactly.
MAX_SAFE_INTEGER = (1 << 53) - 1


MASTER_COLUMNS = {
    "codigo_jrv", "provincia", "canton", "parroquia", "recinto",
    "codigo_recinto", "numero_junta", "sexo_junta", "activa",
}
CANDIDATE_COLUMNS = {"candidate_id", "nombre", "lista", "orden", "activo"}
COLLECTOR_COLUMNS = {"collector_id", "nombre", "usuario", "activo"}
ASSIGNMENT_COLUMNS = {"collector_id", "tipo", "objeto_id"}
SUBMISSION_COLUMNS = {
    "submission_id", "codigo_jrv", "numero_acta", "numero_control",
    "votos_blancos", "votos_nulos", "total_sufragantes", "foto_acta",
    "observacion_delegado", "usuario_recolector", "fecha_envio", "hora_envio",
}


class SubmissionProvider(Protocol):
    """Contract for a remote source that returns raw submissions."""

    def fetch_submissions(self) -> list[dict[str, Any]]:
        """Return source-native submission objects."""


class SubmissionMapper(Protocol):
    def map_submissions(self, rows: list[dict[str, Any]]) -> pd.DataFrame:
        """Map source-native objects to the common internal columns."""


def _require_columns(frame: pd.DataFrame, required: set[str], source: Path) -> None:
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(
            f"Faltan columnas requeridas en {source}: {', '.join(sorted(missing))}"
        )


def _parse_boolean(series: pd.Series, source: Path, column: str) -> pd.Series:
    parsed = (
        series.astype("string").str.strip().str.lower()
        .map({"true": True, "false": False, "1": True, "0": False})
    )
    if parsed.isna().any():
        raise ValueError(f"La columna {column} de {source} solo admite true/false")
    return parsed.astype(bool)


def load_master(path: str | Path) -> pd.DataFrame:
    source = Path(path)
    frame = pd.read_csv(source, dtype="string", keep_default_na=False)
    _require_columns(frame, MASTER_COLUMNS, source)
    for column in MASTER_COLUMNS.difference({"activa"}):
        frame[column] = frame[column].str.strip()
    frame["codigo_jrv"] = frame["codigo_jrv"].str.upper()
    frame["codigo_recinto"] = frame["codigo_recinto"].str.upper()
    frame["sexo_junta"] = frame["sexo_junta"].str.upper()
    frame["activa"] = _parse_boolean(frame["activa"], source, "activa")
    if "electores" in frame.columns:
        electors = pd.to_numeric(frame["electores"], errors="coerce")
        if (
            electors.isna().any() or electors.isin([float("inf"), float("-inf")]).any()
            or (electors <= 0).any() or (electors > MAX_SAFE_INTEGER).any() or (electors % 1 != 0).any()
        ):
            raise ValueError(f"electores debe contener enteros positivos en {source}")
        frame["electores"] = electors.astype(int)
    for column in ("direccion", "nota_padron"):
        if column in frame.columns:
            frame[column] = frame[column].str.strip()
    if (frame["codigo_jrv"] == "").any():
        raise ValueError(f"codigo_jrv no puede estar vacío en {source}")
    duplicates = frame.loc[frame["codigo_jrv"].duplicated(keep=False), "codigo_jrv"].unique()
    if len(duplicates):
        raise ValueError(f"codigo_jrv duplicado en {source}: {', '.join(duplicates)}")
    return frame


def load_candidates(path: str | Path) -> pd.DataFrame:
    source = Path(path)
    frame = pd.read_csv(source, dtype="string", keep_default_na=False)
    _require_columns(frame, CANDIDATE_COLUMNS, source)
    for column in ["candidate_id", "nombre", "lista"]:
        frame[column] = frame[column].str.strip()
    frame["candidate_id"] = frame["candidate_id"].str.upper()
    frame["activo"] = _parse_boolean(frame["activo"], source, "activo")
    frame["orden"] = pd.to_numeric(frame["orden"], errors="coerce")
    if frame["orden"].isna().any() or (frame["orden"] % 1 != 0).any():
        raise ValueError(f"orden debe contener enteros en {source}")
    frame["orden"] = frame["orden"].astype(int)
    if frame["candidate_id"].duplicated().any() or frame["orden"].duplicated().any():
        raise ValueError(f"candidate_id y orden deben ser únicos en {source}")
    frame["campo_votos"] = frame["orden"].map(lambda value: f"votos_candidato_{value:02d}")
    return frame.sort_values("orden").reset_index(drop=True)


def load_collectors(path: str | Path) -> pd.DataFrame:
    source = Path(path)
    frame = pd.read_csv(source, dtype="string", keep_default_na=False)
    _require_columns(frame, COLLECTOR_COLUMNS, source)
    for column in ["collector_id", "nombre", "usuario"]:
        frame[column] = frame[column].str.strip()
    frame["collector_id"] = frame["collector_id"].str.upper()
    frame["activo"] = _parse_boolean(frame["activo"], source, "activo")
    if (frame[["collector_id", "usuario"]] == "").any().any():
        raise ValueError(f"collector_id y usuario no pueden estar vacíos en {source}")
    if frame["collector_id"].duplicated().any():
        raise ValueError(f"collector_id debe ser único en {source}")
    if frame["usuario"].duplicated().any():
        raise ValueError(f"usuario debe ser único en {source}")
    return frame.reset_index(drop=True)


def load_assignments(path: str | Path) -> pd.DataFrame:
    source = Path(path)
    frame = pd.read_csv(source, dtype="string", keep_default_na=False)
    _require_columns(frame, ASSIGNMENT_COLUMNS, source)
    for column in ASSIGNMENT_COLUMNS:
        frame[column] = frame[column].str.strip().str.upper()
    if (frame[list(ASSIGNMENT_COLUMNS)] == "").any().any():
        raise ValueError(f"Las asignaciones no admiten campos vacíos en {source}")
    if frame.duplicated(["collector_id", "tipo", "objeto_id"]).any():
        raise ValueError(f"Existen asignaciones duplicadas en {source}")
    return frame.reset_index(drop=True)


def candidate_vote_columns(candidates: pd.DataFrame) -> list[str]:
    return candidates.loc[candidates["activo"], "campo_votos"].tolist()


def _normalize_submission_frame(
    frame: pd.DataFrame, candidates: pd.DataFrame, source_name: str
) -> pd.DataFrame:
    required = SUBMISSION_COLUMNS.union(candidate_vote_columns(candidates))
    _require_columns(frame, required, Path(source_name))
    result = frame.copy()
    for column in required:
        result[column] = result[column].astype("string").fillna("").str.strip()
    result["codigo_jrv"] = result["codigo_jrv"].str.upper()
    return result


def load_csv_submissions(path: str | Path, candidates: pd.DataFrame) -> pd.DataFrame:
    source = Path(path)
    frame = pd.read_csv(source, dtype="string", keep_default_na=False)
    return _normalize_submission_frame(frame, candidates, str(source))


def load_submissions(
    *, source: str, candidates: pd.DataFrame, csv_path: str | Path | None = None,
    provider: SubmissionProvider | None = None, mapper: SubmissionMapper | None = None,
) -> pd.DataFrame:
    """Load submissions behind one interface, independent of their origin."""
    normalized_source = source.strip().lower()
    if normalized_source == "csv":
        if csv_path is None:
            raise ValueError("csv_path es obligatorio para la fuente CSV")
        return load_csv_submissions(csv_path, candidates)
    if normalized_source == "kobo":
        if provider is None:
            raise ValueError("Se requiere un proveedor Kobo configurado")
        if mapper is None:
            raise ValueError("Se requiere un mapper Kobo configurado")
        raw = provider.fetch_submissions()
        return _normalize_submission_frame(
            mapper.map_submissions(raw), candidates, "KoboToolbox"
        )
    raise ValueError(f"Fuente de submissions no soportada: {source}")
