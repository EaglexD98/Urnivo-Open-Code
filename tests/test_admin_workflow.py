"""Injected administrative scenarios, isolated from public catalogs and submissions."""
import copy
import json
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
import yaml
from streamlit.testing.v1 import AppTest

from src import admin_actions as actions, admin_store as store, dashboard_data
from src.config import load_config
from src.data_loader import load_candidates, load_master, load_collectors, load_assignments
from src.incidents import numeric_incident_report
from src.metrics import election_totals
from src.processor import process_submissions
from tests.helpers import candidates_frame, master_frame, submission, submissions_frame, login_admin

ROOT = Path(__file__).resolve().parents[1]


def initial_state():
    return {"master": None, "decisions": {}, "history": []}


def ballot(sid, total, time="18:30:00", **changes):
    return submission(submission_id=sid, votos_candidato_01=str(total - 3), votos_candidato_02="0", total_sufragantes=str(total), hora_envio=time, **changes)


def process(*rows, state=None, master=None):
    master = master_frame() if master is None else master
    return process_submissions(master, submissions_frame(*rows), candidates_frame(), decisions=(state or {}).get("decisions", {}), corrections=(state or {}).get("corrections", {}))


def test_injected_duplicate_replacement_third_arrival_and_undo():
    first, second, third = ballot("1", 350), ballot("2", 349, "18:31:00"), ballot("3", 348, "18:32:00")
    pipeline = process(second, first)  # source listing order must not select the correction
    assert election_totals(pipeline.submissions)["total_contabilizado"] == 350
    assert pipeline.submissions.estado.tolist() == ["VALIDADA", "DUPLICADA"]
    assert pipeline.juntas.conflicto_duplicado.sum() == 1
    state = actions.choose_submission(initial_state(), pipeline.submissions, first["codigo_jrv"], pipeline.submissions.iloc[1].submission_key, actor="admin", reason="La segunda foto es correcta")
    corrected = process(first, second, state=state)
    assert election_totals(corrected.submissions)["total_contabilizado"] == 349
    assert corrected.submissions.estado.tolist() == ["DESCARTADA", "VALIDADA"]
    assert not corrected.juntas.conflicto_duplicado.any()
    actions.attach_effects(state, pipeline, corrected)
    assert any(alert["id"].startswith("duplicado:") for alert in state["history"][-1]["effects"]["resolved"])
    later = process(third, second, first, state=state)
    assert election_totals(later.submissions)["total_contabilizado"] == 349
    assert later.submissions.estado.tolist() == ["DESCARTADA", "VALIDADA", "DUPLICADA"]
    assert later.juntas.conflicto_duplicado.any()
    undone = actions.undo_event(state, state["history"][0]["id"], actor="admin", reason="Volver a revisar")
    assert election_totals(process(first, second, third, state=undone).submissions)["total_contabilizado"] == 350
    assert len(undone["history"]) == 2
    assert state["history"][0]["kind"] == "SELECCION"  # original never mutated


def test_correcting_register_resolves_only_excess_and_never_changes_ballots():
    master = master_frame(); master["electores"] = 350
    row = ballot("1", 353)
    row["total_sufragantes"] = "352"
    before = process(row, master=master)
    assert len(numeric_incident_report(before.submissions)) == 3
    master.loc[master.codigo_jrv == row["codigo_jrv"], "electores"] = 355
    after = process(row, master=master)
    report = numeric_incident_report(after.submissions)
    assert set(report.tipo) == {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}
    assert election_totals(before.submissions)["total_contabilizado"] == 353
    assert election_totals(after.submissions)["total_contabilizado"] == 353
    assert after.submissions.iloc[0].candidate_votes == before.submissions.iloc[0].candidate_votes


def test_selected_source_edit_is_detected_and_requires_reapproval():
    rows = [ballot("1", 350), ballot("2", 349, "18:31:00")]
    pipeline = process(*rows)
    state = actions.choose_submission(initial_state(), pipeline.submissions, rows[0]["codigo_jrv"], pipeline.submissions.iloc[1].submission_key, actor="admin", reason="Corregida")
    edited = copy.deepcopy(rows); edited[1]["votos_candidato_01"] = "345"; edited[1]["total_sufragantes"] = "348"
    changed = process(*edited, state=state)
    assert changed.juntas.decision_desactualizada.any()
    assert election_totals(changed.submissions)["total_contabilizado"] == 0
    state = actions.choose_submission(state, changed.submissions, rows[0]["codigo_jrv"], changed.submissions.iloc[1].submission_key, actor="admin", reason="Revisada modificación en origen")
    assert election_totals(process(*edited, state=state).submissions)["total_contabilizado"] == 348


@pytest.mark.parametrize("value", [-1, 1.5, 0, float("inf"), "texto", 10 ** 20])
def test_register_rejects_invalid_electorate(value):
    master = master_frame(); master["electores"] = value
    with pytest.raises(ValueError):
        actions.validate_master(master)


def test_order_uses_server_time_numeric_tiebreak_and_ecuador_timezone():
    first, second = ballot("9", 350), ballot("10", 349)
    for row in [first, second]:
        row["kobo_submission_time"] = "2026-11-09T00:05:00Z"
    pipeline = process(second, first)
    assert pipeline.submissions.submission_id.tolist() == ["9", "10"]
    assert pipeline.submissions.iloc[0].recibido_ecuador == "08/11/2026 19:05:00"
    assert pipeline.submissions.codigo_reporte.nunique() == 2
    again = process(first, second)
    assert pipeline.submissions.codigo_reporte.tolist() == again.submissions.codigo_reporte.tolist()


def test_persistent_state_survives_new_store_and_cas_rejects_stale_admin(tmp_path):
    path = tmp_path / "state.json"
    backend = store.FileStore(path)
    root, revision = backend.read()
    root["elections"]["test"] = initial_state()
    next_revision = backend.write(root, revision)
    restored, fresh = store.FileStore(path).read()
    assert restored == root and fresh == next_revision
    with pytest.raises(store.StoreConflict):
        backend.write(store.empty_state(), revision)
    assert backend.read()[0] == root


def test_undo_refuses_overwriting_later_selection():
    pipeline = process(ballot("1", 350), ballot("2", 349, "18:31:00"))
    state = actions.choose_submission(initial_state(), pipeline.submissions, "EJM-R01-J001-M", pipeline.submissions.iloc[0].submission_key, actor="admin", reason="Primera revisión")
    later = actions.choose_submission(state, pipeline.submissions, "EJM-R01-J001-M", pipeline.submissions.iloc[1].submission_key, actor="admin", reason="Segunda revisión")
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(later, state["history"][0]["id"], actor="admin", reason="Intentar reversión vieja")


@pytest.fixture
def isolated_election(tmp_path, monkeypatch):
    # AppTest has no data_editor widget adapter. Emulate the browser sending
    # the editor's accumulated delta alongside other widget values on reruns.
    from streamlit.testing.v1 import element_tree
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    get_widget_state = element_tree.get_widget_state

    def widget_state(node):
        if isinstance(node, element_tree.Dataframe) and node.proto.id:
            return WidgetState(id=node.proto.id, string_value=json.dumps(node.root.session_state[node.proto.id]))
        return get_widget_state(node)

    monkeypatch.setattr(element_tree, "get_widget_state", widget_state)
    payload = yaml.safe_load((ROOT / "config/election.yaml").read_text())
    # Retain explicit coverage of the optional register validation workflow.
    payload["validation"]["check_reference_register"] = True
    for key, value in payload["data"].items():
        payload["data"][key] = str(ROOT / value)
    payload["data"]["submissions"] = str(tmp_path / "injected.csv")
    config_dir = tmp_path / "config"; config_dir.mkdir()
    path = config_dir / "election.yaml"; path.write_text(yaml.safe_dump(payload))
    pd.DataFrame([submission(candidate_count=9, submission_id="1", usuario_recolector="delegado_norte")]).to_csv(tmp_path / "injected.csv", index=False)
    monkeypatch.setenv("ELECTION_CONFIG", str(path))
    monkeypatch.setenv("URNIVO_ADMIN_STORE_PATH", str(tmp_path / "admin-state.json"))
    st.cache_data.clear()
    yield path
    st.cache_data.clear()


def test_dashboard_invalidates_after_saved_padron_and_preserves_public_source(isolated_election):
    path = str(isolated_election)
    config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(path)
    before = dashboard_data.load_csv_data(path, 1)
    root, revision = store.snapshot()
    state = store.election_state(config, root)
    edited = master.copy(); edited.loc[0, "electores"] = 355
    proposed = actions.change_master(state, master, edited, config, candidates, collectors, assignments, actor="admin", reason="Padrón verificado")
    old_version = dashboard_data.catalog_version(path)
    store.save_election(config, proposed, expected=revision)
    assert old_version != dashboard_data.catalog_version(path)
    loaded = dashboard_data.load_catalogs(path)[1]
    assert loaded.iloc[0].electores == 355
    assert actions.totals(loaded)["electores"] == 8522
    assert pd.read_csv(ROOT / "data/resultados_preparacion.csv").empty
    assert election_totals(before.submissions) == election_totals(dashboard_data.load_csv_data(path, 1).submissions)
    production = copy.deepcopy(config)
    from dataclasses import replace
    production = replace(config, system=replace(config.system, mode="PRODUCTION"))
    assert store.election_state(production)["master"] is None


def test_admin_direct_save_undo_and_backup_are_usable(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any(tab.label == "Mesas y recintos" for tab in app.tabs)
    assert admin_button(app, "Guardar cambios").disabled
    assert not any(button.label == "Comprobar cambios" for button in app.button)
    # Edit through the same widget state sent by Streamlit's data editor.
    editor_key = next(key for key in app.session_state.filtered_state if key.startswith("padron_editor:"))
    app.session_state[editor_key] = {"edited_rows": {0: {"electores": 355}}, "added_rows": [], "deleted_rows": []}
    app.text_input(key="padron_reason").set_value("Padrón confirmado por prueba").run()
    next(button for button in app.button if button.label == "Guardar cambios").click().run()
    assert not app.exception
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 355
    app.text_input(key="undo_reason").set_value("Revertir prueba")
    next(button for button in app.button if button.label == "Revisar reversión").click().run()
    assert not app.exception
    app.text_input(key="undo_reason").set_value("Restaurar padrón de prueba").run()
    assert not any(button.label == "Guardar reversión revisada" for button in app.button)
    admin_button(app, "Revisar reversión").click().run()
    next(button for button in app.button if button.label == "Guardar reversión revisada").click().run()
    assert not app.exception
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 350
    assert len(store.election_state(load_config(isolated_election))["history"]) == 2


def admin_button(app, label):
    return next(button for button in app.button if button.label == label)


def edit_padron(app, *, rows=None, added=None, deleted=None):
    key = next(key for key in app.session_state.filtered_state if key.startswith("padron_editor:")
               and key.endswith(f":{app.session_state.filtered_state.get('padron_editor_nonce', 0)}"))
    app.session_state[key] = {"edited_rows": rows or {}, "added_rows": added or [], "deleted_rows": deleted or []}


def test_padron_saves_latest_cells_and_reason_in_one_click(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    edit_padron(app, rows={0: {"electores": 355}})
    app.run()
    assert not admin_button(app, "Guardar cambios").disabled
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 350
    # Missing reason gives a useful error without writing anything.
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert any("motivo" in error.value for error in app.error)
    assert store.election_state(load_config(isolated_election))["history"] == []
    app.text_input(key="padron_reason").set_value("Cifra oficial").run()
    edit_padron(app, rows={0: {"electores": 360}})
    app.text_input(key="padron_reason").set_value("Cifra oficial actualizada").run()
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 360
    event = store.election_state(load_config(isolated_election))["history"][-1]
    assert event["reason"] == "Cifra oficial actualizada"
    assert app.text_input(key="padron_reason").value == ""
    assert admin_button(app, "Guardar cambios").disabled


def test_direct_save_keeps_edits_when_storage_fails(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    edit_padron(app, rows={0: {"electores": 360}})
    app.text_input(key="padron_reason").set_value("Padrón oficial").run()
    real_save = store.save_election

    def fail_save(*args, **kwargs):
        raise store.StoreError("No se pudo guardar el cambio.")

    monkeypatch.setattr(store, "save_election", fail_save)
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert any("No se pudo guardar" in error.value for error in app.error)
    assert not any("Cambio guardado" in message.value for message in app.success)
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 350
    assert app.text_input(key="padron_reason").value == "Padrón oficial"
    monkeypatch.setattr(store, "save_election", real_save)
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 360


def test_batch_preserves_manual_edits_and_discard_restores_saved_values(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    master = dashboard_data.load_catalogs(str(isolated_election))[1]
    edit_padron(app, rows={0: {"direccion": "Dirección corregida"}})
    app.run()
    app.multiselect(key="padron_batch_codes").set_value(master.codigo_jrv.iloc[:2].tolist())
    app.number_input(key="padron_batch_value").set_value(360).run()
    admin_button(app, "Actualizar filas seleccionadas").click().run()
    app.text_input(key="padron_reason").set_value("Padrón oficial").run()
    assert dashboard_data.load_catalogs(str(isolated_election))[1].equals(master)
    admin_button(app, "Descartar cambios pendientes").click().run()
    assert not app.exception
    assert admin_button(app, "Guardar cambios").disabled
    assert admin_button(app, "Descartar cambios pendientes").disabled
    assert app.text_input(key="padron_reason").value == ""
    # Repeat the batch and verify a single save retains both kinds of edit.
    edit_padron(app, rows={0: {"direccion": "Dirección corregida"}})
    app.run()
    admin_button(app, "Actualizar filas seleccionadas").click().run()
    app.text_input(key="padron_reason").set_value("Padrón oficial").run()
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    saved = dashboard_data.load_catalogs(str(isolated_election))[1]
    assert saved.iloc[0].direccion == "Dirección corregida"
    assert saved.electores.iloc[:2].tolist() == [360, 360]


def test_editor_does_not_reapply_deleted_or_added_rows_on_rerun(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    master = dashboard_data.load_catalogs(str(isolated_election))[1]
    # Invalid deletion must not remove anything, even after multiple reruns.
    edit_padron(app, deleted=[0])
    app.run()
    app.text_input(key="padron_reason").set_value("Intento de eliminar").run()
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert any("No elimine JRV" in error.value for error in app.error)
    assert dashboard_data.load_catalogs(str(isolated_election))[1].equals(master)
    admin_button(app, "Descartar cambios pendientes").click().run()
    new = master.iloc[0].to_dict()
    new.update(codigo_jrv="EJM-R01-J014-M", numero_junta="014", electores=355)
    edit_padron(app, added=[new])
    app.run()
    app.text_input(key="padron_reason").set_value("Nueva junta").run()
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    assert len(dashboard_data.load_catalogs(str(isolated_election))[1]) == len(master) + 1



def test_admin_duplicate_resolution_updates_current_results(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    rows = [submission(candidate_count=9, submission_id="1", usuario_recolector="delegado_norte"),
            submission(candidate_count=9, submission_id="2", usuario_recolector="delegado_norte", hora_envio="18:31:00")]
    rows[1]["votos_candidato_01"] = "15"; rows[1]["total_sufragantes"] = str(int(rows[1]["total_sufragantes"]) + 5)
    pd.DataFrame(rows).to_csv(config.data_path("submissions"), index=False)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any("llegaron 2 envíos" in expander.label for expander in app.expander)
    admin_button(app, "Usar envío 2").click().run()
    assert not app.exception
    assert not any(button.label.startswith("Usar envío") for button in app.button)
    assert store.election_state(config)["history"][-1]["kind"] == "SELECCION"
    updated = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert updated.submissions.estado.tolist() == ["DESCARTADA", "VALIDADA"]
    assert updated.submissions.incluida_en_conteo.tolist() == [False, True]
    assert not updated.juntas.conflicto_duplicado.any()
    assert election_totals(updated.submissions)["total_contabilizado"] == sum(range(10, 19)) + 3 + 5


def test_github_storage_handles_cas_and_keeps_secrets_out_of_errors():
    class Response:
        ok = True
        status_code = 200
        def __init__(self, value):
            self.value = value
        def json(self):
            return self.value
    class Session:
        def __init__(self):
            self.headers = {}; self.revision = "initial"; self.value = store.empty_state()
        def request(self, method, url, **kwargs):
            import base64
            if method == "GET":
                return Response({"content": base64.b64encode(store.encode(self.value)).decode(), "sha": self.revision})
            if kwargs["json"]["sha"] != self.revision:
                response = Response({}); response.ok = False; response.status_code = 409; return response
            self.value = json.loads(base64.b64decode(kwargs["json"]["content"]))
            self.revision = "next"
            return Response({"content": {"sha": self.revision}})
    session = Session()
    backend = store.GitHubStore("test/private", "state", "secret-token", session=session)
    state, revision = backend.read()
    state["elections"]["test"] = initial_state()
    assert backend.write(state, revision) == "next"
    assert backend.read()[0] == state
    with pytest.raises(store.StoreConflict) as caught:
        backend.write(state, revision)
    assert "secret-token" not in str(caught.value)


def test_add_and_deactivate_jrv_update_derived_totals_without_deletion(isolated_election):
    config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
    state = initial_state()
    new = master.iloc[0].to_dict(); new.update(codigo_jrv="EJM-R01-J014-M", numero_junta="014", electores=355)
    proposed_master = pd.concat([master, pd.DataFrame([new])], ignore_index=True)
    proposed = actions.change_master(state, master, proposed_master, config, candidates, collectors, assignments, actor="admin", reason="Junta adicional confirmada")
    effective = actions.effective_master(master, proposed)
    assert actions.totals(effective)["juntas"] == 26
    assert actions.totals(effective)["electores"] == 8872
    effective.loc[effective.codigo_jrv == new["codigo_jrv"], "activa"] = False
    changed = actions.change_master(proposed, master, effective, config, candidates, collectors, assignments, actor="admin", reason="Retirar junta provisional")
    assert actions.totals(actions.effective_master(master, changed))["juntas"] == 25
    with pytest.raises(ValueError, match="desactívelas"):
        actions.change_master(changed, master, master, config, candidates, collectors, assignments, actor="admin", reason="Eliminar fila")


def test_large_remote_state_reads_immutable_blob_instead_of_mutable_branch():
    import base64
    class Response:
        ok = True
        status_code = 200
        def __init__(self, value): self.value = value
        def json(self): return self.value
    class Session:
        def __init__(self): self.headers = {}; self.urls = []
        def request(self, method, url, **kwargs):
            self.urls.append(url)
            if "/git/blobs/" in url:
                return Response({"sha": "blob123", "content": base64.b64encode(store.encode(store.empty_state())).decode()})
            return Response({"encoding": "none", "sha": "blob123", "content": ""})
    session = Session()
    backend = store.GitHubStore("test/private", "state", "secret-token", session=session)
    assert backend.read() == (store.empty_state(), "blob123")
    assert session.urls[-1].endswith("/git/blobs/blob123")


def acta_setup(path, rows=None):
    config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(str(path))
    raw = pd.read_csv(config.data_path("submissions")) if rows is None else pd.DataFrame(rows)

    def run(state):
        return process_submissions(
            actions.effective_master(master, state), raw, candidates,
            validation_settings=config.validation, collectors=collectors, assignments=assignments,
            decisions=state.get("decisions", {}), corrections=state.get("corrections", {}),
        )

    def correct(state, pipeline, *, index=0, updates=None, electores=None, reason="Foto verificada"):
        row = pipeline.submissions.iloc[index]
        values = {field: row[field] for field in actions.acta_fields(candidates)}
        current_master = actions.effective_master(master, state)
        current_electors = int(current_master.loc[current_master.codigo_jrv == row.codigo_jrv, "electores"].iloc[0])
        if pd.isna(values["ausentes"]) and "ausentes" not in (updates or {}):
            values["ausentes"] = max(0, current_electors - int(row.total_sufragantes))
        values.update(updates or {})
        return actions.correct_acta(
            state, master, pipeline, candidates, config, collectors, assignments,
            row.submission_key, values, current_electors if electores is None else electores,
            actor="admin", reason=reason,
        )

    return master, raw, run, correct


def test_correct_acta_updates_all_values_register_audit_and_undo(isolated_election):
    master, raw, run, correct = acta_setup(isolated_election)
    source = raw.copy(deep=True)
    initial = initial_state()
    before = run(initial)
    updates = {f"votos_candidato_{index:02d}": index for index in range(1, 10)}
    updates.update(votos_blancos=3, votos_nulos=2, total_sufragantes=50, ausentes=305)
    state = correct(initial, before, updates=updates, electores=355)
    after = run(state)
    assert election_totals(after.submissions)["total_contabilizado"] == 50
    assert after.submissions.iloc[0].estado == "VALIDADA"
    assert after.submissions.iloc[0].corregida
    assert actions.effective_master(master, state).iloc[0].electores == 355
    for field, value in updates.items():
        assert after.submissions.iloc[0][field] == value
    event = state["history"][-1]
    assert event["kind"] == "ACTA" and event["actor"] == "admin"
    assert event["before"]["electores"] == 350
    assert event["after"]["values"] == updates
    assert event["after"]["electores"] == 355
    assert initial == initial_state()
    assert raw.equals(source) and after.source_submissions.equals(source)
    undone = actions.undo_event(state, event["id"], actor="admin", reason="Restaurar acta")
    restored = run(undone)
    assert election_totals(restored.submissions) == election_totals(before.submissions)
    assert actions.effective_master(master, undone).iloc[0].electores == 350
    assert not restored.submissions.iloc[0].corregida


def test_corrected_duplicates_keep_one_count_and_existing_selection(isolated_election):
    rows = [submission(candidate_count=9, submission_id=str(index), usuario_recolector="delegado_norte", hora_envio=f"18:3{index}:00") for index in range(1, 4)]
    master, raw, run, correct = acta_setup(isolated_election, rows[:2])
    before = run(initial_state())
    original_total = election_totals(before.submissions)["total_contabilizado"]
    # Correcting the second report doesn't select it or clear the duplicate alert.
    state = correct(initial_state(), before, index=1, updates={"votos_candidato_01": 11})
    updated = run(state)
    assert election_totals(updated.submissions)["total_contabilizado"] == original_total
    assert updated.submissions.incluida_en_conteo.sum() == 1
    assert updated.juntas.conflicto_duplicado.any()
    state = actions.choose_submission(state, updated.submissions, rows[0]["codigo_jrv"], updated.submissions.iloc[1].submission_key, actor="admin", reason="Segunda foto válida")
    selected = run(state)
    assert election_totals(selected.submissions)["total_contabilizado"] == original_total + 1
    state = correct(state, selected, index=1, updates={"votos_candidato_01": 12})
    again = run(state)
    assert election_totals(again.submissions)["total_contabilizado"] == original_total + 2
    assert not again.juntas.conflicto_duplicado.any()
    assert not again.submissions.decision_desactualizada.any()
    # A third arrival still creates a new conflict without replacing the selection.
    raw.loc[len(raw)] = pd.Series(rows[2])
    third = run(state)
    assert third.juntas.conflicto_duplicado.any()
    assert third.submissions.incluida_en_conteo.sum() == 1
    assert election_totals(third.submissions)["total_contabilizado"] == original_total + 2


def test_source_edit_suspends_correction_until_explicit_save(isolated_election):
    _, raw, run, correct = acta_setup(isolated_election)
    state = correct(initial_state(), run(initial_state()), updates={"votos_candidato_01": 11})
    assert run(state).submissions.iloc[0].corregida
    raw.loc[0, "votos_candidato_01"] = 12
    changed = run(state)
    assert changed.submissions.iloc[0].correccion_desactualizada
    assert not changed.submissions.iloc[0].corregida
    assert not changed.submissions.iloc[0].incluida_en_conteo
    assert "original cambió" in changed.submissions.iloc[0].motivos_validacion
    assert election_totals(changed.submissions)["total_contabilizado"] == 0
    state = correct(state, changed, updates={"votos_candidato_01": 13})
    assert not run(state).submissions.iloc[0].correccion_desactualizada
    assert run(state).submissions.iloc[0].incluida_en_conteo


def test_older_duplicate_decisions_accept_legacy_float_fingerprints():
    rows = [ballot("1", 350), ballot("2", 349, "18:31:00")]
    rows[1]["votos_candidato_01"] = "ilegible"
    pipeline = process(*rows)
    first = pipeline.submissions.iloc[0]
    assert str(first.votos_candidato_01).endswith(".0")
    state = actions.choose_submission(initial_state(), pipeline.submissions, first.codigo_jrv, first.submission_key, actor="admin", reason="Foto válida")
    decision = state["decisions"][first.codigo_jrv]
    decision["selected_fingerprint"] = actions.submission_fingerprint(first, legacy=True)
    decision["known"] = {row.submission_key: actions.submission_fingerprint(row._asdict(), legacy=True) for row in pipeline.submissions.itertuples()}
    after = process(*rows, state=state)
    assert after.submissions.iloc[0].incluida_en_conteo
    assert not after.submissions.decision_desactualizada.any()
    assert not after.juntas.conflicto_duplicado.any()


@pytest.mark.parametrize("value", [-1, 1.5, float("inf"), "texto", None, True, 10 ** 20])
def test_acta_rejects_invalid_votes(isolated_election, value):
    _, _, run, correct = acta_setup(isolated_election)
    with pytest.raises(ValueError, match="enteros"):
        correct(initial_state(), run(initial_state()), updates={"votos_candidato_01": value})


def test_correction_cannot_bypass_authorization_or_missing_photo(isolated_election):
    _, raw, run, correct = acta_setup(isolated_election)
    raw.loc[0, "usuario_recolector"] = "desconocido"
    with pytest.raises(ValueError, match="autorización"):
        correct(initial_state(), run(initial_state()))
    raw.loc[0, "usuario_recolector"] = "delegado_norte"
    raw.loc[0, "foto_acta"] = ""
    state = correct(initial_state(), run(initial_state()), updates={"votos_candidato_01": 11})
    assert not run(state).submissions.iloc[0].incluida_en_conteo


def test_acta_undo_refuses_later_edits_to_votes_or_register(isolated_election):
    master, _, run, correct = acta_setup(isolated_election)
    first = correct(initial_state(), run(initial_state()), electores=355)
    second = correct(first, run(first), updates={"votos_candidato_01": 11})
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(second, first["history"][0]["id"], actor="admin", reason="Intento")
    later_master = copy.deepcopy(first)
    later_master["master"][0]["electores"] = 360
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(later_master, first["history"][0]["id"], actor="admin", reason="Intento")


def save_button(app):
    return next(button for button in app.button if button.label == "Guardar corrección" and button.key.startswith(("acta:", "acta-any:")))


def acta_input(app, field, prefix="acta:"):
    return next(widget for widget in app.number_input if widget.key.startswith(prefix) and widget.key.endswith(":" + field))


def test_alert_editor_saves_votes_and_register_and_resolves_alert(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    raw = pd.read_csv(config.data_path("submissions"))
    raw.loc[0, "total_sufragantes"] = 10
    raw.to_csv(config.data_path("submissions"), index=False)
    original_bytes = config.data_path("submissions").read_bytes()
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any(tab.label == "Alertas" for tab in app.tabs)
    assert any("votos 129 ≠ votantes 10" in expander.label for expander in app.expander)
    for index in range(1, 10):
        acta_input(app, f"votos_candidato_{index:02d}").set_value(index)
    acta_input(app, "votos_blancos").set_value(3)
    acta_input(app, "votos_nulos").set_value(2)
    acta_input(app, "total_sufragantes").set_value(50)
    acta_input(app, "ausentes").set_value(305)
    acta_input(app, "electores").set_value(355)
    reason = next(widget for widget in app.text_input if widget.key and widget.key.startswith("acta:") and widget.key.endswith(":reason"))
    reason.set_value("Transcripción cotejada con la foto")
    app.run()  # Commit pending widget edits before checking the enabled save button.
    save_button(app).click().run()
    assert not app.exception
    saved = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert election_totals(saved.submissions)["total_contabilizado"] == 50
    assert saved.submissions.iloc[0].estado == "VALIDADA"
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 355
    assert config.data_path("submissions").read_bytes() == original_bytes
    event = store.election_state(config)["history"][-1]
    assert event["reason"] == "Transcripción cotejada con la foto"
    assert event["effects"]["resolved"]
    assert not any(button.key and button.key.startswith("acta:") for button in app.button)  # resolved alert leaves the queue
    assert any("no hay alertas pendientes" in message.value for message in app.success)
    assert acta_input(app, "votos_candidato_01", prefix="acta-any:").value == 1
    assert acta_input(app, "ausentes", prefix="acta-any:").value == 305
    app.text_input(key="undo_reason").set_value("Restaurar cifras anteriores")
    admin_button(app, "Revisar reversión").click().run()
    admin_button(app, "Guardar reversión revisada").click().run()
    assert not app.exception
    restored = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert restored.submissions.iloc[0].total_sufragantes == 10
    assert restored.submissions.iloc[0].votos_candidato_01 == 10
    assert dashboard_data.load_catalogs(str(isolated_election))[1].iloc[0].electores == 350


def test_control_alert_opens_acta_correction_dialog(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    raw = pd.read_csv(config.data_path("submissions"))
    raw.loc[0, "total_sufragantes"] = 10
    raw.to_csv(config.data_path("submissions"), index=False)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    admin_button(app, "Corregir acta seleccionada").click().run()
    assert not app.exception
    acta_input(app, "total_sufragantes", prefix="acta-dialog:").set_value(129)
    acta_input(app, "ausentes", prefix="acta-dialog:").set_value(221)
    reason = next(widget for widget in app.text_input if widget.key and widget.key.startswith("acta-dialog:") and widget.key.endswith(":reason"))
    reason.set_value("Firmas verificadas")
    admin_button(app, "Corregir acta seleccionada").click().run()
    save = next(widget for widget in app.button if widget.key and widget.key.startswith("acta-dialog:") and widget.key.endswith(":save"))
    # AppTest starts a full script run for every interaction; a browser reruns
    # the existing dialog fragment. Keep the opener active to submit that UI.
    admin_button(app, "Corregir acta seleccionada").click()
    save.click().run()
    assert not app.exception
    saved = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert saved.submissions.iloc[0].total_sufragantes == 129
    assert saved.submissions.iloc[0].estado == "VALIDADA"


@pytest.mark.parametrize("broken,fix,electors,before_count,after_count", [
    ({"votos_candidato_01": ""}, {"votos_candidato_01": 10, "ausentes": 221}, 350, 0, 129),
    ({"votos_candidato_09": "texto"}, {"votos_candidato_09": 18, "ausentes": 221}, 350, 0, 129),
    ({"votos_candidato_01": -1}, {"votos_candidato_01": 10, "ausentes": 221}, 350, 0, 129),
    ({"votos_candidato_01": 1.5}, {"votos_candidato_01": 10, "ausentes": 221}, 350, 0, 129),
    ({"votos_blancos": "texto"}, {"votos_blancos": 2, "ausentes": 221}, 350, 0, 129),
    ({"votos_nulos": -1}, {"votos_nulos": 1, "ausentes": 221}, 350, 0, 129),
    ({"total_sufragantes": ""}, {"total_sufragantes": 129, "ausentes": 221}, 350, 0, 129),
    ({"total_sufragantes": 128}, {"total_sufragantes": 129, "ausentes": 221}, 350, 129, 129),
    ({"votos_candidato_01": 232, "total_sufragantes": 351}, {"ausentes": 4}, 355, 351, 351),
    ({"votos_candidato_01": 231, "total_sufragantes": 351}, {"total_sufragantes": 350, "ausentes": 0}, 350, 350, 350),
    ({"votos_candidato_01": 181, "total_sufragantes": 300, "ausentes": 49}, {"ausentes": 50}, 350, 300, 300),
    ({"ausentes": "texto"}, {"ausentes": 221}, 350, 0, 129),
], ids=["candidato-vacio", "ultimo-candidato-texto", "candidato-negativo", "candidato-decimal",
        "blancos-invalidos", "nulos-negativos", "firmas-vacias", "votos-no-coinciden-con-firmas",
        "exceso-resuelto-con-padron", "firmas-superan-padron", "ausentes-no-cuadran", "ausentes-invalidos"])
def test_fault_correction_lifecycle(isolated_election, broken, fix, electors, before_count, after_count):
    source = submission(candidate_count=9, submission_id="1", usuario_recolector="delegado_norte", **broken)
    master, raw, run, correct = acta_setup(isolated_election, [source])
    before = run(initial_state())
    assert before.submissions.iloc[0].validation_errors
    assert election_totals(before.submissions)["total_contabilizado"] == before_count
    proposed = correct(initial_state(), before, updates=fix, electores=electors)
    after = run(proposed)
    actions.attach_effects(proposed, before, after)
    assert after.submissions.iloc[0].estado == "VALIDADA"
    assert after.submissions.iloc[0].validation_errors == []
    assert numeric_incident_report(after.submissions).empty
    assert election_totals(after.submissions)["total_contabilizado"] == after_count
    assert after.submissions.incluida_en_conteo.sum() == 1
    assert proposed["history"][-1]["effects"]["resolved"]
    # A fresh store read and processing run must retain the same corrected state.
    config = load_config(isolated_election)
    root, revision = store.snapshot()
    store.save_election(config, proposed, expected=revision)
    restored = run(store.election_state(config))
    assert election_totals(restored.submissions) == election_totals(after.submissions)
    assert restored.submissions.iloc[0].validation_errors == []
    assert raw.iloc[0].to_dict() == source


def test_partial_correction_does_not_hide_remaining_alerts(isolated_election):
    row = submission(candidate_count=9, submission_id="1", usuario_recolector="delegado_norte",
                     votos_candidato_01=232, total_sufragantes=350, ausentes=0)
    _, _, run, correct = acta_setup(isolated_election, [row])
    before = run(initial_state())
    state = correct(initial_state(), before, electores=355, updates={"ausentes": 5})
    after = run(state)
    kinds = set(numeric_incident_report(after.submissions).tipo)
    assert kinds == {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}
    assert after.submissions.iloc[0].estado == "OBSERVADA"
    assert election_totals(after.submissions)["total_contabilizado"] == 351
    final = correct(state, after, updates={"total_sufragantes": 351, "ausentes": 4})
    assert run(final).submissions.iloc[0].estado == "VALIDADA"


def test_acta_storage_failure_preserves_fields_without_success_notice(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    acta_input(app, "votos_candidato_01", prefix="acta-any:").set_value(11)
    reason = next(widget for widget in app.text_input if widget.key and widget.key.startswith("acta-any:") and widget.key.endswith(":reason"))
    reason.set_value("Corrección de transcripción")
    real_save = store.save_election

    def fail(*args, **kwargs):
        raise store.StoreError("Almacenamiento sin conexión; cambio no guardado.")

    monkeypatch.setattr(store, "save_election", fail)
    app.run()  # Commit pending widget edits before checking the enabled save button.
    save_button(app).click().run()
    assert not app.exception
    assert any("sin conexión" in error.value for error in app.error)
    assert not any("Cambio guardado" in notice.value for notice in app.success)
    assert store.election_state(load_config(isolated_election))["history"] == []
    assert acta_input(app, "votos_candidato_01", prefix="acta-any:").value == 11
    monkeypatch.setattr(store, "save_election", real_save)
    app.run()  # Commit pending widget edits before checking the enabled save button.
    save_button(app).click().run()
    assert not app.exception
    assert store.election_state(load_config(isolated_election))["history"][-1]["kind"] == "ACTA"


def test_undo_does_not_erase_newer_correction_that_returned_to_same_values(isolated_election):
    _, _, run, correct = acta_setup(isolated_election)
    first = correct(initial_state(), run(initial_state()), updates={"votos_candidato_01": 11})
    second = correct(first, run(first), updates={"votos_candidato_01": 12})
    third = correct(second, run(second), updates={"votos_candidato_01": 11})
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(third, first["history"][0]["id"], actor="admin", reason="Reversión antigua")


def test_large_source_number_does_not_crash_acta_editor(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    raw = pd.read_csv(config.data_path("submissions"))
    raw.loc[0, "votos_candidato_01"] = 10 ** 17
    raw.to_csv(config.data_path("submissions"), index=False)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert acta_input(app, "votos_candidato_01").value is None
    pipeline = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert not pipeline.submissions.iloc[0].incluida_en_conteo


def test_kobo_outage_after_acta_save_reprocesses_last_source(isolated_election, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from src.data_loader import load_submissions
    from src.kobo_client import KoboConnectionError

    payload = yaml.safe_load(isolated_election.read_text())
    payload["system"] = {"mode": "PRODUCTION", "data_source": "kobo"}
    payload["kobo"]["enabled"] = True
    isolated_election.write_text(yaml.safe_dump(payload))

    def fetch(config, candidates, secrets):
        raw = load_submissions(source="csv", candidates=candidates, csv_path=config.data_path("submissions"))
        return SimpleNamespace(submissions=raw, synchronized_at=datetime.now(timezone.utc),
                               submission_count=1, asset_name="Prueba", schema_report=SimpleNamespace(ok=True))

    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fetch)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    acta_input(app, "votos_candidato_01", prefix="acta-any:").set_value(11)
    acta_input(app, "total_sufragantes", prefix="acta-any:").set_value(130)
    acta_input(app, "ausentes", prefix="acta-any:").set_value(220)
    reason = next(widget for widget in app.text_input if widget.key and widget.key.startswith("acta-any:") and widget.key.endswith(":reason"))
    reason.set_value("Foto cotejada")

    def fail(*args):
        raise KoboConnectionError("Sin conexión durante el guardado")

    monkeypatch.setattr(dashboard_data, "load_kobo_submissions", fail)
    app.run()  # Commit pending widget edits before checking the enabled save button.
    save_button(app).click().run()
    assert not app.exception
    assert app.metric
    assert acta_input(app, "votos_candidato_01", prefix="acta-any:").value == 11
    assert any("última sincronización conservada" in caption.value for caption in app.caption)
    assert store.election_state(load_config(isolated_election))["history"][-1]["kind"] == "ACTA"


def test_undo_selection_rejects_later_choice_even_after_returning_to_original():
    pipeline = process(ballot("1", 350), ballot("2", 349, "18:31:00"))
    first, second = pipeline.submissions.submission_key.tolist()
    def choose(state, key):
        return actions.choose_submission(state, pipeline.submissions, "EJM-R01-J001-M", key, actor="admin", reason="Foto revisada")
    original = choose(initial_state(), first)
    returned = choose(choose(original, second), first)
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(returned, original["history"][0]["id"], actor="admin", reason="Revertir elección antigua")


def test_undo_register_rejects_later_changes_even_when_values_match(isolated_election):
    config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
    def change(state, value):
        proposed_master = master.copy()
        proposed_master.loc[0, "electores"] = value
        return actions.change_master(state, master, proposed_master, config, candidates, collectors, assignments, actor="admin", reason="Padrón revisado")
    original = change(initial_state(), 355)
    returned = change(change(original, 360), 355)
    with pytest.raises(ValueError, match="posteriores"):
        actions.undo_event(returned, original["history"][0]["id"], actor="admin", reason="Revertir padrón antiguo")


def test_acta_undo_preserves_later_address_correction(isolated_election):
    master, _, run, correct = acta_setup(isolated_election)
    config, _, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
    corrected = correct(initial_state(), run(initial_state()), electores=355)
    updated_master = actions.effective_master(master, corrected)
    updated_master.loc[0, "direccion"] = "Dirección oficial corregida"
    later = actions.change_master(corrected, master, updated_master, config, candidates, collectors, assignments, actor="admin", reason="Corregir dirección")
    undone = actions.undo_event(later, corrected["history"][0]["id"], actor="admin", reason="Revertir cifras del acta")
    assert actions.effective_master(master, undone).iloc[0].electores == 350
    assert actions.effective_master(master, undone).iloc[0].direccion == "Dirección oficial corregida"


def test_concurrent_admin_save_during_load_restarts_with_coherent_data(isolated_election, monkeypatch):
    real_load = dashboard_data.load_csv_data
    changed = []
    def concurrent_load(*args):
        pipeline = real_load(*args)
        if not changed:
            changed.append(True)
            config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
            root, revision = store.snapshot()
            proposed_master = master.copy()
            proposed_master.loc[0, "electores"] = 355
            proposed = actions.change_master(store.election_state(config, root), master, proposed_master, config, candidates, collectors, assignments, actor="otro-admin", reason="Guardado concurrente")
            store.save_election(config, proposed, expected=revision)
        return pipeline
    monkeypatch.setattr(dashboard_data, "load_csv_data", concurrent_load)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert changed
    assert any(metric.label == "Total electores" and metric.value == "8.522" for metric in app.metric)
    assert not any("cambios más recientes" in warning.value for warning in app.warning)


def test_remote_timeout_after_accepted_write_does_not_claim_nothing_saved():
    import base64
    import requests
    class Response:
        ok, status_code = True, 200
        def __init__(self, value): self.value = value
        def json(self): return self.value
    class Session:
        def __init__(self):
            self.headers = {}
            self.value = store.empty_state()
            self.revision = "initial"
        def request(self, method, url, **kwargs):
            if method == "GET":
                return Response({"content": base64.b64encode(store.encode(self.value)).decode(), "sha": self.revision})
            self.value = json.loads(base64.b64decode(kwargs["json"]["content"]))
            self.revision = "saved"
            raise requests.Timeout("Private request details")
    session = Session()
    backend = store.GitHubStore("test/private", "state", "test-secret", session=session)
    root, revision = backend.read()
    root["elections"]["test"] = initial_state()
    with pytest.raises(store.StoreError, match="confirmar el guardado") as error:
        backend.write(root, revision)
    assert "Private request details" not in str(error.value)
    assert backend.read()[0] == root


def test_failed_save_invalidates_cached_remote_state(isolated_election, monkeypatch):
    from unittest.mock import Mock
    config = load_config(isolated_election)
    backend = store.FileStore(config.project_root / "state-failure.json")
    monkeypatch.setattr(store, "get_store", lambda: backend)
    clear = Mock()
    monkeypatch.setattr(store._remote_snapshot, "clear", clear)
    def fail(*args):
        raise store.StoreError("No se pudo confirmar el guardado.")
    monkeypatch.setattr(backend, "write", fail)
    with pytest.raises(store.StoreError):
        store.save_election(config, initial_state(), expected="")
    clear.assert_called_once()


def test_acta_editor_asks_only_voters_and_votes(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    keys = [widget.key for widget in [*app.text_input, *app.text_area] if widget.key and widget.key.startswith("acta-any:")]
    assert not any(key.endswith((":numero_acta", ":numero_control", ":observacion_delegado")) for key in keys)
    assert any("Cuadra: 129 votos = 129 personas" in message.value for message in app.success)
    assert acta_input(app, "ausentes", prefix="acta-any:").value is None  # no inferred absence


def test_accepting_a_real_difference_clears_the_alert_and_keeps_votes(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    raw = pd.read_csv(config.data_path("submissions"))
    raw.loc[0, "total_sufragantes"] = 131  # the printed acta itself says 131 voters for 129 votes
    raw.to_csv(config.data_path("submissions"), index=False)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert any("votos 129 ≠ votantes 131 (-2)" in expander.label for expander in app.expander)
    accept = next(button for button in app.button if button.key and button.key.startswith("acta:") and button.key.endswith(":accept"))
    accept.click().run()
    assert not app.exception
    assert any("no hay alertas pendientes" in message.value for message in app.success)
    saved = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    row = saved.submissions.iloc[0]
    assert row.estado == "VALIDADA" and row.incluida_en_conteo and row.total_sufragantes == 131
    assert "Diferencia de -2 confirmada" in row.motivos_validacion
    event = store.election_state(config)["history"][-1]
    assert event["kind"] == "ACTA" and event["reason"]
    # Undoing the acceptance brings the alert back.
    undone = actions.undo_event(store.election_state(config), event["id"], actor="admin", reason="Revisar otra vez")
    _, _, run, _ = acta_setup(isolated_election)
    assert run(undone).submissions.iloc[0].estado == "OBSERVADA"


def test_accepted_difference_returns_when_figures_change(isolated_election):
    row = submission(candidate_count=9, submission_id="1", usuario_recolector="delegado_norte", total_sufragantes=131)
    master, _, run, _ = acta_setup(isolated_election, [row])
    config, _, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
    before = run(initial_state())
    record = before.submissions.iloc[0]
    values = {field: record[field] for field in actions.acta_fields(candidates)}
    values["ausentes"] = None
    state = actions.correct_acta(initial_state(), master, before, candidates, config, collectors, assignments,
                                 record.submission_key, values, 350, actor="admin", reason="Así está el acta",
                                 accept_difference=True)
    assert run(state).submissions.iloc[0].estado == "VALIDADA"
    values["total_sufragantes"] = 132
    changed = actions.correct_acta(state, master, run(state), candidates, config, collectors, assignments,
                                   record.submission_key, values, 350, actor="admin", reason="Otra cifra")
    assert run(changed).submissions.iloc[0].estado == "OBSERVADA"


def test_text_correction_survives_numeric_edit_and_detects_source_change(isolated_election):
    master, raw, run, correct = acta_setup(isolated_election)
    config, _, candidates, collectors, assignments = dashboard_data.load_catalogs(str(isolated_election))
    row = run(initial_state()).submissions.iloc[0]
    values = {field: row[field] for field in actions.acta_fields(candidates)}
    values["ausentes"] = None
    text = {"numero_acta": "ACT-42", "numero_control": "CTRL-42", "observacion_delegado": "Cotejado con foto"}
    state = actions.correct_acta(initial_state(), master, run(initial_state()), candidates, config,
                                 collectors, assignments, row.submission_key, values, 350,
                                 actor="admin", reason="Identificación corregida", text_values=text)
    after = run(state)
    state = correct(state, after, updates={"votos_candidato_01": 11, "ausentes": None})
    assert run(state).submissions.iloc[0].numero_acta == "ACT-42"
    raw["observacion_delegado"] = raw.observacion_delegado.astype(object)
    raw.loc[0, "observacion_delegado"] = "Fuente actualizada posteriormente"
    updated = run(state).submissions.iloc[0]
    assert updated.correccion_desactualizada
    assert updated.numero_acta != "ACT-42"


def test_acta_without_reference_register_hides_fields_and_saves(isolated_election, monkeypatch):
    payload = yaml.safe_load(isolated_election.read_text())
    payload["validation"]["check_reference_register"] = False
    isolated_election.write_text(yaml.safe_dump(payload))
    config = load_config(isolated_election)
    raw = pd.read_csv(config.data_path("submissions"))
    raw["ausentes"] = "dato no comprobado"
    raw.loc[0, "total_sufragantes"] = 137  # 129 votes versus 137 reported voters
    raw.to_csv(config.data_path("submissions"), index=False)
    original = config.data_path("submissions").read_bytes()
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert not any(widget.key and widget.key.startswith("acta:") and widget.key.endswith((":electores", ":ausentes")) for widget in app.number_input)
    assert any("8 votos menos" in message.value for message in app.warning)
    acta_input(app, "total_sufragantes").set_value(129)
    next(widget for widget in app.text_input if widget.key and widget.key.startswith("acta:") and widget.key.endswith(":reason")).set_value("Firmas cotejadas con el acta")
    app.run()  # Commit pending widget edits before checking the enabled save button.
    save_button(app).click().run()
    assert not app.exception
    saved = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert saved.submissions.iloc[0].estado == "VALIDADA"
    assert saved.submissions.iloc[0].incluida_en_conteo
    assert config.data_path("submissions").read_bytes() == original
    assert "ausentes" not in store.election_state(config)["history"][-1]["after"]["values"]


def test_acta_save_is_enabled_only_after_a_change(isolated_election, monkeypatch):
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert any("no hay alertas pendientes" in message.value for message in app.success)
    assert save_button(app).disabled
    acta_input(app, "votos_candidato_01", prefix="acta-any:").set_value(11).run()
    assert not save_button(app).disabled
    assert any("No cuadra: los votos suman 130 y votaron 129 personas" in message.value for message in app.warning)
    config = load_config(isolated_election)
    saved = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert saved.submissions.iloc[0].votos_candidato_01 == 10
    acta_input(app, "votos_candidato_01", prefix="acta-any:").set_value(10).run()
    assert save_button(app).disabled


def test_tables_section_edits_recinto_without_using_electorate(isolated_election, monkeypatch):
    payload = yaml.safe_load(isolated_election.read_text())
    payload["validation"]["check_reference_register"] = False
    isolated_election.write_text(yaml.safe_dump(payload))
    config = load_config(isolated_election)
    original_master = dashboard_data.load_catalogs(str(isolated_election))[1]
    before = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any(tab.label == "Mesas y recintos" for tab in app.tabs)
    assert not any(metric.label == "Total electores" for metric in app.metric)
    assert not any(widget.key == "padron_batch_value" for widget in app.number_input)
    assert not any(widget.key == "padron_batch_codes" for widget in app.multiselect)
    edit_padron(app, rows={0: {"direccion": "Dirección verificada del recinto"}})
    app.text_input(key="padron_reason").set_value("Dirección comprobada").run()
    admin_button(app, "Guardar cambios").click().run()
    assert not app.exception
    saved_master = dashboard_data.load_catalogs(str(isolated_election))[1]
    assert saved_master.iloc[0].direccion == "Dirección verificada del recinto"
    assert saved_master.electores.tolist() == original_master.electores.tolist()
    after = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
    assert election_totals(after.submissions) == election_totals(before.submissions)


def test_four_duplicate_tables_are_resolved_one_at_a_time(isolated_election, monkeypatch):
    config = load_config(isolated_election)
    master = load_master(config.data_path("jrv"))
    codes = master.codigo_jrv.iloc[:4].tolist()
    counts = [2, 3, 4, 4]
    rows = []
    for table, (code, count) in enumerate(zip(codes, counts)):
        for version in range(count):
            rows.append(submission(candidate_count=9, code=code,
                submission_id=f"M{table}-V{version}", usuario_recolector="delegado_norte",
                votos_candidato_01=str(10 + version),
                total_sufragantes=str(1 if version == 0 else 129 + version),
                hora_envio=f"18:{table:02d}:{version:02d}"))
    pd.DataFrame(rows).to_csv(config.data_path("submissions"), index=False)
    original = config.data_path("submissions").read_bytes()
    app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
    assert not app.exception
    assert any("ALERTA NUMÉRICA" in message.value for message in app.error)
    assert any("DUPLICADOS PENDIENTES: 4 mesa(s), 13 versiones" in message.value for message in app.warning)
    for index, code in enumerate(codes):
        assert any(f"Mesa {code} · llegaron {counts[index]} envíos" in expander.label for expander in app.expander)
        admin_button(app, f"Usar envío {counts[index]}")  # every version is offered
        last = next(button for button in app.button if button.key and button.key.startswith(f"dup-use:{code}:")
                    and button.label == f"Usar envío {counts[index]}")
        last.click().run()
        assert not app.exception
        updated = dashboard_data.load_csv_data(str(isolated_election), config.data_path("submissions").stat().st_mtime_ns)
        assert updated.juntas.conflicto_duplicado.sum() == 3 - index
        assert updated.submissions.incluida_en_conteo.sum() == 4
        if index < 3:
            assert not any(f"Mesa {code} ·" in expander.label for expander in app.expander)
            assert any(f"DUPLICADOS PENDIENTES: {3-index} mesa(s)" in message.value for message in app.warning)
    assert any("Duplicados pendientes: 0 mesas" in message.value for message in app.caption)
    assert not any("ALERTA NUMÉRICA" in message.value for message in app.error)
    assert len(store.election_state(config)["decisions"]) == 4
    assert config.data_path("submissions").read_bytes() == original
    assert any("no hay alertas pendientes" in message.value for message in app.success)
