"""Compact public overview: identity, freshness, results and JRV coverage."""

from base64 import b64encode
from functools import lru_cache
from html import escape
from pathlib import Path

from src.metrics import build_summary, candidate_results, election_totals
from src.candidate_visuals import candidate_visuals


def _number(value) -> str:
    return f"{int(value):,}".replace(",", ".")


LOGO_PATH = Path(__file__).resolve().parents[1] / "assets" / "brand" / "urnivo-logo.png"


@lru_cache(maxsize=1)
def _logo_data_uri() -> str:
    return "data:image/png;base64," + b64encode(LOGO_PATH.read_bytes()).decode()


def public_masthead(config) -> str:
    """Shared identity outside the dashboard tabs and refreshing results."""
    return f'''<style>
      .urnivo-masthead {{ display:flex; flex-direction:column; align-items:center; gap:8px; padding:0 0 18px; color:#173b2b; }}
      .urnivo-masthead h1 {{ margin:0; padding:0; line-height:0; }}
      .urnivo-logo {{ display:block; width:220px; max-width:60vw; height:auto; }}
      .urnivo-location {{ font-size:12px; color:#66756d; }}
    </style><header class="urnivo-masthead" aria-label="Urnivo">
      <h1><img class="urnivo-logo" src="{_logo_data_uri()}" alt="Urnivo" width="720" height="203"></h1>
      <div class="urnivo-location">{escape(config.election.canton)} · {escape(config.election.province)}</div>
    </header>'''


def public_overview(config, pipeline, candidates, updated: str) -> str:
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    results = candidate_results(pipeline.submissions, candidates).sort_values(
        ["votos", "orden"], ascending=[False, True], kind="stable"
    )
    return _overview(config, pipeline, updated, summary, results, candidate_visuals(candidates))


def _overview(config, pipeline, updated, summary, results, visuals) -> str:
    totals = election_totals(pipeline.submissions)
    lists_pending = results["lista"].astype(str).str.strip().str.lower().eq("por confirmar").all()
    candidate_class = "uv-candidates uv-lists-pending" if lists_pending else "uv-candidates"
    rows = []
    has_votes = int(results["votos"].sum()) > 0 if len(results) else False
    if not has_votes:
        # Before any count, catalog order must not read as a ranking.
        results = results.sort_values("nombre", key=lambda names: names.astype(str).str.casefold(), kind="stable")
    previous_votes, rank = None, 0
    for position, candidate in enumerate(results.itertuples(index=False), start=1):
        if candidate.votos != previous_votes:
            rank, previous_votes = position, candidate.votos  # equal votes share a position
        percent = f"{candidate.porcentaje:.2f}".replace(".", ",")
        share = max(0, min(float(candidate.porcentaje), 100))
        visual = visuals[str(candidate.candidate_id)]
        vote_word = "voto" if int(candidate.votos) == 1 else "votos"
        label = f"{candidate.nombre}: {percent}% de votos válidos, {_number(candidate.votos)} {vote_word}"
        party = str(candidate.lista).strip()
        party_html = f'<span class="uv-party">{escape(party)}</span>' if party and party.lower() != 'por confirmar' else ''
        rank_html = f'<span class="uv-rank" aria-hidden="true">{rank}</span>' if has_votes else ''
        # Real photo when present; otherwise the shared silhouette keeps the slot reserved.
        marker = f'<img class="uv-avatar" src="{visual["avatar"]}" alt="" aria-hidden="true" width="32" height="32">'
        rows.append(f"""
          <li class="uv-candidate" data-candidate-id="{escape(str(candidate.candidate_id), quote=True)}"
              style="--share:{share:.8f}%;--candidate-color:{escape(visual['color'], quote=True)}">
            <div class="uv-candidate-identity">
              {rank_html}
              <div class="uv-candidate-label"><div class="uv-name">{escape(str(candidate.nombre))}{party_html}</div></div>
            </div>
            <div class="uv-chart" role="img" aria-label="{escape(label, quote=True)}">
              <div class="uv-bar-scale">
                <div class="uv-vote-track"><div class="uv-vote-fill"></div></div>
                <div class="uv-bar-tip">
                  {marker}
                  <div class="uv-candidate-numbers"><strong class="uv-percent">{percent}%</strong>
                    <span class="uv-votes">{_number(candidate.votos)} <small>{vote_word}</small></span></div>
                </div>
              </div>
            </div>
          </li>""")
    empty_notice = "" if has_votes else (
        '<p class="uv-empty">Aún no hay votos contabilizados. Las candidaturas se muestran en orden alfabético.</p>')
    vote_items = [("Válidos", totals["votos_validos"])]
    if config.dashboard.show_blank_votes:
        vote_items.append(("Blancos", totals["votos_blancos"]))
    if config.dashboard.show_null_votes:
        vote_items.append(("Nulos", totals["votos_nulos"]))
    votes = "".join(f'<div><span>{label}</span><strong>{_number(value)}</strong></div>' for label, value in vote_items)
    states = [
        ("Esperadas", summary.expected), ("Validadas", summary.validated),
        ("Pendientes", summary.pending), ("Observadas", summary.observed),
        ("Duplicadas", summary.duplicated), ("Envíos rechazados", summary.rejected),
    ]
    state_html = "".join(f'<div><span>{label}</span><strong>{_number(value)}</strong></div>' for label, value in states)
    received_pct = f"{summary.received_pct:.2f}".replace(".", ",")
    electorate = ""
    if config.validation.check_reference_register and "electores" in pipeline.juntas.columns:
        juntas = pipeline.juntas
        total_electors = int(juntas["electores"].sum())
        men = int(juntas.loc[juntas["sexo_junta"] == "M", "electores"].sum())
        women = int(juntas.loc[juntas["sexo_junta"] == "F", "electores"].sum())
        provisional = "nota_padron" in juntas and juntas["nota_padron"].astype(str).str.strip().ne("").any()
        electorate = f'''<div class="uv-electorate"><span>Electores de referencia</span>
          <strong>{_number(total_electors)}</strong>
          <div>Hombres: {_number(men)} · Mujeres: {_number(women)}</div>
          {'<small>Incluye una cifra provisional pendiente de verificación.</small>' if provisional else ''}</div>'''
    simulation = config.system.mode.upper() == "SIMULATION"
    status = "MODO SIMULACIÓN · datos ficticios" if simulation else "Conteo preliminar"
    consistency = ""
    if config.dashboard.show_global_consistency:
        consistency = f'<span>Total contabilizado: <b>{_number(totals["total_contabilizado"])}</b> · Diferencia: <b>{_number(totals["diferencia_global"])}</b></span>'
    return f"""
    <style>
      .stMainBlockContainer {{ max-width:1400px; padding:4rem 2rem 1.5rem; }}
      .stMainBlockContainer [data-testid="stVerticalBlock"] {{ gap:0.75rem; }}
      .uv-overview {{ color:#172b22; font-size:14px; }}
      .uv-masthead {{ display:flex; align-items:center; justify-content:flex-end; gap:1rem; margin-bottom:0.65rem; }}
      .uv-identity {{ display:flex; align-items:center; gap:0.7rem; min-width:0; }}
      .uv-logo {{ display:grid; place-items:center; flex:0 0 38px; height:38px; border-radius:11px; background:#155c3c; color:white; font-size:24px; font-weight:800; }}
      .uv-identity h1 {{ font-family:inherit; font-size:27px; letter-spacing:-0.7px; line-height:1.15; margin:0; padding:0; font-weight:800; color:#172b22; }}
      .uv-identity h1 span {{ color:#17603f; }}
      .uv-subtitle {{ color:#66756d; font-size:12px; margin-top:3px; }}
      .uv-updated {{ text-align:right; color:#66756d; font-size:11px; line-height:1.4; flex-shrink:0; }}
      .uv-updated strong {{ display:block; font-size:13px; color:#263c30; font-weight:650; }}
      .uv-notice {{ display:flex; align-items:center; gap:0.7rem; padding:7px 11px; margin:12px 0 0; border-radius:8px; background:{'#fff8e6' if simulation else '#edf5f0'}; color:{'#805f18' if simulation else '#215c3e'}; font-size:11px; line-height:1.35; }}
      .uv-notice b {{ flex-shrink:0; }}
      .uv-grid {{ display:grid; grid-template-columns:minmax(0,1.8fr) minmax(290px,1fr); gap:14px; align-items:start; }}
      .uv-card {{ border:1px solid #dce5df; border-radius:12px; padding:16px 18px; background:#fff; min-width:0; }}
      .uv-card h2 {{ font-family:inherit; font-size:18px; font-weight:800; line-height:1.2; margin:0 0 12px; padding:0; letter-spacing:0.02em; color:#172b22; }}
      .uv-results {{ --name-width:230px; --tip-width:118px; --avatar-size:32px; }}
      .uv-chart-axis {{ display:grid; grid-template-columns:var(--name-width) minmax(0,1fr); gap:10px; margin-bottom:7px; color:#5d6d64; font-size:11px; }}
      .uv-chart-axis > span {{ align-self:end; }}
      .uv-chart-ticks {{ display:flex; justify-content:space-between; width:calc(100% - var(--tip-width)); min-width:0; }}
      .uv-overview .uv-candidates {{ list-style:none; padding:0; margin:0; display:grid; gap:3px; }}
      .uv-overview .uv-candidate {{ margin:0; padding:0; min-width:0; display:grid; grid-template-columns:var(--name-width) minmax(0,1fr); align-items:center; gap:10px; min-height:33px; }}
      .uv-candidate-identity {{ display:flex; align-items:center; gap:7px; min-width:0; }}
      .uv-rank {{ display:grid; place-items:center; width:19px; height:19px; flex:0 0 19px; background:#edf4ef; color:#17603f; border-radius:50%; font-size:11px; font-weight:750; }}
      .uv-candidate-label {{ min-width:0; }}
      .uv-name {{ display:flex; flex-wrap:wrap; align-items:center; gap:4px 6px; font-size:13px; line-height:1.25; font-weight:700; overflow-wrap:anywhere; }}
      .uv-party {{ display:inline-block; max-width:100%; padding:2px 5px; border-radius:5px; background:#eef4ef; color:#4f6456; font-size:11px; line-height:1.35; font-weight:600; overflow-wrap:anywhere; }}
      .uv-list {{ color:#69796f; font-size:10px; margin-top:2px; overflow-wrap:anywhere; }}
      .uv-chart {{ min-width:0; }}
      .uv-bar-scale {{ width:calc(100% - var(--tip-width)); position:relative; min-width:0; height:33px; display:flex; align-items:center; }}
      .uv-vote-track {{ width:100%; height:20px; border-radius:4px; background:transparent; }}
      .uv-vote-fill {{ width:var(--share); height:100%; background:var(--candidate-color); border-radius:4px 0 0 4px; }}
      .uv-bar-tip {{ position:absolute; left:var(--share); top:50%; transform:translateY(-50%); display:flex; align-items:center; gap:8px; width:var(--tip-width); padding-right:2px; background:#fff; }}
      .uv-avatar {{ display:block; width:var(--avatar-size); height:var(--avatar-size); flex:0 0 var(--avatar-size); border:2px solid var(--candidate-color); border-radius:50%; object-fit:cover; background:#eef3f0; }}
      .uv-dot {{ display:block; width:12px; height:12px; flex:0 0 12px; border-radius:50%; background:var(--candidate-color); margin-left:6px; }}
      .uv-empty {{ margin:0 0 10px; padding:8px 10px; border-radius:8px; background:#f3f6f4; color:#3f5247; font-size:13px; }}
      .uv-candidate-numbers {{ min-width:0; display:flex; flex-direction:column; align-items:flex-start; gap:1px; font-variant-numeric:tabular-nums; white-space:nowrap; }}
      .uv-percent {{ font-size:17px; font-weight:800; color:#172b22; line-height:1.1; }}
      .uv-votes {{ font-size:11px; font-weight:650; color:#4d6256; line-height:1.2; }}
      .uv-votes small {{ font-size:11px; font-weight:400; }}
      .uv-vote-totals {{ display:grid; grid-template-columns:repeat({len(vote_items)},1fr); margin-top:14px; padding-top:10px; border-top:1px solid #e4ebe6; gap:12px; }}
      .uv-vote-totals > div {{ display:block; }}
      .uv-vote-totals span {{ display:block; font-size:12px; color:#5d6d64; }}
      .uv-vote-totals strong {{ display:block; font-size:18px; color:#17603f; font-weight:800; }}
      .uv-footnote {{ display:flex; flex-wrap:wrap; justify-content:space-between; gap:3px 12px; font-size:11px; color:#5d6d64; margin-top:8px; line-height:1.35; }}
      .uv-jrv {{ background:#fbfdfb; }}
      .uv-jrv-top {{ display:flex; align-items:flex-end; justify-content:space-between; gap:10px; }}
      .uv-jrv-top > div > span {{ color:#69796f; font-size:11px; display:block; }}
      .uv-jrv-top strong {{ font-size:38px; font-weight:800; line-height:1.1; }}
      .uv-jrv-top strong small {{ color:#6b7b72; font-size:23px; font-weight:600; }}
      .uv-jrv-top > b {{ font-size:25px; color:#17603f; }}
      .uv-jrv-track {{ height:8px; background:#e5ede7; border-radius:4px; overflow:hidden; margin:10px 0 13px; }}
      .uv-jrv-track > div {{ height:100%; background:#22724f; border-radius:4px; }}
      .uv-jrv-states {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px 8px; border-top:1px solid #e1e9e3; padding-top:11px; }}
      .uv-jrv-states span {{ display:block; font-size:11px; color:#69796f; line-height:1.2; }}
      .uv-jrv-states strong {{ display:block; font-size:21px; font-weight:750; margin-top:2px; }}
      .uv-jrv-note {{ color:#5d6d64; font-size:11px; line-height:1.4; margin:10px 0 0; }}
      .uv-electorate {{ margin-top:12px; padding-top:10px; border-top:1px solid #e1e9e3; color:#69796f; font-size:11px; line-height:1.4; }}
      .uv-electorate > span {{ display:inline-block; margin-right:12px; }}
      .uv-electorate > strong {{ color:#17603f; font-size:23px; font-weight:800; }}
      .uv-electorate small {{ display:block; margin-top:3px; font-size:11px; }}
      .uv-mobile-jrv {{ display:none; justify-content:space-between; gap:8px; padding:8px 10px; margin-bottom:10px; background:#edf5f0; border-radius:7px; color:#17603f; font-size:12px; text-decoration:none; }}
      @media(max-width:1000px) {{
        .uv-grid {{ grid-template-columns:minmax(0,1fr); }}
        .uv-mobile-jrv {{ display:flex; }}
      }}
      .uv-lists-pending .uv-list {{ display:none; }}
      @media(max-width:700px) {{
        .stMainBlockContainer {{ padding:4rem 1rem 1rem; }}
        .uv-masthead {{ flex-wrap:wrap; gap:7px; }}
        .uv-identity h1 {{ font-size:23px; }}
        .uv-logo {{ flex-basis:32px; height:32px; font-size:21px; border-radius:9px; }}
        .uv-subtitle {{ font-size:10px; }}
        .uv-updated {{ width:100%; display:flex; justify-content:space-between; text-align:left; gap:6px; font-size:11px; }}
        .uv-updated strong {{ font-size:11px; }}
        .uv-updated .uv-zone {{ display:none; }}
        .uv-notice {{ flex-wrap:wrap; gap:2px; font-size:11px; margin-bottom:8px; padding:6px 8px; }}
        .uv-grid {{ grid-template-columns:minmax(0,1fr); gap:10px; }}
        .uv-card {{ padding:13px; }}
        .uv-card h2 {{ font-size:16px; margin-bottom:12px; }}
        .uv-mobile-jrv {{ display:flex; justify-content:space-between; gap:8px; padding:8px 10px; margin-bottom:10px; background:#edf5f0; border-radius:7px; color:#17603f; font-size:12px; text-decoration:none; }}
        .uv-results {{ --tip-width:104px; --avatar-size:28px; }}
        .uv-chart-axis {{ grid-template-columns:minmax(0,1fr); font-size:11px; }}
        .uv-chart-axis > span {{ display:none; }}
        .uv-overview .uv-candidate {{ grid-template-columns:minmax(0,1fr); gap:0; padding:5px 0; border-top:1px solid #edf2ee; }}
        .uv-overview .uv-candidate:first-child {{ border-top:0; }}
        .uv-candidate-identity {{ gap:0; }}
        .uv-rank {{ display:none; }}
        .uv-name {{ font-size:13px; }}
        .uv-bar-tip {{ gap:6px; }}
        .uv-vote-track {{ height:19px; }}
        .uv-percent {{ font-size:16px; }}
        .uv-votes {{ font-size:11px; }}
        .uv-vote-totals {{ gap:8px; }}
        .uv-vote-totals > div {{ display:block; }}
        .uv-vote-totals strong {{ display:block; font-size:17px; }}
      }}
      @media (max-width:360px) {{
        .uv-results {{ --tip-width:98px; --avatar-size:26px; }}
        .uv-percent {{ font-size:15px; }}
      }}
    </style>
    <div class="uv-overview">
      <header class="uv-masthead">
        <div class="uv-updated"><span>Última actualización de datos</span><strong>{escape(updated)}</strong><span class="uv-zone">Hora de Ecuador · UTC−5</span></div>
      </header>
      <a class="uv-mobile-jrv" href="#urnivo-jrv"><span>Avance de JRV</span><strong>{summary.received} / {summary.expected} recibidas · {received_pct}%</strong></a>
      <div class="uv-grid">
        <section class="uv-card uv-results" aria-labelledby="urnivo-results"><h2 id="urnivo-results">RESULTADOS ALCALDES</h2>
          <div class="uv-chart-axis" aria-hidden="true"><span>Votos válidos</span><div class="uv-chart-ticks"><span>0 %</span><span>50 %</span><span>100 %</span></div></div>
          {empty_notice}<ol class="{candidate_class}">{''.join(rows)}</ol>
          <div class="uv-vote-totals">{votes}</div>
          <div class="uv-footnote"><span>Porcentajes sobre votos válidos; blancos y nulos excluidos.{' Listas por confirmar.' if lists_pending else ''}</span>{consistency}</div>
        </section>
        <section class="uv-card uv-jrv" aria-labelledby="urnivo-jrv"><h2 id="urnivo-jrv">AVANCE DE JRV</h2>
          <div class="uv-jrv-top"><div><span>Juntas recibidas</span><strong>{summary.received} <small>/ {summary.expected}</small></strong></div><b>{received_pct}%</b></div>
          <div class="uv-jrv-track" role="img" aria-label="{received_pct}% de JRV recibidas"><div style="width:{summary.received_pct:.2f}%"></div></div>
          <div class="uv-jrv-states">{state_html}</div>
          <p class="uv-jrv-note">{_number(summary.included)} JRV aportan votos, incluidas las observadas con cifras contabilizables.</p>
          {electorate}
        </section>
      </div>
      <div class="uv-notice"><b>{status}</b><span>Conteo interno/preliminar. No constituye ni sustituye los resultados oficiales del CNE del Ecuador.</span></div>
    </div>
    """
