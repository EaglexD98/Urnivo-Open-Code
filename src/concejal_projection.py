"""A separate, explicitly hypothetical projection from the mayoral vote totals."""
from fractions import Fraction
from html import escape

import pandas as pd
import streamlit as st
import yaml

from src.dhondt import allocate_seats
from src.candidate_visuals import candidate_visuals
from src.metrics import build_summary, candidate_results


def projection_settings(config):
    path = config.project_root / "config/concejales.yaml"
    if not path.exists():
        return {"enabled": False}
    settings = yaml.safe_load(path.read_text())
    if not isinstance(settings, dict):
        raise ValueError("La configuración de la proyección debe ser un objeto.")
    if settings.get("enabled"):
        allocate_seats({}, settings.get("seats"))
    return settings


def _decimal(value):
    # Formatting never participates in ordering or assigning seats.
    return f"{float(value):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def load_council_candidates(config):
    path = config.project_root / "data/concejales.csv"
    if not path.exists():
        return {}
    roster = pd.read_csv(path, dtype=str, keep_default_na=False)
    return {(row.candidate_id, int(row.orden)): row.nombre.strip() or "N/A"
            for row in roster.itertuples()}


def projection_cards(results, allocation, summary, seats, visuals, *, simulation=False, roster=None):
    roster = roster or {}
    recipients = results.copy()
    recipients["seats"] = recipients.candidate_id.map(allocation.seats)
    recipients = recipients.loc[recipients.seats > 0].sort_values(
        ["seats", "votos", "orden"], ascending=[False, False, True])
    cards, positions = [], []
    for row in recipients.itertuples():
        visual = visuals[str(row.candidate_id)]
        color = escape(visual["color"], quote=True)
        party = str(row.lista).strip()
        name = escape(party if party and party.lower() != 'por confirmar' else "Lista N/A")
        count = int(row.seats)
        council_names = ''.join(
            f'<li>{escape(member)}</li>' if (member := roster.get((str(row.candidate_id), position), "N/A")) != "N/A"
            else '<li class="cp-missing">Nombre pendiente</li>'
            for position in range(1, count + 1))
        for _ in range(count):
            positions.append(f'<span style="--seat-color:{color}" title="{name}"></span>')
        votes = f"{int(row.votos):,}".replace(",", ".")
        cards.append(f'''<article class="cp-card" data-projection-id="{escape(str(row.candidate_id), quote=True)}" data-seats="{count}" style="--seat-color:{color}">
          <div class="cp-person"><h3>{name}</h3><ol class="cp-council">{council_names}</ol><p>{votes} votos</p></div>
          <div class="cp-count"><strong>{count}</strong><span>{'puesto' if count == 1 else 'puestos'}</span></div>
        </article>''')
    if allocation.has_votes:
        positions += ['<span class="cp-pending" title="Puesto pendiente por empate"></span>'] * allocation.pending
    else:
        positions = ['<span class="cp-pending" title="Puesto sin asignar"></span>'] * seats
    mode = " · Datos simulados" if simulation else ""
    filled = sum(allocation.seats.values())
    return f'''<style>
      .cp-shell {{ color:#17352a; margin:0 0 18px; }}
      .cp-hero {{ background:#fff; border:1px solid #dce5df; border-radius:12px; padding:16px 18px; }}
      .cp-shell h1 {{ font-family:inherit; font-size:18px; font-weight:800; letter-spacing:0.02em; text-transform:uppercase; line-height:1.2; padding:0; margin:0; color:#172b22; }}
      .cp-hero p {{ font-size:14px; color:#63776b; margin:0; }}
      .cp-stats {{ display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin-top:14px; align-items:end; }}
      .cp-stats span {{ display:block; color:#5d6d64; font-size:12px; }}
      .cp-stats strong {{ display:block; color:#1d5036; font-size:25px; margin-top:3px; font-weight:750; }}
      .cp-strip {{ display:flex; gap:7px; margin-top:20px; }}
      .cp-strip span {{ flex:1; height:9px; border-radius:10px; background:var(--seat-color); }}
      .cp-strip .cp-pending {{ background:#d5ded8; }}
      .cp-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; margin-top:18px; }}
      .cp-card {{ display:flex; align-items:center; gap:13px; border:1px solid #e0e7e2; border-left:4px solid var(--seat-color); border-radius:13px; padding:20px 17px; background:#fff; min-width:0; }}
      .cp-card img {{ width:46px; height:46px; border-radius:50%; object-fit:cover; border:2px solid var(--seat-color); flex-shrink:0; }}
      .cp-person {{ flex:1; min-width:0; }}
      .cp-person h3 {{ display:flex; flex-wrap:wrap; align-items:center; gap:7px; font-size:17px; line-height:1.25; margin:0; padding:0; color:#20372a; font-weight:750; overflow-wrap:anywhere; }}
      .cp-party {{ display:inline-block; max-width:100%; font-size:10px; line-height:1.4; font-weight:600; padding:3px 7px; border-radius:6px; color:#496451; background:#f0f5f1; overflow-wrap:anywhere; }}
      .cp-note {{ font-size:12px; color:#5d6d64; margin:16px 0 0; }}
      .cp-person p {{ color:#5d6d64; font-size:12px; margin:6px 0 0; }}
      .cp-council {{ margin:10px 0 0; padding-left:22px; color:#314b3c; font-size:14px; }}
      .cp-council li {{ padding:3px 0; overflow-wrap:anywhere; }}
      .cp-council .cp-missing {{ color:#6b7b72; font-style:italic; }}
      .cp-count {{ text-align:right; flex-shrink:0; }}
      .cp-count strong {{ font-size:35px; line-height:1; color:var(--seat-color); display:block; font-weight:800; }}
      .cp-count span {{ display:block; font-size:11px; color:#5d6d64; margin-top:6px; }}
      @media(max-width:760px) {{ .cp-grid {{ grid-template-columns:1fr; }} .cp-hero {{ padding:13px; }} .cp-shell h1 {{ font-size:16px; }} .cp-stats strong {{ font-size:21px; }} .cp-card {{ padding:17px 13px; }} .cp-person h3 {{ font-size:15px; }} }}
    </style><section class="cp-shell" aria-label="Resultados concejales">
      <header class="cp-hero"><h1>Resultados concejales</h1>
        <div class="cp-stats"><div><span>Puestos</span><strong>{filled} / {seats}</strong></div>
          <div><span>Mesas incluidas</span><strong>{summary.included} / {summary.expected}</strong></div>
          <div><span>Listas participantes</span><strong>{len(results)}</strong></div></div>
        <div class="cp-strip" aria-hidden="true">{''.join(positions)}</div>
      </header><div class="cp-grid">{''.join(cards)}</div><p class="cp-note">Estimación orientativa{mode}.</p></section>'''


def render_projection(config, pipeline, candidates, *, show_back_link=False):
    if show_back_link:
        st.markdown("[← Volver al dashboard](/)")
    try:
        settings = projection_settings(config)
    except (OSError, ValueError, yaml.YAMLError):
        st.error("No se puede calcular la proyección. Revise la configuración de puestos y su fuente.")
        return
    if not settings.get("enabled"):
        st.info("La proyección no está habilitada para esta configuración.")
        return
    seats = settings["seats"]
    results = candidate_results(pipeline.submissions, candidates)
    votes = {str(row.candidate_id): int(row.votos) for row in results.itertuples()}
    allocation = allocate_seats(votes, seats)
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    st.html(projection_cards(results, allocation, summary, seats, candidate_visuals(candidates),
                             simulation=config.system.mode.upper() == "SIMULATION",
                             roster=load_council_candidates(config)))
    labels = {str(row.candidate_id): str(row.lista) for row in results.itertuples()}
    if not allocation.has_votes:
        st.info("Todavía no hay votos contabilizados. No se asignan puestos hasta recibirlos.")
    elif allocation.pending:
        tied = ", ".join(labels[key] for key in allocation.tied_lists)
        st.warning(f"Hay {allocation.pending} puesto(s) pendientes por empate exacto entre: {tied}. No se aplica un desempate automático.")
    with st.expander("Ver cálculo D’Hondt y cocientes"):
        st.caption("Nombre pendiente: concejal sin nombre registrado todavía. CREO, ADN y MCC: nombres transcritos de las capturas del portal CNE facilitadas para este proyecto.")
        st.info("Esta estimación supone que las listas de concejales reciben los mismos votos que sus candidaturas a alcalde. No utiliza actas de concejales.")
        source_label = settings.get("source_label", "Referencia de puestos")
        source_url = settings.get("source_url", "")
        st.markdown(f"**Puestos a repartir: {seats}.** [Fuente: {source_label}]({source_url})" if source_url else f"**Puestos a repartir: {seats}.** {source_label}")
        if not settings.get("current_election_confirmed", False):
            st.warning("Falta confirmar la vigencia de esta referencia de puestos para la elección actual.")
        if results.lista.astype(str).str.lower().eq("por confirmar").any():
            st.caption("Los números de lista siguen por confirmar. Los nombres cargados identifican las referencias; no son nombres de concejales electos.")
        if not allocation.has_votes:
            st.caption("El cálculo se mostrará cuando haya votos contabilizados.")
            return
        st.caption("Se divide cada votación entre 1, 2, 3… hasta el número de puestos. El cálculo compara fracciones exactas; los dos decimales son solo de presentación.")
        matrix = []
        for row in results.sort_values("orden").itertuples():
            matrix.append({"Referencia": labels[str(row.candidate_id)], "Votos": int(row.votos),
                           **{f"÷ {divisor}": _decimal(Fraction(int(row.votos), divisor)) for divisor in range(1, seats + 1)}})
        st.dataframe(pd.DataFrame(matrix), hide_index=True, width="stretch")
        ranking = [{"Referencia": labels[item.list_id], "Divisor": item.divisor,
                    "Cociente": _decimal(item.value), "Situación": item.status}
                   for item in allocation.ranking]
        st.dataframe(pd.DataFrame(ranking), hide_index=True, width="stretch")
