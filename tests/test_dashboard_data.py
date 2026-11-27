from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import os
import shutil

import pandas as pd
import pytest
import streamlit as st
import yaml

from src import dashboard_data
from src.config import load_config
from src.data_loader import load_candidates, load_submissions
from tests.helpers import login_admin, submission


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def election_files(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data").mkdir()
    config_path = tmp_path / "config/election.yaml"
    shutil.copyfile(ROOT / "config/election.yaml", config_path)
    for name in ("candidatos.csv", "juntas.csv", "recolectores.csv", "asignaciones.csv"):
        shutil.copyfile(ROOT / "data" / name, tmp_path / "data" / name)
    config = load_config(config_path)
    candidates = load_candidates(config.data_path("candidates"))
    pd.DataFrame([submission(
        candidate_count=int(candidates["activo"].sum()), usuario_recolector="delegado_norte",
    )]).to_csv(config.data_path("submissions"), index=False)
    st.cache_data.clear()
    yield str(config_path)
    st.cache_data.clear()


def change_file(path, transform):
    previous = path.stat()
    frame = pd.read_csv(path)
    transform(frame)
    frame.to_csv(path, index=False)
    # Content changes must be detected even if a deployment preserves timestamps.
    os.utime(path, ns=(previous.st_atime_ns, previous.st_mtime_ns))


def change_value(path, column, value):
    def transform(frame):
        frame.loc[0, column] = value
    change_file(path, transform)


@pytest.mark.parametrize("source", ["csv", "kobo"])
@pytest.mark.parametrize("change", ["collector", "assignment", "jrv", "candidate", "settings"])
def test_catalog_changes_invalidate_processed_results(election_files, monkeypatch, source, change):
    config_path = election_files
    config = load_config(config_path)
    calls = []

    def fetch(config, candidates, secrets):
        calls.append(1)
        raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
        return SimpleNamespace(submissions=raw)

    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fetch)
    if change == "settings":
        change_value(config.data_path("submissions"), "foto_acta", "")
    def load():
        if source == "csv":
            return dashboard_data.load_csv_data(config_path, 1)
        return dashboard_data.load_kobo_data(config_path, 1, 0)[1]

    first = load()
    initial_state = "OBSERVADA" if change == "settings" else "VALIDADA"
    assert first.submissions.iloc[0]["estado"] == initial_state
    assert load().submissions.iloc[0]["estado"] == initial_state
    if source == "kobo":
        assert len(calls) == 1

    if change == "collector":
        change_value(config.data_path("collectors"), "activo", False)
    elif change == "assignment":
        change_file(config.data_path("assignments"), lambda frame: frame.drop(frame.index[frame.collector_id == "V001"], inplace=True))
    elif change == "jrv":
        change_value(config.data_path("jrv"), "activa", False)
    elif change == "candidate":
        change_value(config.data_path("candidates"), "candidate_id", "NEW")
    else:
        payload = yaml.safe_load(Path(config_path).read_text())
        payload["election"]["name"] = "Nombre actualizado"
        payload["validation"]["check_collector_assignment"] = False
        payload["validation"]["require_photo"] = False
        Path(config_path).write_text(yaml.safe_dump(payload))

    second = load()
    if change in {"collector", "assignment", "jrv"}:
        assert second.submissions.iloc[0]["estado"] == "RECHAZADA"
    elif change == "candidate":
        assert "NEW" in second.submissions.iloc[0]["candidate_votes"]
    else:
        updated_config = dashboard_data.load_catalogs(config_path)[0]
        assert updated_config.election.name == "Nombre actualizado"
        assert updated_config.validation.check_collector_assignment is False
        assert second.submissions.iloc[0]["estado"] == "VALIDADA"
    if source == "kobo":
        assert len(calls) == 2


def test_csv_updates_invalidate_data_without_changing_catalogs(election_files):
    config = load_config(election_files)
    assert len(dashboard_data.load_csv_data(election_files, 1).submissions) == 1
    raw = pd.read_csv(config.data_path("submissions"))
    raw.iloc[:0].to_csv(config.data_path("submissions"), index=False)
    assert dashboard_data.load_csv_data(election_files, 2).submissions.empty


def test_kobo_refresh_and_manual_update_fetch_again(election_files, monkeypatch):
    config = load_config(election_files)
    candidates = load_candidates(config.data_path("candidates"))
    raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
    calls = []
    def fetch(*args):
        calls.append(1)
        return SimpleNamespace(submissions=raw)
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fetch)
    for bucket, nonce in [(1, 0), (1, 0), (2, 0), (2, 1)]:
        dashboard_data.load_kobo_data(election_files, bucket, nonce)
    assert len(calls) == 3


@pytest.mark.parametrize("entrypoint", ["app.py", "public_app.py"])
def test_kobo_timer_is_registered_even_when_first_connection_fails(election_files, monkeypatch, entrypoint):
    from streamlit.testing.v1 import AppTest
    from src.kobo_client import KoboConnectionError

    payload = yaml.safe_load(Path(election_files).read_text())
    payload["system"] = {"mode": "PRODUCTION", "data_source": "kobo"}
    payload["kobo"]["enabled"] = True
    Path(election_files).write_text(yaml.safe_dump(payload))
    monkeypatch.setenv("ELECTION_CONFIG", election_files)
    callbacks = []
    original_fragment = st.fragment
    def record_fragment(*args, **kwargs):
        def decorate(function):
            if function.__name__ == "dashboard_revision_refresh":
                callbacks.append((kwargs["run_every"], function))
            return original_fragment(*args, **kwargs)(function)
        return decorate
    monkeypatch.setattr(st, "fragment", record_fragment)
    def fail(*args):
        raise KoboConnectionError("Error de conexión simulado")
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fail)
    app = AppTest.from_file(str(ROOT / entrypoint), default_timeout=15)
    if entrypoint == "app.py":
        login_admin(app, monkeypatch)
    else:
        app.run()
    assert not app.exception
    assert any("No se pudo actualizar" in error.value for error in app.error)
    assert callbacks and callbacks[0][0] == 30
    import inspect
    import sys
    from unittest.mock import Mock
    interval, callback = callbacks[0]
    module = sys.modules[callback.__module__]
    # The callback is invoked outside AppTest's script context below.
    # Authentication itself is exercised through the real form in separate tests.
    monkeypatch.setattr(module, "admin_authenticated", lambda: True)
    bucket = inspect.getclosurevars(callback).nonlocals["refresh_bucket"]
    rerun = Mock()
    monkeypatch.setattr(st, "rerun", rerun)
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: bucket * interval))
    callback()
    rerun.assert_not_called()
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: (bucket + 1) * interval))
    callback()
    rerun.assert_called_once()


@pytest.mark.parametrize("change_permissions", [True, False])
def test_failed_refresh_only_reuses_results_with_current_permissions(election_files, monkeypatch, change_permissions):
    from streamlit.testing.v1 import AppTest
    from src.kobo_client import KoboConnectionError

    payload = yaml.safe_load(Path(election_files).read_text())
    payload["system"] = {"mode": "PRODUCTION", "data_source": "kobo"}
    payload["kobo"]["enabled"] = True
    Path(election_files).write_text(yaml.safe_dump(payload))
    monkeypatch.setenv("ELECTION_CONFIG", election_files)
    def fetch(config, candidates, secrets):
        raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
        return SimpleNamespace(
            submissions=raw, synchronized_at=datetime.now(timezone.utc),
            submission_count=1, asset_name="Proyecto de prueba", schema_report=SimpleNamespace(ok=True),
        )
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fetch)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=15), monkeypatch)
    assert not app.exception
    assert app.metric
    config = load_config(election_files)
    if change_permissions:
        change_value(config.data_path("collectors"), "activo", False)
    def fail(*args):
        raise KoboConnectionError("Sin conexión")
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fail)
    next(button for button in app.button if button.label == "Actualizar ahora").click().run()
    assert not app.exception
    if change_permissions:
        assert not app.metric
        assert any("No hay una sincronización" in error.value for error in app.error)
    else:
        assert app.metric
        assert any("última sincronización conservada" in caption.value for caption in app.caption)


def test_public_view_warns_when_retained_results_are_stale(election_files, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src.kobo_client import KoboConnectionError

    payload = yaml.safe_load(Path(election_files).read_text())
    payload["system"] = {"mode": "PRODUCTION", "data_source": "kobo"}
    payload["kobo"]["enabled"] = True
    Path(election_files).write_text(yaml.safe_dump(payload))
    monkeypatch.setenv("ELECTION_CONFIG", election_files)
    def fetch(config, candidates, secrets):
        raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
        return SimpleNamespace(
            submissions=raw, synchronized_at=datetime.now(timezone.utc),
            submission_count=1, asset_name="Proyecto de prueba", schema_report=SimpleNamespace(ok=True),
        )
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fetch)
    app = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    assert any('class="uv-overview"' in element.value for element in app.get("html"))
    def fail(*args):
        raise KoboConnectionError("Detalle técnico privado")
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fail)
    dashboard_data._load_kobo_data.clear()
    app.run()
    assert not app.exception
    assert any('class="uv-overview"' in element.value for element in app.get("html"))
    assert any("pueden estar desactualizados" in warning.value for warning in app.warning)
    assert all("Detalle técnico privado" not in error.value for error in app.error)


def test_admin_shows_excess_alert_before_control_tabs(election_files, monkeypatch):
    from streamlit.testing.v1 import AppTest

    payload = yaml.safe_load(Path(election_files).read_text())
    payload["validation"]["check_reference_register"] = True
    Path(election_files).write_text(yaml.safe_dump(payload))

    config = load_config(election_files)
    raw = pd.read_csv(config.data_path("submissions"))
    for column in raw.columns:
        if column.startswith("votos_candidato_"):
            raw[column] = 0
    raw.loc[0, "votos_candidato_01"] = 348
    raw.loc[0, "total_sufragantes"] = 351
    raw.to_csv(config.data_path("submissions"), index=False)
    monkeypatch.setenv("ELECTION_CONFIG", election_files)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=15), monkeypatch)
    assert not app.exception
    assert any("ALERTA NUMÉRICA" in error.value for error in app.error)
    report = next(table.value for table in app.dataframe if "Padrón provisional" in table.value.columns)
    assert set(report["Referencia"]) == {350}
    assert set(report["Reportado"]) == {351}
    assert set(report["Diferencia"]) == {1}
    assert set(report["Estado"]) == {"OBSERVADA"}
    assert any(metric.label == "Total sufragios contabilizados" and metric.value == "351" for metric in app.metric)

    assert any(tab.label == "🚨 Alertas de actas" for tab in app.tabs)
    control = next(table for table in app.dataframe if "motivos_validacion" in table.value.columns and "numero_junta" in table.value.columns)
    assert "#fee2e2" in control.proto.arrow_data.styler.styles
    assert control.value.loc[control.value.estado == "OBSERVADA", "incluida_en_conteo"].all()
    alerts = next(table.value for table in app.dataframe if "codigo_reporte" in table.value.columns and "Motivo" in table.value.columns)
    assert "numero_acta" not in alerts.columns and "numero_control" not in alerts.columns
    assert set(alerts["Incluida en conteo"]) == {"SÍ"}


def _kobo_payload(election_files):
    payload = yaml.safe_load(Path(election_files).read_text())
    payload["system"] = {"mode": "PRODUCTION", "data_source": "kobo"}
    payload["kobo"]["enabled"] = True
    Path(election_files).write_text(yaml.safe_dump(payload))


def _successful_fetch(config, candidates, secrets):
    raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
    return SimpleNamespace(
        submissions=raw, synchronized_at=datetime.now(timezone.utc),
        submission_count=1, asset_name="Proyecto de prueba", schema_report=SimpleNamespace(ok=True),
    )


def test_first_time_visitor_during_outage_sees_last_shared_synchronization(election_files, monkeypatch):
    from streamlit.testing.v1 import AppTest
    from src.kobo_client import KoboConnectionError

    _kobo_payload(election_files)
    monkeypatch.setenv("ELECTION_CONFIG", election_files)
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", _successful_fetch)
    first_visitor = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    assert any('class="uv-overview"' in element.value for element in first_visitor.get("html"))

    def fail(*args):
        raise KoboConnectionError("Detalle técnico privado token=secreto")
    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fail)
    dashboard_data._load_kobo_data.clear()
    # A brand-new session has no session_state of its own.
    new_visitor = AppTest.from_file(str(ROOT / "public_app.py"), default_timeout=15).run()
    assert not new_visitor.exception
    assert any('class="uv-overview"' in element.value for element in new_visitor.get("html"))
    assert any("pueden estar desactualizados" in warning.value for warning in new_visitor.warning)
    assert all("No hay una sincronización" not in error.value for error in new_visitor.error)
    assert any("No se pudo actualizar la información" in error.value for error in new_visitor.error)
    shown = "\n".join(
        [element.value for element in new_visitor.error]
        + [element.value for element in new_visitor.get("html")]
    )
    assert "Detalle técnico privado" not in shown and "secreto" not in shown


def test_shared_fallback_keeps_newest_download_and_follows_catalog_version(election_files):
    older = SimpleNamespace(synchronized_at=datetime(2027, 2, 15, 12, tzinfo=timezone.utc))
    newer = SimpleNamespace(synchronized_at=datetime(2027, 2, 15, 13, tzinfo=timezone.utc))
    dashboard_data.remember_kobo_result(election_files, "catalogo:rev1", newer)
    # A session still served from an older cache entry must not regress the fallback.
    dashboard_data.remember_kobo_result(election_files, "catalogo:rev2", older)
    assert dashboard_data.retained_kobo_result(election_files, "catalogo:rev3") is newer
    assert dashboard_data.retained_kobo_result(election_files, "otro-catalogo:rev1") is None


def test_catalog_version_is_cached_briefly_but_follows_file_changes(election_files, monkeypatch):
    config = load_config(election_files)
    first = dashboard_data.catalog_version(election_files)
    reads = []
    original = Path.read_bytes
    def counting(self):
        reads.append(self)
        return original(self)
    monkeypatch.setattr(Path, "read_bytes", counting)
    assert dashboard_data.catalog_version(election_files) == first
    # Unchanged catalogs/sources/photos are not re-hashed on every refresh tick;
    # only the administrative store (its revision must stay exact) is read.
    assert [path for path in reads if path.name != "isolated-admin-state.json"] == []
    monkeypatch.setattr(Path, "read_bytes", original)
    # Same size and preserved mtime: the ctime still changes on write.
    change_value(config.data_path("collectors"), "nombre", "Veedor X")
    assert dashboard_data.catalog_version(election_files) != first
