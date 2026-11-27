"""Simulacro de alcaldía: 25 actas, cinco errores y recepción progresiva."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import sys
import time

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_live_simulation import write_csv_atomic

CONFIG = ROOT / "config/election.errors_live.yaml"
OUTPUT = ROOT / "data/resultados_errores_vivo.csv"
PLAN = ROOT / "data/plan_errores_vivo.csv"


def build_scenario():
    rows = pd.read_csv(ROOT / "data/resultados_simulacion_completa.csv")
    master = pd.read_csv(ROOT / "data/juntas.csv").set_index("codigo_jrv")
    vote_columns = [name for name in rows if name.startswith("votos_candidato_")]
    rows["ausentes"] = [int(master.loc[row.codigo_jrv, "electores"]) - int(row.total_sufragantes)
                        for row in rows.itertuples()]
    descriptions = {
        2: "Diez votos más que firmas: sufragantes transcritos con 10 menos",
        5: "Ocho votos menos que firmas: sufragantes transcritos con 8 más",
        9: "Un voto de más en la candidatura 01",
        14: "Votos superiores al padrón por un error en la candidatura 01",
        20: "Sufragantes superiores al padrón y a los votos",
    }
    plan = []
    for index in rows.index:
        position = index + 1
        original = rows.loc[index].copy()
        limit = int(master.loc[original.codigo_jrv, "electores"])
        total = int(original[vote_columns].sum() + original.votos_blancos + original.votos_nulos)
        if position == 2:
            rows.loc[index, "total_sufragantes"] -= 10
            rows.loc[index, "ausentes"] += 10
        elif position == 5:
            rows.loc[index, "total_sufragantes"] += 8
            rows.loc[index, "ausentes"] -= 8
        elif position == 9:
            rows.loc[index, "votos_candidato_01"] += 1
        elif position == 14:
            rows.loc[index, "votos_candidato_01"] += limit + 5 - total
        elif position == 20:
            rows.loc[index, "total_sufragantes"] = limit + 3
            rows.loc[index, "ausentes"] = 0
        description = descriptions.get(position, "Correcta")
        rows.loc[index, "submission_id"] = f"SIM-ERRORES-{position:03d}"
        rows.loc[index, "codigo_reporte"] = f"SIM-ERRORES-{position:03d}"
        rows.loc[index, "observacion_delegado"] = "SIMULACRO: " + description
        reported = int(rows.loc[index, vote_columns].sum() + original.votos_blancos + original.votos_nulos)
        plan.append({"orden": position, "codigo_jrv": original.codigo_jrv, "caso": description,
                     "votos_reportados": reported, "sufragantes_reportados": int(rows.loc[index, "total_sufragantes"]),
                     "diferencia": reported - int(rows.loc[index, "total_sufragantes"]),
                     "electores": limit, "votos_correctos_foto": total,
                     "sufragantes_correctos_foto": int(original.total_sufragantes),
                     "ausentes_correctos": limit - int(original.total_sufragantes),
                     "candidato_01_correcto_foto": int(original.votos_candidato_01)})
    return rows, pd.DataFrame(plan)


def prepare():
    rows, plan = build_scenario()
    config = yaml.safe_load((ROOT / "config/election.yaml").read_text())
    config["election"]["id"] = "ejemplo_errores_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    config["election"]["name"] += " - SIMULACRO CON ERRORES"
    config["dashboard"]["auto_refresh_seconds"] = 3
    config["data"]["submissions"] = str(OUTPUT.relative_to(ROOT))
    CONFIG.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False))
    write_csv_atomic(rows.iloc[:0], OUTPUT)
    write_csv_atomic(plan, PLAN)
    return rows, plan


def run(rows, plan, interval=25, start=0):
    for index in rows.index[start:]:
        time.sleep(interval)
        now = datetime.now().astimezone()
        rows.loc[index, "fecha_envio"] = now.date().isoformat()
        rows.loc[index, "hora_envio"] = now.time().replace(microsecond=0).isoformat()
        write_csv_atomic(rows.iloc[:index + 1], OUTPUT)
        print(f"{index + 1}/25 · {rows.loc[index, 'codigo_jrv']} · {plan.loc[index, 'caso']}", flush=True)
    print("Finalizado: 20 correctas y 5 observadas, salvo correcciones del administrador.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Continuar sin borrar actas recibidas")
    parser.add_argument("--interval-seconds", type=float, default=25)
    args = parser.parse_args()
    if args.interval_seconds <= 0:
        parser.error("El intervalo debe ser positivo")
    if args.prepare_only:
        prepare()
        print("Simulacro preparado, sin actas recibidas.")
    else:
        # El servidor puede estar abierto: conservar el identificador y las correcciones.
        if not CONFIG.exists():
            prepare()
        rows, plan = build_scenario()
        start = 0
        if args.resume and OUTPUT.exists():
            received = pd.read_csv(OUTPUT)
            start = len(received)
            if start > len(rows) or received.submission_id.tolist() != rows.iloc[:start].submission_id.tolist():
                raise ValueError("Las actas recibidas no corresponden a este simulacro")
            if start:
                rows.loc[:start - 1, received.columns] = received.values
        else:
            write_csv_atomic(rows.iloc[:0], OUTPUT)
        run(rows, plan, args.interval_seconds, start=start)
