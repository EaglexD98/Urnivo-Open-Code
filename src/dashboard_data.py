"""Bounded dashboard caches that follow configuration and catalog changes."""

from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
from threading import Lock

import streamlit as st

from src.config import load_config, validate_configuration
from src import candidate_visuals
from src.candidate_visuals import visuals_version
from src.admin_actions import effective_master
from src.admin_store import election_state, snapshot, scope, StoreConflict
from src.data_loader import (
    load_assignments, load_candidates, load_collectors, load_master, load_submissions,
)
from src.kobo_source import load_kobo_submissions
from src import processor
from src.processor import PipelineResult


CATALOG_NAMES = ("candidates", "jrv", "collectors", "assignments")
# Results retained under an older validation implementation must not survive
# a rule deployment, including the shared Kobo fallback.
RULE_SOURCES = tuple(
    Path(__file__).with_name(name)
    for name in ("incidents.py", "validators.py", "processor.py", "admin_actions.py")
)
FINGERPRINT_TTL_SECONDS = 5


def _stamp(path) -> tuple:
    """Cheap change marker. ctime also moves when a write preserves size and mtime."""
    try:
        stat = Path(path).stat()
    except OSError:
        return (str(path), -1, -1, -1, -1)
    return (str(path), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)


@st.cache_data(ttl=FINGERPRINT_TTL_SECONDS, max_entries=16, show_spinner=False)
def _catalog_paths(config_path: str, config_stamp: tuple) -> tuple[tuple[str, ...], str]:
    config = load_config(config_path)
    return tuple(str(config.data_path(name)) for name in CATALOG_NAMES), scope(config)


@st.cache_data(ttl=FINGERPRINT_TTL_SECONDS, max_entries=16, show_spinner=False)
def _files_digest(config_path: str, catalog_paths: tuple[str, ...], stamps: tuple) -> str:
    """Hash file contents; the stamps only key the short-lived cache."""
    digest = sha256(Path(config_path).read_bytes())
    for path in catalog_paths:
        contents = Path(path).read_bytes()
        digest.update(len(contents).to_bytes(8, "big"))
        digest.update(contents)
    for path in RULE_SOURCES:
        digest.update(path.read_bytes())
    digest.update(visuals_version())
    return digest.hexdigest()


def catalog_version(config_path: str) -> str:
    """Fingerprint the actual settings and four small catalogs, not just their path.

    This runs on every refresh tick of every visitor, so the file hashing is
    cached briefly and keyed on file stamps; the administrative revision is
    always read from the (separately cached) store snapshot.
    """
    catalog_paths, config_scope = _catalog_paths(config_path, _stamp(config_path))
    photos = tuple(_stamp(path) for path in sorted(candidate_visuals.IMAGE_DIR.rglob("*")) if path.is_file())
    stamps = (
        _stamp(config_path), *(_stamp(path) for path in catalog_paths),
        *(_stamp(path) for path in RULE_SOURCES), *photos,
    )
    digest = sha256(_files_digest(config_path, catalog_paths, stamps).encode())
    state, revision = snapshot()
    digest.update(config_scope.encode())
    return digest.hexdigest() + ":" + revision


@st.cache_data(max_entries=8, show_spinner=False)
def _load_catalogs(config_path: str, version: str) -> tuple:
    config = load_config(config_path)
    candidates = load_candidates(config.data_path("candidates"))
    state, revision = snapshot()
    if version.rsplit(":", 1)[-1] != revision:
        raise StoreConflict("Los datos administrativos cambiaron. Actualice la página.")
    master = effective_master(load_master(config.data_path("jrv")), election_state(config, state))
    collectors = load_collectors(config.data_path("collectors"))
    assignments = load_assignments(config.data_path("assignments"))
    validate_configuration(config, candidates, master, collectors, assignments)
    return config, master, candidates, collectors, assignments


def load_catalogs(config_path: str) -> tuple:
    return _load_catalogs(config_path, catalog_version(config_path))


def reprocess_source(raw, config_path: str, version: str) -> PipelineResult:
    """Apply the current administrative revision to a previously fetched source."""
    return _process(raw, _load_catalogs(config_path, version), version)


def _process(raw, catalogs, version) -> PipelineResult:
    config, master, candidates, collectors, assignments = catalogs
    state, revision = snapshot()
    if version.rsplit(":", 1)[-1] != revision:
        raise StoreConflict("Los datos administrativos cambiaron. Actualice la página.")
    return processor.process_submissions(
        master, raw, candidates, validation_settings=config.validation,
        collectors=collectors, assignments=assignments,
        decisions=election_state(config, state).get("decisions", {}),
        corrections=election_state(config, state).get("corrections", {}),
        source_namespace=f"{scope(config)}:{config.system.data_source}:{config.kobo.asset_uid if config.system.data_source == 'kobo' else config.data_path('submissions').name}",
    )


@st.cache_data(max_entries=8, show_spinner=False)
def _load_csv_data(config_path: str, file_version: int, version: str) -> PipelineResult:
    catalogs = _load_catalogs(config_path, version)
    config, _, candidates, _, _ = catalogs
    raw = load_submissions(
        source="csv", candidates=candidates, csv_path=config.data_path("submissions")
    )
    return _process(raw, catalogs, version)


def load_csv_data(config_path: str, file_version: int) -> PipelineResult:
    return _load_csv_data(config_path, file_version, catalog_version(config_path))


def streamlit_secrets() -> dict[str, object]:
    try:
        return st.secrets.to_dict()
    except Exception:
        return {}


@st.cache_data(max_entries=8, ttl=300, show_spinner=False)
def _load_kobo_data(
    config_path: str, refresh_bucket: int, refresh_nonce: int, version: str,
) -> tuple:
    catalogs = _load_catalogs(config_path, version)
    config, _, candidates, _, _ = catalogs
    source_result = load_kobo_submissions(config, candidates, streamlit_secrets())
    return source_result, _process(source_result.submissions, catalogs, version)


MAX_RETAINED_KOBO_RESULTS = 8


@st.cache_resource(show_spinner=False)
def _retained_kobo_results() -> dict:
    """Process-wide (all visitors) last successful Kobo download per catalog version."""
    return {"lock": Lock(), "entries": OrderedDict()}


def _retained_key(config_path: str, version: str) -> str:
    # Admin-only saves change the suffix; the source is reprocessed under them.
    # Config/catalog/validation/photo changes alter the prefix and invalidate it.
    return f"{config_path}:{version.rsplit(':', 1)[0]}"


def remember_kobo_result(config_path: str, version: str, source_result) -> None:
    retained = _retained_kobo_results()
    key = _retained_key(config_path, version)
    with retained["lock"]:
        entries = retained["entries"]
        previous = entries.get(key)
        previous_time = getattr(previous, "synchronized_at", None)
        current_time = getattr(source_result, "synchronized_at", None)
        # A session served from an older cache entry must not replace a newer download.
        if previous_time is not None and current_time is not None and current_time < previous_time:
            return
        entries[key] = source_result
        entries.move_to_end(key)
        while len(entries) > MAX_RETAINED_KOBO_RESULTS:
            entries.popitem(last=False)


def retained_kobo_result(config_path: str, version: str):
    """Last successful Kobo source for this configuration, shared across sessions."""
    retained = _retained_kobo_results()
    with retained["lock"]:
        return retained["entries"].get(_retained_key(config_path, version))


def clear_retained_kobo_results() -> None:
    retained = _retained_kobo_results()
    with retained["lock"]:
        retained["entries"].clear()


def load_kobo_data(config_path: str, refresh_bucket: int, refresh_nonce: int) -> tuple:
    version = catalog_version(config_path)
    source_result, pipeline = _load_kobo_data(config_path, refresh_bucket, refresh_nonce, version)
    remember_kobo_result(config_path, version, source_result)
    return source_result, pipeline
