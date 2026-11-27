"""25 mesas: tres errores de digitación seguidos de su reenvío correcto."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path
import sys
import time

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_live_simulation import write_csv_atomic

ACTIVE_CONFIG = ROOT / "config/election.errors_live.yaml"
OUTPUT = ROOT / "data/resultados_duplicados_vivo.csv"
PLAN = ROOT / "data/plan_duplicados_vivo.csv"


def build_scenario():
    source = pd.read_csv(ROOT / "data/resultados_simulacion_completa.csv")
    vote_fields = [field for field in source if field.startswith("votos_candidato_")]
    records, plan = [], []

    def append(row, version, description):
        order = len(records) + 1
        row["submission_id"] = f"SIM-DUP-{order:03d}"
        row["codigo_reporte"] = f"SIM-DUP-{order:03d}-V{version}"
        row["observacion_delegado"] = "SIMULACRO: " + description
        stamp = datetime(2026, 11, 11, 17) + timedelta(seconds=order * 25)
        row["fecha_envio"], row["hora_envio"] = stamp.date().isoformat(), stamp.time().isoformat()
        records.append(row.to_dict())
        total = int(row[vote_fields].sum() + row.votos_blancos + row.votos_nulos)
        plan.append({"orden": order, "codigo_jrv": row.codigo_jrv, "version": version,
                     "caso": description, "votos": total, "sufragantes": int(row.total_sufragantes),
                     "diferencia": total - int(row.total_sufragantes)})

    for index, row in source.iterrows():
        if index in (0, 4, 12):
            wrong = row.copy()
            if index == 0:
                wrong["votos_candidato_01"] += 100
                description = "Primer envío: se añadió un 1 al digitar los votos del candidato 01 (+100 votos)"
            elif index == 4:
                wrong["total_sufragantes"] += 40
                description = "Primer envío: se digitaron 40 sufragantes de más"
            else:
                wrong["votos_candidato_01"] *= 10
                description = "Primer envío: se añadió un cero a los votos del candidato 01"
            append(wrong, 1, description)
            append(row.copy(), 2, "Reenvío correcto: se cotejaron los datos con la misma fotografía")
        else:
            append(row.copy(), 1, "Acta correcta, sin reenvío")
    return pd.DataFrame(records), pd.DataFrame(plan)


def prepare():
    # Preserve the previous rehearsal's profile and results; its administrative
    # decisions remain stored under its original election ID.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if ACTIVE_CONFIG.exists():
        archive = ROOT / "data/private/simulacros"
        archive.mkdir(parents=True, exist_ok=True)
        (archive / f"perfil_anterior_{stamp}.yaml").write_bytes(ACTIVE_CONFIG.read_bytes())
    config = yaml.safe_load((ROOT / "config/election.yaml").read_text())
    config["election"]["id"] = "ejemplo_duplicados_" + stamp
    config["election"]["name"] += " - SIMULACRO DE REENVÍOS"
    config["data"]["submissions"] = str(OUTPUT.relative_to(ROOT))
    config["dashboard"]["auto_refresh_seconds"] = 3
    config["validation"]["check_reference_register"] = False
    rows, plan = build_scenario()
    write_csv_atomic(rows.iloc[:0], OUTPUT)
    write_csv_atomic(plan, PLAN)
    ACTIVE_CONFIG.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
    return rows, plan


def run(interval=25, resume=False):
    rows, plan = build_scenario()
    start = 0
    if resume:
        received = pd.read_csv(OUTPUT)
        start = len(received)
        if received.submission_id.tolist() != rows.iloc[:start].submission_id.tolist():
            raise ValueError("Los envíos existentes no corresponden a este simulacro")
        if start:
            rows.loc[:start - 1, received.columns] = received.values
    else:
        write_csv_atomic(rows.iloc[:0], OUTPUT)
    for index in rows.index[start:]:
        time.sleep(interval)
        now = datetime.now().astimezone()
        rows.loc[index, "fecha_envio"] = now.date().isoformat()
        rows.loc[index, "hora_envio"] = now.time().replace(microsecond=0).isoformat()
        write_csv_atomic(rows.iloc[:index + 1], OUTPUT)
        print(f"{index + 1}/{len(rows)} · {rows.loc[index, 'codigo_jrv']} · {plan.loc[index, 'caso']}", flush=True)
    print("Finalizado: 25 mesas, 28 envíos. El administrador debe elegir los tres reenvíos correctos.", flush=True)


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
        print("Simulacro preparado: 25 mesas y tres reenvíos, sin datos recibidos todavía.")
    else:
        if not OUTPUT.exists():
            prepare()
        run(args.interval_seconds, args.resume)
