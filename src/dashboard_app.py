"""Dashboard renderer shared by the public pages and the administration entry point.

The page scripts (``app.py`` and ``views/*.py``) call :func:`render_dashboard`
directly; nothing here runs at import time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import html
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from src import dashboard_data
from src.admin_view import acta_correction_dialog, acta_label, render_admin_tools
from src.admin_store import StoreConflict
from src.alerts import assignment_progress, collection_audit, operational_alerts
from src.admin_auth import admin_authenticated, require_admin
from src.incidents import numeric_incident_report
from src.config import AppConfig, ConfigurationError, load_config
from src.markdown_safe import md_text
from src.metrics import (
    STATE_ORDER,
    build_summary,
    candidate_results,
    election_totals,
    progress_by_recinto,
)
from src.kobo_client import KoboError, deployment_status
from src.kobo_source import (
    build_kobo_client,
    list_configured_account_assets,
)
from src.public_view import public_masthead, public_overview
from src.processor import PipelineResult
from src.token_loader import KoboTokenError
from src.concejal_projection import render_projection


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = BASE_DIR / "config" / "election.yaml"
ECUADOR = ZoneInfo("America/Guayaquil")


def config_path() -> str:
    """Resolve ELECTION_CONFIG on every run (tests and deployments may change it)."""
    configured = Path(os.environ.get("ELECTION_CONFIG", str(DEFAULT_CONFIG_PATH)))
    return str((configured if configured.is_absolute() else BASE_DIR / configured).resolve())


@dataclass
class DashboardRun:
    """Everything a single script run renders from; replaces the old module globals."""

    public: bool
    projection: bool
    config_path: str
    catalog_revision: str
    config: AppConfig
    master: pd.DataFrame
    candidates: pd.DataFrame
    collectors: pd.DataFrame
    assignments: pd.DataFrame
    data_source: str
    source_stale: bool = False
    synchronization_label: str = ""


def csv_file_version(config: AppConfig) -> int:
    """Return a cheap cache/version marker without reading the complete CSV."""
    try:
        return config.data_path("submissions").stat().st_mtime_ns
    except FileNotFoundError:
        return 0


@st.cache_data(ttl=60, show_spinner=False)
def discover_kobo_assets(config_path: str) -> list[dict]:
    config = load_config(config_path)
    return list_configured_account_assets(config, dashboard_data.streamlit_secrets())


@st.cache_data(ttl=300, show_spinner=False)
def fetch_kobo_photo(config_path: str, attachment_url: str) -> tuple[bytes, str]:
    config = load_config(config_path)
    client = build_kobo_client(config, dashboard_data.streamlit_secrets())
    return client.download_attachment(attachment_url)


def integer_text(value: object) -> str:
    if pd.isna(value):
        return "—"
    return f"{int(value):,}".replace(",", ".")


def show_summary(summary) -> None:
    values = [
        ("Esperadas", summary.expected), ("Recibidas", summary.received),
        ("Validadas", summary.validated), ("Observadas", summary.observed),
        ("Duplicadas", summary.duplicated), ("Rechazadas", summary.rejected),
        ("Pendientes", summary.pending),
    ]
    stats = "".join(
        f"""
        <div class="jrv-progress__stat" data-label="{html.escape(label)}">
          <span>{html.escape(label)}</span><strong>{integer_text(value)}</strong>
        </div>
        """
        for label, value in values
    )
    st.subheader("AVANCE DE JRV")
    st.html(
        f"""
        <style>
          .jrv-progress {{
            border: 1px solid #dfe9e4; border-radius: 14px;
            padding: 1.15rem 1.25rem; background: #fbfdfc;
          }}
          .jrv-progress__top {{
            display: flex; justify-content: space-between; align-items: end;
            gap: 1rem; margin-bottom: 0.8rem;
          }}
          .jrv-progress__eyebrow {{
            display: block; color: #6d7973; font-size: 0.72rem;
            font-weight: 700; letter-spacing: 0.055em; text-transform: uppercase;
          }}
          .jrv-progress__count {{
            color: #17221d; font-size: clamp(1.65rem, 4vw, 2.5rem);
            font-weight: 820; line-height: 1.05;
          }}
          .jrv-progress__percentage {{
            color: #17603f; font-size: clamp(1.5rem, 3vw, 2.1rem);
            font-weight: 820; line-height: 1;
          }}
          .jrv-progress__track {{
            height: 0.55rem; border-radius: 999px; overflow: hidden;
            background: #e5ece8; margin-bottom: 1.05rem;
          }}
          .jrv-progress__bar {{
            height: 100%; border-radius: inherit;
            background: #22724f; transition: width 500ms ease;
          }}
          .jrv-progress__stats {{
            display: grid; grid-template-columns: repeat(7, minmax(0, 1fr));
            border-top: 1px solid #e2eae6; padding-top: 0.9rem;
          }}
          .jrv-progress__stat {{
            padding: 0 0.75rem; border-right: 1px solid #e2eae6;
          }}
          .jrv-progress__stat:first-child {{ padding-left: 0; }}
          .jrv-progress__stat:last-child {{ border-right: 0; padding-right: 0; }}
          .jrv-progress__stat span {{
            display: block; color: #76817c; font-size: 0.68rem;
            font-weight: 680; text-transform: uppercase; letter-spacing: 0.025em;
          }}
          .jrv-progress__stat strong {{
            display: block; color: #1e2a24; font-size: 1.15rem;
            margin-top: 0.18rem;
          }}
          @media (max-width: 850px) {{
            .jrv-progress__stats {{ grid-template-columns: repeat(4, 1fr); row-gap: 0.9rem; }}
            .jrv-progress__stat {{ border-right: 0; padding: 0; }}
          }}
          @media (max-width: 480px) {{
            .jrv-progress__stats {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
            .jrv-progress__percentage {{ font-size: 1.6rem; }}
          }}
        </style>
        <div class="jrv-progress">
          <div class="jrv-progress__top">
            <div>
              <span class="jrv-progress__eyebrow">JRV recibidas</span>
              <div class="jrv-progress__count">{summary.received} / {summary.expected}</div>
            </div>
            <div class="jrv-progress__percentage">{summary.received_pct:.2f}%</div>
          </div>
          <div class="jrv-progress__track" aria-label="{summary.received_pct:.2f}% procesado">
            <div class="jrv-progress__bar" style="width:{summary.received_pct:.2f}%"></div>
          </div>
          <div class="jrv-progress__stats">{stats}</div>
        </div>
        """
    )
    st.caption(
        f"Incluidas en el conteo: {summary.included} / {summary.expected}. "
        f"Sin observaciones: {summary.validated}. Las observaciones numéricas se cuentan y se advierten."
    )


def show_candidate_results(results: pd.DataFrame, config: AppConfig) -> None:
    ordered = results.reset_index(drop=False).rename(columns={"index": "catalog_order"})
    ordered = ordered.sort_values(
        ["votos", "catalog_order"], ascending=[False, True], kind="stable"
    ).reset_index(drop=True)
    leading_votes = max(int(ordered["votos"].max()), 1) if not ordered.empty else 1
    cards: list[str] = []
    for position, candidate in ordered.iterrows():
        percentage = float(candidate["porcentaje"])
        relative_width = min(
            max(int(candidate["votos"]) / leading_votes * 100, 0.0), 100.0
        )
        leader_class = " candidate-result--leader" if position == 0 else ""
        leader_badge = (
            '<span class="candidate-result__leader-badge">EN CABEZA</span>'
            if position == 0 and int(candidate["votos"]) > 0 else ""
        )
        percentage_html = (
            '<div class="candidate-result__percentage">'
            f"{percentage:.2f}%".replace(".", ",") + "</div>"
            if config.dashboard.show_candidate_percentages else ""
        )
        cards.append(
            f"""
            <div class="candidate-result{leader_class}">
              <div class="candidate-result__heading">
                <div class="candidate-result__identity">
                  <span class="candidate-result__rank">{position + 1}</span>
                  <div>
                    <div class="candidate-result__name">
                      {html.escape(str(candidate['nombre']))} {leader_badge}
                    </div>
                    <div class="candidate-result__list">{html.escape(str(candidate['lista']))}</div>
                  </div>
                </div>
                <div class="candidate-result__numbers">
                  <div class="candidate-result__votes">{integer_text(candidate['votos'])}</div>
                  <div class="candidate-result__votes-label">votos</div>
                </div>
              </div>
              <div class="candidate-result__chart" aria-label="{percentage:.2f}% de votos válidos">
                <div class="candidate-result__scale">
                  <div class="candidate-result__bar" style="width:{relative_width:.2f}%"></div>
                </div>
                {percentage_html}
              </div>
            </div>
            """
        )
    st.html(
        """
        <style>
          .candidate-results { display: grid; gap: 1.25rem; padding: 0.15rem 0 0.45rem; }
          .candidate-result {
            padding: 0.2rem 0;
          }
          .candidate-result__heading {
            display: flex; align-items: center; justify-content: space-between;
            gap: 1.25rem; margin-bottom: 0.5rem;
          }
          .candidate-result__identity { display: flex; align-items: center; gap: 0.8rem; min-width: 0; }
          .candidate-result__rank {
            display: grid; place-items: center; min-width: 1.8rem; height: 1.8rem;
            border-radius: 50%; background: #edf3f0; color: #17603f;
            font-size: 0.8rem; font-weight: 800;
          }
          .candidate-result--leader .candidate-result__rank { background: #17603f; color: white; }
          .candidate-result__name { color: #17221d; font-size: 1.05rem; font-weight: 750; line-height: 1.25; }
          .candidate-result__list { color: #6b7771; font-size: 0.82rem; margin-top: 0.15rem; }
          .candidate-result__leader-badge {
            display: inline-block; margin-left: 0.45rem; padding: 0.18rem 0.42rem;
            border-radius: 999px; background: #e6f3ec; color: #17603f;
            font-size: 0.62rem; font-weight: 850; letter-spacing: 0.05em;
            vertical-align: 0.14rem;
          }
          .candidate-result__numbers {
            display: grid; grid-template-columns: auto auto; align-items: baseline;
            column-gap: 0.35rem; text-align: right; white-space: nowrap;
          }
          .candidate-result__votes { color: #17221d; font-size: 1.25rem; font-weight: 800; }
          .candidate-result__votes-label { color: #7a8580; font-size: 0.72rem; }
          .candidate-result__chart {
            display: flex; align-items: center; gap: 0.85rem; width: 100%;
            min-height: 2.55rem;
          }
          .candidate-result__scale { flex: 1 1 auto; min-width: 0; }
          .candidate-result__bar {
            height: 2.55rem; min-width: 3px; border-radius: 0 6px 6px 0;
            background: linear-gradient(90deg, #17603f, #2f9b6b);
            transition: width 650ms ease;
            box-shadow: 0 3px 8px rgba(23, 96, 63, 0.13);
          }
          .candidate-result--leader .candidate-result__bar {
            background: linear-gradient(90deg, #0f4b30, #23835a);
          }
          .candidate-result__percentage {
            color: #17603f; font-size: clamp(1.45rem, 3vw, 2.15rem);
            font-weight: 850; line-height: 1; white-space: nowrap;
            width: clamp(5.2rem, 10vw, 7rem); text-align: left;
          }
          @media (max-width: 640px) {
            .candidate-result__heading { align-items: flex-start; }
            .candidate-result__name { font-size: 0.95rem; }
            .candidate-result__votes { font-size: 1rem; }
            .candidate-result__bar { height: 2.35rem; }
            .candidate-result__chart { min-height: 2.35rem; gap: 0.45rem; }
          }
        </style>
        <div class="candidate-results">
        """ + "".join(cards) + "</div>",
    )
    if config.dashboard.show_candidate_percentages:
        st.caption(
            "Porcentaje = votos de la candidatura / votos válidos × 100. "
            "Blancos y nulos no integran el denominador. La longitud de cada barra "
            "es relativa a la candidatura con más votos; no representa avance hacia 100%."
        )


def show_vote_breakdown(totals: dict[str, int], config: AppConfig) -> None:
    items = [("Votos válidos", totals["votos_validos"])]
    if config.dashboard.show_blank_votes:
        items.append(("Blancos", totals["votos_blancos"]))
    if config.dashboard.show_null_votes:
        items.append(("Nulos", totals["votos_nulos"]))
    rows = "".join(
        f"""
        <div class="vote-breakdown__row">
          <span class="vote-breakdown__label">{html.escape(label)}</span>
          <strong class="vote-breakdown__value">{integer_text(value)}</strong>
        </div>
        """
        for label, value in items
    )
    st.html(
        """
        <style>
          .vote-breakdown {
            background: #16583b;
            color: #ffffff;
            border-radius: 12px;
            padding: 0.3rem 1.05rem;
            box-shadow: 0 6px 18px rgba(21, 92, 60, 0.11);
          }
          .vote-breakdown__row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1rem;
            padding: 0.85rem 0;
            border-bottom: 1px solid rgba(255, 255, 255, 0.18);
          }
          .vote-breakdown__row:last-child { border-bottom: 0; }
          .vote-breakdown__label {
            color: rgba(255, 255, 255, 0.78);
            font-size: 0.78rem;
            font-weight: 650;
            letter-spacing: 0.035em;
            text-transform: uppercase;
          }
          .vote-breakdown__value {
            color: #ffffff;
            font-size: clamp(1.45rem, 3vw, 2.05rem);
            font-weight: 800;
            line-height: 1;
          }
        </style>
        <div class="vote-breakdown">
        """ + rows + "</div>"
    )


def show_control_table(frame: pd.DataFrame, empty_message: str) -> str | None:
    if frame.empty:
        st.info(empty_message)
        return None
    display = frame[[
            "codigo_jrv", "estado", "conflicto_duplicado", "recinto", "numero_junta", "sexo_junta",
            "incluida_en_conteo", "motivos_validacion", "usuario_recolector", "fecha_envio", "hora_envio",
        ]].reset_index(drop=True)
    event = st.dataframe(
        display.style.apply(
            lambda row: ["background-color: #fee2e2; color: #991b1b" if row["estado"] == "OBSERVADA" or row["conflicto_duplicado"] else ""] * len(row),
            axis=1,
        ),
        hide_index=True, width="stretch", key="jrv-control-table",
        on_select="rerun", selection_mode="single-row",
    )
    selected_rows = event.selection.rows
    if not selected_rows:
        return None
    return str(display.iloc[selected_rows[0]]["codigo_jrv"])


def show_pending(frame: pd.DataFrame) -> None:
    st.subheader("Juntas pendientes")
    st.caption("Diferencia entre las JRV activas del catálogo y los códigos recibidos.")
    pending = frame.loc[frame["estado"] == "PENDIENTE"]
    if pending.empty:
        st.success("No hay JRV pendientes para los filtros seleccionados.")
    else:
        st.dataframe(
            pending[["codigo_jrv", "recinto", "numero_junta", "sexo_junta"]],
            hide_index=True, width="stretch",
        )


def show_observed(frame: pd.DataFrame, config: AppConfig) -> None:
    st.subheader("Juntas observadas")
    observed = frame.loc[frame["estado"] == "OBSERVADA"].copy()
    if observed.empty:
        st.success("No hay JRV observadas para los filtros seleccionados.")
        return
    observed["incluida_en_conteo"] = observed["incluida_en_conteo"].map({True: "SÍ", False: "NO"})
    st.warning("Las observaciones numéricas no detienen el conteo. Consulte la columna de inclusión para cada acta.")
    st.dataframe(
        observed[[
            "codigo_jrv", "recinto", *(["electores"] if config.validation.check_reference_register and "electores" in observed else []), "total_sufragantes", "total_contabilizado",
            "diferencia", "motivos_validacion", "usuario_recolector", "hora_envio",
            "incluida_en_conteo",
        ]],
        hide_index=True, width="stretch",
    )


def show_duplicates(filtered_juntas: pd.DataFrame, submissions: pd.DataFrame) -> None:
    st.subheader("Juntas duplicadas")
    codes = set(filtered_juntas.loc[filtered_juntas["cantidad_envios"] > 1, "codigo_jrv"])
    rows = submissions.loc[
        submissions["codigo_jrv"].isin(codes) & ~submissions["rechazada_seguridad"]
    ]
    if rows.empty:
        st.success("No hay JRV duplicadas para los filtros seleccionados.")
        return
    st.warning("Solo el envío seleccionado aporta al conteo. Los demás quedan pendientes o descartados por revisión.")
    st.dataframe(
        rows[[
            "codigo_jrv", "codigo_reporte", "orden_envio", "recibido_ecuador", "estado", "incluida_en_conteo", "submission_id", "usuario_recolector",
            "votos_validos", "votos_blancos", "votos_nulos",
            "total_contabilizado", "total_sufragantes", "motivos_validacion",
        ]],
        hide_index=True, width="stretch",
    )


def show_nonexistent(submissions: pd.DataFrame) -> None:
    st.subheader("Submissions con JRV inexistente")
    if submissions.empty:
        st.success("No existen submissions con códigos ajenos al catálogo.")
        return
    st.error("Estos submissions no se incluyen en métricas ni resultados.")
    st.dataframe(
        submissions[[
            "submission_id", "codigo_jrv", "estado", "usuario_recolector",
            "fecha_envio", "hora_envio", "motivos_validacion",
        ]],
        hide_index=True, width="stretch",
    )


def show_rejected(submissions: pd.DataFrame) -> None:
    st.subheader("Envíos rechazados por seguridad")
    if submissions.empty:
        st.success("No existen envíos rechazados.")
        return
    st.error(
        "Estos envíos se conservan para auditoría, pero no cuentan como JRV recibidas, "
        "no participan en duplicados y nunca modifican los resultados."
    )
    st.dataframe(
        submissions[[
            "submission_id", "codigo_jrv", "usuario_recolector", "fecha_envio",
            "hora_envio", "motivos_validacion",
        ]],
        hide_index=True, width="stretch",
    )


def show_photo(record: pd.Series, config: AppConfig, *, key_prefix="", automatic=False) -> None:
    raw_reference = record.get("foto_acta", "")
    reference = "" if pd.isna(raw_reference) else str(raw_reference).strip()
    if not reference:
        st.warning("Fotografía del acta ausente.")
        return
    if automatic or st.button("VER ACTA", key=f"{key_prefix}photo-{record['submission_id']}"):
        if config.system.data_source.lower() == "kobo":
            attachment = record.get("kobo_attachment")
            attachment = attachment if isinstance(attachment, dict) else {}
            attachment_url = str(
                attachment.get("download_url") or attachment.get("download_small_url") or ""
            ).strip()
            if not attachment_url:
                st.error("Kobo reportó la fotografía, pero no una URL autenticable de descarga.")
            else:
                try:
                    image_bytes, _ = fetch_kobo_photo(config_path(), attachment_url)
                    st.image(image_bytes, caption="Acta recibida desde Kobo — conteo no oficial")
                except (KoboError, KoboTokenError, ValueError, OSError) as error:
                    st.error(f"No se pudo obtener el acta de Kobo: {md_text(error)}")
        else:
            photo_path = (config.project_root / reference).resolve()
            if photo_path.is_relative_to(config.project_root) and photo_path.is_file():
                st.image(str(photo_path), caption="Acta ficticia de simulación — no oficial")
            else:
                st.error("La evidencia simulada no está disponible localmente.")
    if config.system.data_source.lower() == "kobo":
        st.caption("La imagen se descarga desde Kobo mediante el backend autenticado; el token no llega al navegador.")
    else:
        st.caption("Evidencia ficticia local usada exclusivamente en simulación.")


def show_vote_detail(candidate_votes: dict, candidates: pd.DataFrame) -> None:
    active = candidates.loc[candidates["activo"]].sort_values("orden")
    records = list(active.itertuples(index=False))
    for start in range(0, len(records), 4):
        batch = records[start : start + 4]
        columns = st.columns(len(batch))
        for column, candidate in zip(columns, batch):
            column.metric(
                f"{md_text(candidate.nombre)} · {md_text(candidate.lista)}",
                integer_text(candidate_votes.get(candidate.candidate_id)),
            )


def show_submission_detail(
    record: pd.Series, candidates: pd.DataFrame, config: AppConfig, *, key_prefix="", photo_only=False
) -> None:
    # Every value below comes from field workers or catalogs: render it literally.
    if photo_only:
        show_photo(record, config, key_prefix=key_prefix, automatic=True)
        return
    st.markdown(f"##### Reporte {md_text(record['codigo_reporte'])}")
    st.caption(
        f"Recepción: {md_text(record['recibido_ecuador'])} · Orden en esta JRV: {md_text(record['orden_envio'])} · "
        f"Envío fuente: {md_text(record['submission_id'])}"
    )
    st.write("**Incluido en conteo:** " + ("SÍ" if record["incluida_en_conteo"] else "NO"))
    if str(record.get("numero_acta", "") or "").strip() or str(record.get("numero_control", "") or "").strip():
        identity = st.columns(2)
        identity[0].write(f"**Número de acta:** {md_text(record['numero_acta'])}")
        identity[1].write(f"**Número de control:** {md_text(record['numero_control'])}")
    st.markdown("**Resultados reportados**")
    show_vote_detail(record["candidate_votes"], candidates)
    totals = st.columns(5)
    fields = [
        ("Votos válidos", "votos_validos"), ("Blancos", "votos_blancos"),
        ("Nulos", "votos_nulos"), ("Suma de votos", "total_contabilizado"),
        ("Personas que votaron", "total_sufragantes"),
    ]
    for column, (label, field) in zip(totals, fields):
        column.metric(label, integer_text(record[field]))
    state_columns = st.columns(2)
    state_columns[0].metric("Estado", record["estado"])
    state_columns[1].metric("Diferencia", integer_text(record["diferencia"]))
    if record["validation_errors"]:
        st.error("Errores: " + "; ".join(md_text(error) for error in record["validation_errors"]))
    else:
        st.success("Sin errores de validación.")
    st.write(f"**Recolector:** {md_text(record['usuario_recolector'])}")
    st.write(f"**Fecha y hora:** {md_text(record['fecha_envio'])} · {md_text(record['hora_envio'])}")
    st.write(f"**Observación:** {md_text(record['observacion_delegado']) or 'Sin observación'}")
    if config.validation.check_reference_register and pd.notna(record.get("ausentes")):
        st.write(f"**Ausentes:** {integer_text(record['ausentes'])}")
    show_photo(record, config, key_prefix=key_prefix)


def show_jrv_detail(
    code: str,
    juntas: pd.DataFrame,
    submissions: pd.DataFrame,
    candidates: pd.DataFrame,
    config: AppConfig,
) -> None:
    junta = juntas.loc[juntas["codigo_jrv"] == code].iloc[0]
    st.markdown(f"#### {md_text(code)}")
    st.write(
        f"**Provincia:** {md_text(junta['provincia'])} · **Cantón:** {md_text(junta['canton'])} · "
        f"**Parroquia:** {md_text(junta['parroquia'])}"
    )
    st.write(
        f"**Recinto:** {md_text(junta['recinto'])} ({md_text(junta['codigo_recinto'])}) · "
        f"**Junta:** {md_text(junta['numero_junta'])} · **Sexo:** {md_text(junta['sexo_junta'])}"
    )
    if config.validation.check_reference_register and "electores" in junta:
        st.write(f"**Electores de referencia:** {integer_text(junta['electores'])}")
    if junta.get("direccion", ""):
        st.write(f"**Dirección:** {md_text(junta['direccion'])}")
    if config.validation.check_reference_register and junta.get("nota_padron", ""):
        st.warning(md_text(junta["nota_padron"]))
    records = submissions.loc[submissions["codigo_jrv"] == code]
    if records.empty:
        st.info("JRV pendiente: todavía no existe ningún submission.")
        return
    for _, record in records.iterrows():
        with st.container(border=True):
            show_submission_detail(record, candidates, config)


def _render_admin_header(config: AppConfig) -> None:
    st.title(config.election.name.upper())
    if config.system.mode.upper() == "SIMULATION":
        st.warning(
            "MODO SIMULACIÓN · Este sistema genera un conteo interno/preliminar y no "
            "constituye ni sustituye los resultados oficiales del Consejo Nacional Electoral del Ecuador."
        )
    else:
        st.info(
            "CONTEO INTERNO/PRELIMINAR · No constituye ni sustituye los resultados "
            "oficiales del Consejo Nacional Electoral del Ecuador."
        )


def _render_admin_sidebar(run: DashboardRun) -> bool:
    config, data_source = run.config, run.data_source
    with st.sidebar:
        st.header("Configuración")
        st.text_input("Elección", value=config.election.id, disabled=True)
        st.text_input("Dignidad", value=config.election.office, disabled=True)
        st.text_input("Modo", value=config.system.mode, disabled=True)
        st.text_input(
            "Fuente de datos",
            value="KoboToolbox" if data_source == "kobo" else "CSV simulado",
            disabled=True,
        )
        if data_source == "kobo":
            return st.button("Actualizar ahora", type="primary")
    return False


def _show_missing_kobo_asset(run: DashboardRun) -> None:
    st.error("Falta `kobo.asset_uid`; no se cargarán datos de simulación como reemplazo.")
    if run.public:
        st.stop()
    try:
        assets = discover_kobo_assets(run.config_path)
    except (KoboError, KoboTokenError, ValueError, OSError) as error:
        st.error(f"No se pudo consultar los proyectos KoboToolbox: {md_text(error)}")
    else:
        st.subheader("Proyectos Kobo accesibles")
        if not assets:
            st.info("La cuenta Kobo está autenticada, pero no tiene proyectos accesibles.")
        else:
            safe_assets = pd.DataFrame([
                {
                    "uid": asset.get("uid", ""),
                    "name": asset.get("name", "(sin nombre)"),
                    "deployment": deployment_status(asset),
                }
                for asset in assets
            ])
            st.dataframe(safe_assets, hide_index=True, width="stretch")
            st.warning("Configure el UID correcto; no se selecciona uno automáticamente.")
    st.stop()


def _synchronized_label(source_result) -> str:
    return source_result.synchronized_at.astimezone(ECUADOR).strftime("%d/%m/%Y · %H:%M:%S")


def _load_kobo_pipeline(run: DashboardRun, refresh_clicked: bool, refresh_bucket: int):
    if not run.config.kobo.asset_uid:
        _show_missing_kobo_asset(run)
    if "kobo_refresh_nonce" not in st.session_state:
        st.session_state.kobo_refresh_nonce = 0
    if refresh_clicked:
        st.session_state.kobo_refresh_nonce += 1
    try:
        source_result, pipeline = dashboard_data.load_kobo_data(
            run.config_path, refresh_bucket, st.session_state.kobo_refresh_nonce,
        )
        run.synchronization_label = _synchronized_label(source_result)
        return source_result, pipeline
    except StoreConflict:
        st.rerun()
    except (KoboError, KoboTokenError, ValueError, OSError) as error:
        if run.public:
            st.error("No se pudo actualizar la información. Se volverá a intentar automáticamente.")
        else:
            st.error(f"No se pudo actualizar KoboToolbox: {md_text(error)}")
        # The last good download is shared by every session of this process, so a
        # first-time visitor during an outage still sees the retained count. It is
        # reprocessed under the current administrative revision. Config/catalog/
        # validation changes alter its key and therefore invalidate it.
        source_result = dashboard_data.retained_kobo_result(run.config_path, run.catalog_revision)
        if source_result is None:
            st.error("No hay una sincronización Kobo anterior disponible. El conteo permanece vacío.")
            st.stop()
        try:
            pipeline = dashboard_data.reprocess_source(
                source_result.submissions, run.config_path, run.catalog_revision
            )
        except StoreConflict:
            st.rerun()
        run.source_stale = True
        run.synchronization_label = (
            _synchronized_label(source_result) + " (última sincronización conservada)"
        )
        return source_result, pipeline


def _render_admin_source_notices(run: DashboardRun, pipeline: PipelineResult, source_result) -> None:
    config, data_source = run.config, run.data_source
    with st.sidebar:
        if data_source == "kobo" and source_result is not None:
            st.caption(f"Última sincronización: {run.synchronization_label}")
            st.caption(f"Submissions recibidos: {source_result.submission_count}")
            st.caption(f"Proyecto: {md_text(source_result.asset_name)}")
        else:
            st.caption("KoboToolbox no se consulta con la fuente CSV.")

    if data_source == "kobo" and source_result is not None:
        st.caption(
            f"Fuente de datos: KoboToolbox · Última sincronización: {run.synchronization_label} · "
            f"Submissions recibidos: {source_result.submission_count}"
        )
        if not source_result.schema_report.ok:
            st.warning("El formulario Kobo no coincide completamente con el modelo esperado.")
            with st.expander("Ver informe de compatibilidad del formulario"):
                st.code(source_result.schema_report.as_text())

    if not config.validation.validate_totals:
        st.warning("El control numérico está desactivado en la configuración.")
    else:
        incidents = numeric_incident_report(pipeline.submissions)
        if not incidents.empty:
            st.error(
                f"ALERTA NUMÉRICA: {incidents['codigo_jrv'].nunique()} JRV con diferencias. "
                "Las diferencias no excluyen sus votos del conteo; corríjalas en Gestión administrativa → Alertas."
            )
            with st.expander("Resumen de diferencias de todas las actas"):
                st.dataframe(
                    incidents[["codigo_jrv", "incluida_en_conteo", "submission_id", "reportado", "referencia", "diferencia", "padron_provisional", "mensaje", "estado"]].rename(columns={
                        "incluida_en_conteo": "Incluida en conteo", "codigo_jrv": "JRV", "submission_id": "Envío", "reportado": "Reportado",
                        "referencia": "Referencia", "diferencia": "Diferencia",
                        "padron_provisional": "Padrón provisional", "mensaje": "Motivo", "estado": "Estado",
                    }), hide_index=True, width="stretch", height=190,
                )
                st.caption("Revise cada diferencia contra la fotografía y el total de sufragantes. La alerta no determina la causa.")
        elif pipeline.submissions.empty:
            st.caption("Control numérico activo. Todavía no hay actas para comprobar.")
        else:
            review = pipeline.submissions["estado"].isin(["OBSERVADA", "DUPLICADA", "RECHAZADA"])
            if review.any():
                st.warning(f"REVISIÓN PENDIENTE: {int(review.sum())} envío(s) con observaciones, duplicados o rechazo. Consulta los motivos y su inclusión en el control de JRV.")
            else:
                st.caption("Control numérico activo. Sin diferencias numéricas detectadas en los envíos procesados.")
    pending_duplicates = pipeline.juntas.loc[pipeline.juntas.conflicto_duplicado]
    duplicate_count = len(pending_duplicates)
    if duplicate_count:
        version_count = int(pending_duplicates.cantidad_envios.sum())
        st.warning(
            f"DUPLICADOS PENDIENTES: {duplicate_count} mesa(s), {version_count} versiones en total "
            f"({version_count - duplicate_count} envíos adicionales). "
            "Elija una versión por mesa en Gestión administrativa → Alertas."
        )
    else:
        st.caption("Duplicados pendientes: 0 mesas.")


def render_results_view(run: DashboardRun, current_pipeline: PipelineResult) -> None:
    config, candidates = run.config, run.candidates
    if run.projection:
        render_projection(config, current_pipeline, candidates, show_back_link=True)
        if run.source_stale:
            st.warning("Conexión interrumpida. La proyección utiliza la última sincronización conservada; puede estar desactualizada.")
        return
    if run.public:
        if run.data_source == "csv":
            updated = datetime.fromtimestamp(
                csv_file_version(config) / 1_000_000_000, ECUADOR
            ).strftime("%d/%m/%Y · %H:%M:%S")
        else:
            updated = run.synchronization_label
        st.html(public_overview(config, current_pipeline, candidates, updated))
        if run.source_stale:
            st.warning("Conexión interrumpida. Se muestran los últimos resultados disponibles; pueden estar desactualizados.")
    else:
        summary = build_summary(current_pipeline.juntas, current_pipeline.submissions)
        with st.container(border=True, key="results-overview"):
            st.header("RESULTADOS")
            results = candidate_results(current_pipeline.submissions, candidates)
            totals = election_totals(current_pipeline.submissions)
            left, right = st.columns([3, 1], gap="large", vertical_alignment="top")
            with left:
                show_candidate_results(results, config)
            with right:
                show_vote_breakdown(totals, config)

            if config.dashboard.show_global_consistency:
                global_cards = st.columns(3, gap="large")
                global_cards[0].metric(
                    "Total sufragios contabilizados",
                    integer_text(totals["total_contabilizado"]),
                )
                global_cards[1].metric(
                    "Total sufragantes reportados",
                    integer_text(totals["total_sufragantes_reportados"]),
                )
                global_cards[2].metric(
                    "Diferencia global", integer_text(totals["diferencia_global"])
                )
                if totals["diferencia_global"] == 0:
                    st.success("Los totales globales coinciden. Revise también las alertas de cada acta: diferencias opuestas pueden compensarse.")
                else:
                    st.warning("La suma de votos y las personas reportadas difieren. Revise las actas con alertas.")

        st.divider()
        show_summary(summary)
        if summary.rejected:
            st.error(
                f"Hay {summary.rejected} envío(s) rechazado(s) por seguridad. No cuentan como "
                "JRV recibidas ni participan en resultados o duplicados."
            )
        if not current_pipeline.nonexistent_submissions.empty:
            st.warning(
                f"Hay {len(current_pipeline.nonexistent_submissions)} submission(s) con código "
                "de JRV inexistente. No cuentan como JRV recibidas."
            )

    st.header("PROGRESO POR RECINTO")
    progress = progress_by_recinto(current_pipeline.juntas)
    progress_display = progress.copy()
    progress_display["porcentaje_procesado"] = progress_display[
        "porcentaje_procesado"
    ].map(lambda value: f"{value:.2f}%")
    if run.public:
        progress_display = progress_display[
            ["recinto", "jrv_incluidas", "jrv_esperadas", "porcentaje_procesado"]
        ].rename(columns={
            "recinto": "Recinto", "jrv_incluidas": "Incluidas",
            "jrv_esperadas": "Esperadas", "porcentaje_procesado": "Recibidas (%)",
        })
        if config.validation.check_reference_register and "electores" in current_pipeline.juntas:
            electors_by_recinto = current_pipeline.juntas.groupby("recinto")["electores"].sum()
            progress_display["Electores"] = progress_display["Recinto"].map(electors_by_recinto)
        progress_display["Recinto"] = progress_display["Recinto"].str.replace("Unidad Educativa", "U.E.", regex=False)
    st.dataframe(
        progress_display, hide_index=True, width="stretch",
        column_config={"Recinto": st.column_config.TextColumn(width="large")} if run.public else None,
    )


def render_collection_view(run: DashboardRun, current_pipeline: PipelineResult) -> None:
    config, master, candidates = run.config, run.master, run.candidates
    collectors, assignments = run.collectors, run.assignments
    st.header("RECOLECCIÓN")
    audit = collection_audit(collectors, assignments, current_pipeline.submissions)
    acta_alerts_tab, collection_tab, assignment_tab, alerts_tab = st.tabs([
        "🚨 Alertas de actas", "Actividad por recolector", "Cobertura de asignaciones", "Alertas operativas",
    ])
    with acta_alerts_tab:
        observations = current_pipeline.submissions.loc[
            (current_pipeline.submissions["estado"].isin(["OBSERVADA", "DUPLICADA", "RECHAZADA"]) | current_pipeline.submissions["conflicto_duplicado"] | current_pipeline.submissions["decision_desactualizada"])
        ].copy()
        if observations.empty:
            st.success("No hay alertas de actas.")
        else:
            st.warning(f"{len(observations)} acta(s) requieren revisión. Las observaciones numéricas mantienen sus votos en el conteo.")
            observations["incluida_en_conteo"] = observations["incluida_en_conteo"].map({True: "SÍ", False: "NO"})
            st.dataframe(observations[[
                "codigo_jrv", "codigo_reporte", "recibido_ecuador", "orden_envio", "submission_id", "estado",
                "incluida_en_conteo", "total_contabilizado", "total_sufragantes", "diferencia",
                "motivos_validacion", "usuario_recolector", "fecha_envio", "hora_envio",
            ]].rename(columns={"codigo_jrv": "JRV", "incluida_en_conteo": "Incluida en conteo", "motivos_validacion": "Motivo"}), hide_index=True, width="stretch")
            editable = current_pipeline.submissions.loc[
                current_pipeline.submissions.submission_key.isin(observations.submission_key)
                & ~current_pipeline.submissions.rechazada_seguridad
                & current_pipeline.submissions.en_catalogo & current_pipeline.submissions.jrv_activa
            ]
            if not editable.empty:
                labels = {row.submission_key: acta_label(row) for row in editable.itertuples()}
                selected_acta = st.selectbox("Acta con alerta a corregir", list(labels), format_func=labels.get, key="alert_acta_selected")
                if st.button("Corregir acta seleccionada", key="alert_edit_acta"):
                    acta_correction_dialog(config, master, candidates, collectors, assignments, current_pipeline, run.catalog_revision, selected_acta, show_submission_detail)
    with collection_tab:
        st.caption("Herramienta operativa; no representa un ranking de personas.")
        st.dataframe(audit, hide_index=True, width="stretch")
    with assignment_tab:
        coverage = assignment_progress(
            collectors, assignments, master, current_pipeline.juntas
        )
        st.dataframe(coverage, hide_index=True, width="stretch")
    with alerts_tab:
        alerts = operational_alerts(
            collectors, assignments, master, current_pipeline.juntas,
            current_pipeline.submissions,
        )
        if alerts.empty:
            st.success("No existen alertas operativas.")
        else:
            st.dataframe(alerts, hide_index=True, width="stretch")

    st.divider()
    st.header("CONTROL DE JRV")
    st.caption("Seleccione una fila de la tabla **Todas** para abrir su detalle.")
    filters = st.columns(3)
    selected_recintos = filters[0].multiselect(
        "Recinto", sorted(current_pipeline.juntas["recinto"].unique())
    )
    selected_states = filters[1].multiselect("Estado", STATE_ORDER)
    selected_sexes = filters[2].multiselect(
        "Sexo de junta", sorted(current_pipeline.juntas["sexo_junta"].unique())
    )
    filtered = current_pipeline.juntas.copy()
    if selected_recintos:
        filtered = filtered.loc[filtered["recinto"].isin(selected_recintos)]
    if selected_states:
        state_filter = filtered["estado"].isin(selected_states)
        if "DUPLICADA" in selected_states:
            state_filter |= filtered["conflicto_duplicado"]
        filtered = filtered.loc[state_filter]
    if selected_sexes:
        filtered = filtered.loc[filtered["sexo_junta"].isin(selected_sexes)]

    tabs = st.tabs([
        "Todas", "Juntas pendientes", "Juntas observadas", "Juntas duplicadas",
        "Envíos rechazados", "JRV inexistentes",
    ])
    selected_code = None
    with tabs[0]:
        selected_code = show_control_table(
            filtered, "No hay JRV para los filtros seleccionados."
        )
    with tabs[1]:
        show_pending(filtered)
    with tabs[2]:
        show_observed(filtered, config)
    with tabs[3]:
        show_duplicates(filtered, current_pipeline.submissions)
    with tabs[4]:
        show_rejected(current_pipeline.rejected_submissions)
    with tabs[5]:
        show_nonexistent(current_pipeline.nonexistent_submissions)

    st.header("DETALLE DE UNA JRV")
    if filtered.empty:
        st.info("Ajuste los filtros para seleccionar una JRV.")
    elif selected_code is None:
        st.info(
            "Haga clic en una fila de la tabla **Todas** para ver aquí el detalle "
            "de la JRV."
        )
    else:
        show_jrv_detail(
            selected_code, current_pipeline.juntas, current_pipeline.submissions,
            candidates, config,
        )


TABS_CSS = (
    """
    <style>
      div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] {
        width: 100%;
        display: flex;
        gap: 0.45rem;
        padding: 0.35rem;
        margin-bottom: 0.7rem;
        border-radius: 12px;
        background: #edf4f0;
      }
      div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] > div[data-testid="stTab"] {
        flex: 1 1 0;
        display: flex;
        align-items: center;
        justify-content: center;
        min-height: 2.9rem;
        padding: 0.55rem 1rem;
        border-radius: 9px;
        color: #405048;
        font-weight: 750;
        letter-spacing: 0.015em;
      }
      div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] > div[data-testid="stTab"][data-selected="true"] {
        background: #155c3c;
        color: #ffffff;
        box-shadow: 0 3px 10px rgba(21, 92, 60, 0.14);
      }
      div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] > div[data-testid="stTab"][data-selected="true"] p {
        color: #ffffff;
      }
      div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] .react-aria-SelectionIndicator {
        display: none;
      }
      @media (max-width: 640px) {
        div[data-testid="stTabs"] > div[data-rac] > div[role="tablist"] > div[data-testid="stTab"] {
          min-height: 2.65rem;
          padding: 0.45rem 0.5rem;
          font-size: 0.78rem;
        }
      }
    </style>
    """
)


def _source_footer(run: DashboardRun) -> None:
    config = run.config
    st.caption(
        f"Fuente: {'KoboToolbox' if run.data_source == 'kobo' else 'datos ficticios CSV'} · "
        f"{config.election.office} · {config.election.canton}, {config.election.province}."
    )


def _render_public_tabs(run: DashboardRun, pipeline: PipelineResult, auto_refresh: bool) -> None:
    config, candidates = run.config, run.candidates
    st.html(public_masthead(config))
    if run.projection:
        results_tab, projection_tab = st.container(), None
    else:
        results_tab, projection_tab = st.tabs(["Alcaldes", "Concejales"])
    with results_tab:
        _render_live_results(run, pipeline, auto_refresh)
    if projection_tab is not None:
        with projection_tab:
            if auto_refresh:
                @st.fragment(run_every=config.dashboard.auto_refresh_seconds)
                def live_projection_fragment() -> None:
                    if dashboard_data.catalog_version(run.config_path) != run.catalog_revision:
                        st.rerun()
                    latest = dashboard_data.load_csv_data(run.config_path, csv_file_version(config))
                    render_projection(config, latest, candidates)
                live_projection_fragment()
            else:
                render_projection(config, pipeline, candidates)
            if run.source_stale:
                st.warning("Conexión interrumpida. La proyección utiliza la última sincronización conservada.")
    _source_footer(run)


def _render_live_results(run: DashboardRun, pipeline: PipelineResult, auto_refresh: bool) -> None:
    if not auto_refresh:
        render_results_view(run, pipeline)
        return

    @st.fragment(run_every=run.config.dashboard.auto_refresh_seconds)
    def live_results_fragment() -> None:
        if not run.public and not admin_authenticated():
            st.rerun()
        if dashboard_data.catalog_version(run.config_path) != run.catalog_revision:
            st.rerun()
        latest = dashboard_data.load_csv_data(run.config_path, csv_file_version(run.config))
        st.caption(
            "Actualización automática cada "
            f"{run.config.dashboard.auto_refresh_seconds} segundos"
        )
        render_results_view(run, latest)

    live_results_fragment()


def _render_admin_tabs(
    run: DashboardRun, pipeline: PipelineResult, pipeline_csv_version: int, auto_refresh: bool,
) -> None:
    config = run.config
    results_tab, control_tab, administration_tab = st.tabs(["📊 RESULTADOS EN VIVO", "📋 RECOLECCIÓN Y CONTROL", "⚙️ GESTIÓN ADMINISTRATIVA"])
    with results_tab:
        _render_live_results(run, pipeline, auto_refresh)

    snapshot_pipeline = pipeline
    snapshot_version = csv_file_version(config) if run.data_source == "csv" else 0
    snapshot_key = f"collection_snapshot:{run.config_path}:{run.catalog_revision}"
    if auto_refresh:
        if snapshot_key not in st.session_state:
            st.session_state[snapshot_key] = (snapshot_version, pipeline)
        snapshot_version, snapshot_pipeline = st.session_state[snapshot_key]

    with control_tab:
        if auto_refresh:
            @st.fragment(run_every=config.dashboard.auto_refresh_seconds)
            def collection_update_notice() -> None:
                if not admin_authenticated():
                    st.rerun()
                latest_version = csv_file_version(config)
                if latest_version == snapshot_version:
                    st.caption("La vista de control está actualizada.")
                    return
                latest = dashboard_data.load_csv_data(run.config_path, latest_version)
                previous_count = len(snapshot_pipeline.submissions)
                latest_count = len(latest.submissions)
                difference = latest_count - previous_count
                if difference > 0:
                    message = f"Llegaron {difference} acta(s) nueva(s)."
                elif difference < 0:
                    message = "Comenzó una nueva simulación y hay datos nuevos disponibles."
                else:
                    message = "Hay cambios nuevos disponibles."
                st.info(message)
                if st.button("Actualizar recolección", type="primary"):
                    st.session_state[snapshot_key] = (latest_version, latest)
                    st.rerun()

            collection_update_notice()
        render_collection_view(run, snapshot_pipeline)

    with administration_tab:
        if auto_refresh:
            admin_visible_version = pipeline_csv_version
            admin_visible_count = len(pipeline.submissions)

            @st.fragment(run_every=config.dashboard.auto_refresh_seconds)
            def administration_update_notice() -> None:
                if not admin_authenticated():
                    st.rerun()
                if csv_file_version(config) == admin_visible_version:
                    return
                latest = dashboard_data.load_csv_data(run.config_path, csv_file_version(config))
                difference = len(latest.submissions) - admin_visible_count
                message = f"Llegaron {difference} envío(s) nuevo(s), que pueden incluir duplicados." if difference > 0 else "Hay datos nuevos disponibles."
                st.info(message + " Actualice para revisarlos; la edición actual permanece estable.")
                if st.button("Actualizar actas y alertas", key="admin_refresh_submissions", type="primary"):
                    st.rerun()

            administration_update_notice()
        render_admin_tools(run.config, run.master, run.candidates, run.collectors, run.assignments, pipeline, run.config_path, run.catalog_revision, show_submission_detail)

    st.divider()
    _source_footer(run)


def render_dashboard(*, public: bool = False, projection: bool = False, standalone: bool = False) -> None:
    """Render one dashboard page.

    ``public`` renders the anonymous results page; otherwise authentication is
    required before any operational data is read. ``projection`` renders the
    separate council projection page. ``standalone`` is used by ``streamlit run
    app.py`` (no st.navigation router has configured the page).
    """
    if standalone:
        st.set_page_config(page_title="Urnivo · Administración", page_icon="🗳️", layout="wide")
    if not public:
        require_admin()  # st.stop() before any private data is loaded.

    path = config_path()
    try:
        catalog_revision = dashboard_data.catalog_version(path)
        config, master, candidates, collectors, assignments = dashboard_data.load_catalogs(path)
    except StoreConflict:
        st.rerun()
    except (FileNotFoundError, ValueError, ConfigurationError, pd.errors.ParserError) as error:
        st.title("Error de configuración")
        st.error(str(error))
        st.stop()

    run = DashboardRun(
        public=public, projection=projection, config_path=path, catalog_revision=catalog_revision,
        config=config, master=master, candidates=candidates, collectors=collectors,
        assignments=assignments, data_source=config.system.data_source.strip().lower(),
    )

    if not public:
        _render_admin_header(config)
    refresh_clicked = False if public else _render_admin_sidebar(run)

    refresh_seconds = config.dashboard.refresh_seconds
    refresh_bucket = int(time.time() // refresh_seconds)

    @st.fragment(run_every=refresh_seconds)
    def dashboard_revision_refresh() -> None:
        if not public and not admin_authenticated():
            st.rerun()
        # The first invocation of each full run must not trigger another rerun.
        current_bucket = int(time.time() // refresh_seconds)
        if (
            (run.data_source == "kobo" and current_bucket != refresh_bucket)
            or dashboard_data.catalog_version(path) != catalog_revision
        ):
            st.rerun()

    dashboard_revision_refresh()

    # Keep the main tabs at a stable layout position as notices appear/disappear.
    pipeline_csv_version = 0
    with st.container(key="dashboard-source-status"):
        source_result = None
        if run.data_source == "csv":
            try:
                pipeline_csv_version = csv_file_version(config)
                pipeline = dashboard_data.load_csv_data(path, pipeline_csv_version)
            except StoreConflict:
                st.rerun()
            run.synchronization_label = datetime.fromtimestamp(
                csv_file_version(config) / 1_000_000_000, ECUADOR
            ).strftime("%d/%m/%Y · %H:%M:%S")
        else:
            source_result, pipeline = _load_kobo_pipeline(run, refresh_clicked, refresh_bucket)

        if dashboard_data.catalog_version(path) != catalog_revision:
            st.rerun()

        if not public:
            _render_admin_source_notices(run, pipeline, source_result)

    st.html(TABS_CSS)
    auto_refresh = run.data_source == "csv" and config.dashboard.auto_refresh_seconds > 0
    if public:
        _render_public_tabs(run, pipeline, auto_refresh)
        return
    _render_admin_tabs(run, pipeline, pipeline_csv_version, auto_refresh)
