"""Inject an isolated 25-JRV election and exercise persistence, counts and alerts.

Default: temporary local storage. --remote exercises configured private storage,
then removes only its own randomly named simulation scope.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import admin_actions as actions, admin_store as store, dashboard_data
from src.config import load_config
from src.metrics import election_totals
from src.incidents import numeric_incident_report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remote", action="store_true")
    parser.add_argument("--report", default="/tmp/urnivo-simulation-report.json")
    args = parser.parse_args()
    steps = []
    with tempfile.TemporaryDirectory(prefix="urnivo-injection-") as directory:
        temporary = Path(directory)
        previous_path = os.environ.get("URNIVO_ADMIN_STORE_PATH")
        if not args.remote:
            os.environ["URNIVO_ADMIN_STORE_PATH"] = str(temporary / "state.json")
        else:
            os.environ.pop("URNIVO_ADMIN_STORE_PATH", None)
        cfg = yaml.safe_load((ROOT / "config/election.yaml").read_text())
        cfg["election"]["id"] = "urnivo-selftest-" + str(uuid4())
        for key, value in cfg["data"].items():
            cfg["data"][key] = str(ROOT / value)
        cfg["data"]["submissions"] = str(temporary / "submissions.csv")
        folder = temporary / "config"; folder.mkdir()
        config_path = folder / "election.yaml"; config_path.write_text(yaml.safe_dump(cfg))
        config = load_config(config_path)
        config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(str(config_path))
        scope = store.scope(config)
        rows = []
        for index, row in enumerate(master.itertuples(), 1):
            rows.append({"submission_id": str(index), "codigo_jrv": row.codigo_jrv,
                "codigo_reporte": "URN-" + str(uuid4()), "numero_acta": f"SIM-{index}", "numero_control": f"CTRL-{index}",
                **{f"votos_candidato_{number:02d}": row.electores - 3 if number == 1 else 0 for number in range(1,10)},
                "votos_blancos": 2, "votos_nulos": 1, "total_sufragantes": row.electores,
                "foto_acta": "data/mock_actas/acta_simulada.svg", "observacion_delegado": "SIMULACIÓN AISLADA",
                "usuario_recolector": "delegado_norte" if row.codigo_recinto == "R01" else "delegado_centro",
                "fecha_envio": "2026-11-09", "hora_envio": f"18:{index:02d}:00"})
        def load():
            pd.DataFrame(rows).to_csv(config.data_path("submissions"), index=False)
            return dashboard_data.load_csv_data(str(config_path), config.data_path("submissions").stat().st_mtime_ns)
        def check(label, expected, incidents=None, conflict=None):
            pipeline = load()
            total = election_totals(pipeline.submissions)["total_contabilizado"]
            report = numeric_incident_report(pipeline.submissions)
            assert total == expected, (label, total, expected)
            if incidents is not None:
                assert len(report) == incidents, (label, len(report), incidents)
            if conflict is not None:
                assert int(pipeline.juntas.conflicto_duplicado.sum()) == conflict
            assert not pipeline.submissions.loc[pipeline.submissions.incluida_en_conteo].codigo_jrv.duplicated().any()
            assert len(pipeline.juntas) == 25
            steps.append({"scenario": label, "counted": total, "numeric_alerts": len(report), "duplicate_conflicts": int(pipeline.juntas.conflicto_duplicado.sum())})
            print(label, "OK", total, flush=True)
            return pipeline
        def save(proposed, before):
            root, revision = store.snapshot()
            # Validate preview with exactly the same pipeline path after commit.
            store.save_election(config, proposed, expected=revision)
            return load()
        try:
            first = check("25 JRV recibidas", 8517, incidents=0, conflict=0)
            rows[0]["votos_candidato_01"] = 350; rows[0]["total_sufragantes"] = 353
            excess = check("Exceso de tres votos cuenta y advierte", 8520, incidents=2)
            current_master = dashboard_data.load_catalogs(str(config_path))[1]
            edited = current_master.copy(); edited.loc[0,"electores"] = 355
            state = store.election_state(config)
            proposed = actions.change_master(state, master, edited, config, candidates, collectors, assignments, actor="SIMULADOR", reason="Padrón confirmado en 355")
            after = save(proposed, excess)
            actions.attach_effects(proposed, excess, after)
            store.save_election(config, proposed, expected=store.snapshot()[1])
            check("Padrón corregido resuelve exceso", 8520, incidents=0)
            second = dict(rows[0]); second.update(submission_id="100", codigo_reporte="URN-"+str(uuid4()), hora_envio="19:00:00", votos_candidato_01=348, total_sufragantes=351)
            rows.append(second)
            conflicted = check("Segundo envío queda pendiente", 8520, conflict=1)
            selection_key = conflicted.submissions.loc[conflicted.submissions.submission_id == "100", "submission_key"].iloc[0]
            state = store.election_state(config)
            proposed = actions.choose_submission(state, conflicted.submissions, rows[0]["codigo_jrv"], selection_key, actor="SIMULADOR", reason="La segunda foto corrige la primera")
            after = save(proposed, conflicted)
            actions.attach_effects(proposed, conflicted, after)
            store.save_election(config, proposed, expected=store.snapshot()[1])
            check("Resolución reemplaza, no suma", 8518, conflict=0)
            third = dict(second); third.update(submission_id="101", codigo_reporte="URN-"+str(uuid4()), hora_envio="19:01:00", votos_candidato_01=349, total_sufragantes=352)
            rows.append(third)
            check("Tercer envío conserva la selección", 8518, conflict=1)
            state = store.election_state(config)
            selection = next(item for item in state["history"] if item["kind"] == "SELECCION")
            proposed = actions.undo_event(state, selection["id"], actor="SIMULADOR", reason="Reabrir comparación")
            save(proposed, after)
            check("Reversión restaura el primero", 8520, conflict=1)
            state = store.election_state(config)
            old_event = next(item for item in state["history"] if item["kind"] == "PADRON")
            proposed = actions.undo_event(state, old_event["id"], actor="SIMULADOR", reason="Revertir padrón de la prueba")
            save(proposed, after)
            check("Reversión del padrón reactiva alertas", 8520, incidents=6, conflict=1)
            # A stale administrator cannot overwrite these decisions.
            backend = store.get_store(); root, old_revision = backend.read()
            backend.write(root, old_revision)
            try:
                backend.write(root, old_revision)
            except store.StoreConflict:
                steps.append({"scenario": "Sesiones concurrentes", "result": "Segundo guardado rechazado sin sobrescribir"})
            else:
                # Local CAS hashes identical content; force a different revision first.
                changed = dict(root); changed["test_cas"] = True; backend.write(changed, old_revision)
                try:
                    backend.write(root, old_revision)
                except store.StoreConflict:
                    steps.append({"scenario": "Sesiones concurrentes", "result": "Segundo guardado rechazado sin sobrescribir"})
                else:
                    raise AssertionError("CAS no rechazó el estado obsoleto")
            store._remote_snapshot.clear()
            restored = store.get_store().read()[0]["elections"][scope]
            assert len(restored["history"]) == 4
            steps.append({"scenario": "Persistencia entre conexiones", "history_events": len(restored["history"])})
        finally:
            backend = store.get_store()
            if backend:
                root, revision = backend.read()
                root["elections"].pop(scope, None)
                root.pop("test_cas", None)
                backend.write(root, revision)
                store._remote_snapshot.clear()
            if previous_path is None:
                os.environ.pop("URNIVO_ADMIN_STORE_PATH", None)
            else:
                os.environ["URNIVO_ADMIN_STORE_PATH"] = previous_path
        assert pd.read_csv(ROOT / "data/resultados_preparacion.csv").empty
    Path(args.report).write_text(json.dumps({"backend": "GitHub" if args.remote else "local", "steps": steps, "public_test_data": False}, ensure_ascii=False, indent=2))
    print("Simulación aislada finalizada y retirada del almacenamiento compartido.")


if __name__ == "__main__":
    main()
