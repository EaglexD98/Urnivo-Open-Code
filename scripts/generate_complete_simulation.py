"""Create a complete, internally consistent fictional election and matching SVG actas."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
import random
import sys
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.assignments import authorized_usernames_for_jrv, build_assignment_context
from src.config import load_config, validate_configuration
from src.data_loader import load_master, load_candidates, load_collectors, load_assignments
from src.processor import process_submissions
from src.metrics import candidate_results, build_summary, election_totals
from src.alerts import operational_alerts


def svg_acta(row, junta, candidates):
    lines = []
    for index, candidate in enumerate(candidates.itertuples(index=False)):
        y = 420 + index * 43
        lines.append(f'<text x="90" y="{y}">{escape(candidate.nombre)}</text><text x="810" y="{y}" text-anchor="end">{row[candidate.campo_votos]}</text>')
    bottom = 440 + len(candidates) * 43
    for label, value in [
        ("Votos válidos", sum(row[c.campo_votos] for c in candidates.itertuples())),
        ("Blancos", row["votos_blancos"]), ("Nulos", row["votos_nulos"]),
        ("Total de sufragantes / firmas y huellas (simulado)", row["total_sufragantes"]),
        ("Diferencia entre votos y sufragantes", 0),
    ]:
        lines.append(f'<text x="90" y="{bottom}">{label}</text><text x="810" y="{bottom}" text-anchor="end">{value}</text>')
        bottom += 42
    height = bottom + 130
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{height}" viewBox="0 0 900 {height}">
<rect width="900" height="{height}" fill="#f5f8f6"/>
<rect x="40" y="30" width="820" height="{height-60}" rx="12" fill="white" stroke="#155c3c" stroke-width="2"/>
<g font-family="sans-serif" fill="#172b22">
<rect x="65" y="55" width="770" height="70" rx="8" fill="#fff3cd"/>
<text x="450" y="85" text-anchor="middle" font-size="24" font-weight="bold">SIMULACIÓN · DATOS COMPLETAMENTE FICTICIOS</text>
<text x="450" y="111" text-anchor="middle" font-size="17">SIN VALIDEZ ELECTORAL · NO ES UN DOCUMENTO OFICIAL DEL CNE</text>
<text x="450" y="166" text-anchor="middle" font-size="26" font-weight="bold">Urnivo Ejemplo · Acta de demostración</text>
<g font-size="18">
<text x="90" y="210">JRV: {escape(row['codigo_jrv'])} · {escape(str(junta.sexo_junta))}</text>
<text x="90" y="240">Acta: {escape(row['numero_acta'])} · Control: {escape(row['numero_control'])}</text>
<text x="90" y="270">{escape(str(junta.recinto))}</text>
<text x="90" y="300">Electores: {junta.electores} · Sufragantes simulados: {row['total_sufragantes']}</text>
<text x="90" y="330">Envío: {row['fecha_envio']} {row['hora_envio']} · Hora de Ecuador</text>
<text x="90" y="360" font-size="14">Reporte: {escape(row['codigo_reporte'])}</text>
</g>
<path d="M90 382H810" stroke="#dce5df"/>
<g font-size="21">{''.join(lines)}</g>
<text x="450" y="{bottom+25}" text-anchor="middle" font-size="19" font-weight="bold" fill="#9a6700">SOLO PARA PROBAR LA APLICACIÓN</text>
<text x="450" y="{bottom+58}" text-anchor="middle" font-size="15">Las candidaturas y el orden del simulacro no representan resultados reales.</text>
</g></svg>'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="config/election.yaml")
    parser.add_argument("--ranking", nargs="+", required=True, help="IDs de las candidaturas en el orden deseado")
    parser.add_argument("--seed", type=int, default=20261109)
    args = parser.parse_args()
    config = load_config(args.config)
    if config.system.mode.upper() != "SIMULATION" or config.system.data_source != "csv":
        raise ValueError("Este generador solo escribe datos de simulación CSV.")
    master = load_master(config.data_path("jrv"))
    candidates = load_candidates(config.data_path("candidates")); active = candidates.loc[candidates.activo].sort_values("orden")
    collectors = load_collectors(config.data_path("collectors")); assignments = load_assignments(config.data_path("assignments"))
    validate_configuration(config, candidates, master, collectors, assignments)
    ranking = args.ranking + [c for c in active.candidate_id if c not in args.ranking]
    if len(ranking) != len(set(ranking)) or set(ranking) != set(active.candidate_id):
        raise ValueError("El ranking contiene IDs repetidos o inexistentes.")
    weights = {cid: (len(ranking)-index)**2 for index, cid in enumerate(ranking)}
    context = build_assignment_context(master, collectors, assignments)
    rng = random.Random(args.seed)
    now = datetime.now(ZoneInfo("America/Guayaquil")).replace(microsecond=0)
    rows = []
    active_juntas = master.loc[master.activa]
    for index, junta in enumerate(active_juntas.itertuples(index=False),1):
        signed = round(int(junta.electores) * rng.uniform(.82,.91))
        blank, null = rng.randint(1,5), rng.randint(0,4)
        valid = signed - blank - null
        local_weights = {cid: weight * rng.uniform(.95,1.05) for cid,weight in weights.items()}
        quotas = {cid: valid * weight/sum(local_weights.values()) for cid,weight in local_weights.items()}
        votes = {cid: int(value) for cid,value in quotas.items()}
        for cid in sorted(ranking, key=lambda cid: quotas[cid]-votes[cid], reverse=True)[:valid-sum(votes.values())]:
            votes[cid] += 1
        allowed = authorized_usernames_for_jrv(junta.codigo_jrv, collectors, context)
        if not allowed: raise ValueError(f"Sin veedor autorizado: {junta.codigo_jrv}")
        sent = now - timedelta(minutes=(len(active_juntas)-index)*2)
        photo = f"data/mock_actas/completa/{junta.codigo_jrv}.svg"
        row = {"submission_id": f"SIM-COMPLETA-{index:03d}", "codigo_jrv": junta.codigo_jrv,
               "codigo_reporte": "URN-"+str(uuid5(NAMESPACE_URL,"urnivo:simulation:complete:"+junta.codigo_jrv)),
               "numero_acta": f"SIM-ACTA-{index:03d}", "numero_control": f"SIM-CTRL-{index:03d}",
               **{candidate.campo_votos: votes[candidate.candidate_id] for candidate in active.itertuples()},
               "votos_blancos": blank, "votos_nulos": null, "total_sufragantes": signed,
               "foto_acta": photo, "observacion_delegado": "SIMULACIÓN: datos ficticios para demostración; sin novedades.",
               "usuario_recolector": allowed[0], "fecha_envio": sent.date().isoformat(), "hora_envio": sent.time().isoformat()}
        path = config.project_root / photo; path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(svg_acta(row,junta,active),encoding="utf-8")
        rows.append(row)
    frame = pd.DataFrame(rows)
    pipeline = process_submissions(master, frame, candidates, validation_settings=config.validation, collectors=collectors, assignments=assignments)
    assert set(pipeline.submissions.estado) == {"VALIDADA"}
    assert operational_alerts(collectors,assignments,master,pipeline.juntas,pipeline.submissions).empty
    results = candidate_results(pipeline.submissions,candidates).sort_values(["votos","orden"],ascending=[False,True])
    assert results.candidate_id.tolist() == ranking
    output = config.project_root / "data/resultados_simulacion_completa.csv"
    frame.to_csv(output,index=False)
    print(build_summary(pipeline.juntas,pipeline.submissions))
    print(results[["candidate_id","nombre","votos","porcentaje"]].to_string(index=False))
    print(election_totals(pipeline.submissions))
    print(f"Archivo creado: {output}")


if __name__ == "__main__":
    main()
