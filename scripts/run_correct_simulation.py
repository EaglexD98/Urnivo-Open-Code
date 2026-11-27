"""Recibir las 25 actas ficticias correctas, sin duplicados ni incidencias."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time
from uuid import NAMESPACE_URL, uuid5

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_live_simulation import write_csv_atomic
from src.config import load_config
from src.processor import process_submissions
from src.simulator import load_simulation_catalogs

ACTIVE_CONFIG = ROOT / "config/election.errors_live.yaml"


def scenario(config):
    rows = pd.read_csv(ROOT / "data/resultados_simulacion_completa.csv")
    rows["submission_id"] = [f"SIM-OK-{index + 1:03d}" for index in rows.index]
    rows["codigo_reporte"] = ["URN-" + str(uuid5(NAMESPACE_URL, config.election.id + ":" + sid)) for sid in rows.submission_id]
    rows["observacion_delegado"] = "SIMULACRO: datos cotejados con la fotografía; sin novedades."
    master, candidates, collectors, assignments = load_simulation_catalogs(config)
    pipeline = process_submissions(master, rows, candidates, validation_settings=config.validation,
                                   collectors=collectors, assignments=assignments)
    if not (pipeline.submissions.estado.eq("VALIDADA").all()
            and rows.codigo_jrv.is_unique
            and set(rows.codigo_jrv) == set(master.loc[master.activa, "codigo_jrv"])
            and rows.foto_acta.map(lambda value: (ROOT / value).is_file()).all()):
        raise ValueError("El escenario debe cubrir todas las mesas con actas correctas y fotografía.")
    return rows


def prepare():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    archive = ROOT / "data/private/simulacros"
    archive.mkdir(parents=True, exist_ok=True)
    if ACTIVE_CONFIG.exists():
        (archive / f"perfil_anterior_{stamp}.yaml").write_bytes(ACTIVE_CONFIG.read_bytes())
    payload = yaml.safe_load((ROOT / "config/election.yaml").read_text())
    payload["election"]["id"] = "ejemplo_correcto_" + stamp
    payload["election"]["name"] += " - SIMULACRO TODO CORRECTO"
    payload["dashboard"]["auto_refresh_seconds"] = 3
    payload["data"]["submissions"] = f"data/resultados_correctos_{stamp}.csv"
    # Validate before changing the profile used by the live panel.
    prepared = archive / f"perfil_correcto_{stamp}.yaml"
    # Catalog paths remain relative to the workspace containing config/.
    for field, path in payload["data"].items():
        payload["data"][field] = str(ROOT / path)
    prepared.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False))
    config = load_config(prepared)
    rows = scenario(config)
    write_csv_atomic(rows.iloc[:0], config.data_path("submissions"))
    ACTIVE_CONFIG.write_text(prepared.read_text())
    print(f"Preparado: {len(rows)} mesas correctas, 0 recibidas.", flush=True)


def run(interval=25, resume=False):
    config = load_config(ACTIVE_CONFIG)
    if not config.election.id.startswith("ejemplo_correcto_"):
        raise ValueError("Prepare primero el perfil de simulación correcta.")
    rows = scenario(config)
    output = config.data_path("submissions")
    start = 0
    if resume:
        received = pd.read_csv(output)
        start = len(received)
        if received.submission_id.tolist() != rows.iloc[:start].submission_id.tolist():
            raise ValueError("El archivo recibido pertenece a otro escenario.")
        if start:
            rows.loc[:start - 1, received.columns] = received.values
    else:
        write_csv_atomic(rows.iloc[:0], output)
    for index in rows.index[start:]:
        time.sleep(interval)
        now = datetime.now().astimezone()
        rows.loc[index, "fecha_envio"] = now.date().isoformat()
        rows.loc[index, "hora_envio"] = now.time().replace(microsecond=0).isoformat()
        write_csv_atomic(rows.iloc[:index + 1], output)
        print(f"{index + 1}/{len(rows)} · {rows.loc[index, 'codigo_jrv']} · CORRECTA", flush=True)
    print("Finalizado: 25 mesas correctas, 7.276 votos, sin diferencias ni duplicados.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--interval-seconds", type=float, default=25)
    args = parser.parse_args()
    if args.interval_seconds <= 0:
        parser.error("El intervalo debe ser positivo")
    if args.prepare_only:
        prepare()
    else:
        run(args.interval_seconds, args.resume)
