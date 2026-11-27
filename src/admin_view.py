"""Authenticated administration UI; all saves validate current values and use CAS."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from src import admin_actions as actions
from src import admin_store as store
from src.admin_auth import admin_authenticated
from src.config import validate_configuration
from src.data_loader import MAX_SAFE_INTEGER, load_master
from src.markdown_safe import md_text
from src.metrics import election_totals
from src import processor


def _actor():
    return str(st.session_state.get("urnivo_admin_session", {}).get("username", "administrador"))


def _commit(config, proposed, revision, *, clear_reason=None):
    if not admin_authenticated():
        raise ValueError("La sesión administrativa expiró.")
    store.save_election(config, proposed, expected=revision)
    if clear_reason:
        st.session_state["admin_clear_reason"] = clear_reason
    st.session_state["admin_saved_notice"] = "Cambio guardado. Resultados y alertas recalculados."
    st.rerun()


def _totals_view(values, *, include_electors=True):
    columns = st.columns(3)
    items = [("juntas", "Mesas activas"), ("juntas_hombres", "Mesas de hombres"), ("juntas_mujeres", "Mesas de mujeres")]
    if include_electors:
        items = [("electores", "Total electores"), ("hombres", "Electores hombres"), ("mujeres", "Electoras mujeres"), *items]
    for index, (key, label) in enumerate(items):
        columns[index % 3].metric(label, f"{values[key]:,}".replace(",", "."))


def _recalculate(config, candidates, collectors, assignments, pipeline, proposed_master, state):
    updated = processor.process_submissions(
        proposed_master, pipeline.source_submissions, candidates, validation_settings=config.validation,
        collectors=collectors, assignments=assignments, decisions=state.get("decisions", {}),
        corrections=state.get("corrections", {}),
        source_namespace=f"{store.scope(config)}:{config.system.data_source}:{config.kobo.asset_uid if config.system.data_source == 'kobo' else config.data_path('submissions').name}",
    )
    actions.attach_effects(state, pipeline, updated)
    return updated


def _preview(config, master, candidates, collectors, assignments, pipeline, proposed_master, state):
    updated = _recalculate(config, candidates, collectors, assignments, pipeline, proposed_master, state)
    before, after = election_totals(pipeline.submissions), election_totals(updated.submissions)
    st.write(f"**Conteo:** {before['total_contabilizado']} → {after['total_contabilizado']} sufragios.")
    old_incidents = sum(map(len, pipeline.submissions.numeric_incidents))
    new_incidents = sum(map(len, updated.submissions.numeric_incidents))
    st.write(f"**Incidencias numéricas:** {old_incidents} → {new_incidents}.")
    return updated


def _number(value):
    try:
        number = float(value)
        return int(number) if number.is_integer() and 0 <= number <= MAX_SAFE_INTEGER else None
    except (TypeError, ValueError, OverflowError):
        return None


def acta_label(row):
    alert = " · REVISAR" if row.validation_errors or row.correccion_desactualizada else ""
    return f"Mesa {row.codigo_jrv} · llegó {row.recibido_ecuador} · envío {row.orden_envio}{alert}"


def _check_line(votes, voters):
    """One line that says whether the votes add up to the people who voted."""
    if votes is None or voters is None:
        st.info("Complete todas las cifras para comprobar la suma.")
        return
    difference = votes - voters
    if difference:
        st.warning(f"No cuadra: los votos suman {votes} y votaron {voters} personas "
                   f"({abs(difference)} votos {'más' if difference > 0 else 'menos'}).")
    else:
        st.success(f"Cuadra: {votes} votos = {voters} personas que votaron.")


def _ordered_candidates(candidates):
    return candidates.loc[candidates.activo].sort_values("orden")


DEFAULT_ACTA_REASON = "Cifras corregidas al comparar con la foto del acta"
ACCEPT_REASON = "La diferencia está en el acta original; se confirmó con la foto"


def render_acta_editor(config, master, candidates, collectors, assignments, pipeline, version, selected_key, detail_renderer, *, prefix="acta"):
    """Edit the voters and votes of one acta, next to its photo."""
    try:
        if not admin_authenticated():
            raise ValueError("La sesión administrativa expiró.")
        root, revision = store.snapshot()
        if version.rsplit(":", 1)[-1] != revision:
            raise ValueError("Hay cambios más recientes. Actualice la página antes de editar.")
        state = store.election_state(config, root)
        row = pipeline.submissions.loc[pipeline.submissions.submission_key == selected_key].iloc[0]
        if row.rechazada_seguridad:
            raise ValueError("Esta acta está rechazada por autorización y no puede editarse desde aquí.")
        numeric_messages = {item["mensaje"] for item in row.numeric_incidents}
        for message in row.validation_errors:
            if message not in numeric_messages and message != processor.DUPLICATE_REASON:
                st.warning(md_text(message))
        if not row.incluida_en_conteo and row.estado in {"DUPLICADA", "DESCARTADA"}:
            st.caption("Este envío no suma votos: es un duplicado de su mesa.")
        elif not row.incluida_en_conteo:
            st.caption("Esta acta no suma votos hasta que sus cifras sean válidas.")
        key = f"{prefix}:{selected_key}:{row.source_fingerprint}:{version}"
        photo, form = st.columns([2, 3], gap="large")
        with photo:
            if st.toggle("Ver foto del acta", value=True, key=f"{prefix}:photo:{selected_key}"):
                detail_renderer(row, candidates, config, key_prefix=f"{prefix}-", photo_only=True)
        with form:
            values = {}
            top = st.columns(3)
            values["total_sufragantes"] = top[0].number_input(
                "Personas que votaron", min_value=0, step=1, value=_number(row.total_sufragantes),
                key=f"{key}:total_sufragantes", help="Total de sufragantes escrito en el acta.")
            values["votos_blancos"] = top[1].number_input("Blancos", min_value=0, step=1, value=_number(row.votos_blancos), key=f"{key}:votos_blancos")
            values["votos_nulos"] = top[2].number_input("Nulos", min_value=0, step=1, value=_number(row.votos_nulos), key=f"{key}:votos_nulos")
            columns = st.columns(3)
            for index, candidate in enumerate(_ordered_candidates(candidates).itertuples()):
                field = candidate.campo_votos
                values[field] = columns[index % 3].number_input(
                    str(candidate.nombre), min_value=0, step=1, help=str(candidate.lista),
                    value=_number(row[field]), key=f"{key}:{field}")
            electorate = master.loc[master.codigo_jrv == row.codigo_jrv].iloc[0].get("electores")
            electores = _number(electorate)
            values["ausentes"] = None
            if config.validation.check_reference_register:
                with st.expander("Padrón y ausentes"):
                    columns = st.columns(2)
                    electores = columns[0].number_input("Electores de la junta", min_value=1, step=1, value=_number(electorate), key=f"{key}:electores")
                    values["ausentes"] = columns[1].number_input("Ausentes", min_value=0, step=1, value=_number(row.ausentes), key=f"{key}:ausentes")
            votes = [value for field, value in values.items() if field.startswith("votos_")]
            total = sum(votes) if all(value is not None for value in votes) else None
            _check_line(total, values["total_sufragantes"])
            numeric_fields = [field for field in values if config.validation.check_reference_register or field != "ausentes"]
            dirty = any(values[field] != _number(row.get(field)) for field in numeric_fields)
            dirty = dirty or (config.validation.check_reference_register and electores != _number(electorate)) or bool(row.correccion_desactualizada)
            reason = st.text_input("Nota (opcional)", key=f"{key}:reason", placeholder=DEFAULT_ACTA_REASON)
            mismatch = any(item["tipo"] == "VOTOS_NO_COINCIDEN_CON_FIRMAS" for item in row.numeric_incidents)
            save_column, accept_column = st.columns(2)
            save = save_column.button("Guardar corrección", type="primary", key=f"{key}:save",
                                      disabled=store.get_store() is None or not dirty, width="stretch")
            accept = False
            if mismatch and not dirty:
                accept = accept_column.button("Dejar así: el acta tiene esta diferencia", key=f"{key}:accept",
                                              disabled=store.get_store() is None, width="stretch")
            if save or accept:
                if accept:
                    values = {field: _number(row.get(field)) for field in values}
                    if not config.validation.check_reference_register:
                        values["ausentes"] = None
                proposed = actions.correct_acta(
                    state, load_master(config.data_path("jrv")), pipeline, candidates, config, collectors, assignments,
                    selected_key, values, electores, actor=_actor(),
                    reason=reason.strip() or (ACCEPT_REASON if accept else DEFAULT_ACTA_REASON),
                    accept_difference=accept,
                )
                proposed_master = actions.effective_master(load_master(config.data_path("jrv")), proposed)
                _recalculate(config, candidates, collectors, assignments, pipeline, proposed_master, proposed)
                _commit(config, proposed, revision, clear_reason=f"{key}:reason")
    except (store.StoreError, ValueError) as error:
        st.error(md_text(error))


@st.dialog("Corregir acta", width="large")
def acta_correction_dialog(config, master, candidates, collectors, assignments, pipeline, version, selected_key, detail_renderer):
    render_acta_editor(config, master, candidates, collectors, assignments, pipeline, version, selected_key, detail_renderer, prefix="acta-dialog")


def _version_table(group, candidates):
    """Side-by-side figures of every version received for one mesa."""
    fields = [("Personas que votaron", "total_sufragantes"), ("Suma de votos", "total_contabilizado"),
              ("Blancos", "votos_blancos"), ("Nulos", "votos_nulos")]
    fields += [(f"{c.nombre} ({c.lista})", c.campo_votos) for c in _ordered_candidates(candidates).itertuples()]
    table = {}
    for position, (_, record) in enumerate(group.iterrows(), start=1):
        numbers = [_number(record[field]) for _, field in fields]
        table[f"Envío {position}"] = [str(record["recibido_ecuador"]).split(" ")[-1]] + ["—" if value is None else str(value) for value in numbers]
    frame = pd.DataFrame(table, index=["Llegó"] + [label for label, _ in fields])
    frame.insert(0, "Cambia", ["" if index == 0 or len(set(values)) == 1 else "●" for index, values in enumerate(frame.values.tolist())])
    return frame


def render_duplicate_card(config, master, candidates, collectors, assignments, pipeline, version, state, revision, code, detail_renderer):
    records = pipeline.submissions.loc[~pipeline.submissions.rechazada_seguridad]
    group = records.loc[records.codigo_jrv == code].sort_values("orden_envio")
    st.caption("Compare con la foto y elija el envío correcto. Los demás se descartan y no suman votos.")
    table = _version_table(group, candidates)
    st.dataframe(table, width="stretch", height=35 * (len(table) + 1) + 3)
    columns = st.columns(len(group))
    for position, (column, record) in enumerate(zip(columns, group.itertuples()), start=1):
        with column:
            st.markdown(f"**Envío {position}**")
            if st.toggle("Ver foto", key=f"dup-photo:{record.submission_key}"):
                detail_renderer(pipeline.submissions.loc[record.Index], candidates, config, key_prefix=f"dup-{position}-", photo_only=True)
            usable = bool(record.numeros_contabilizables)
            if st.button(f"Usar envío {position}", key=f"dup-use:{code}:{record.submission_key}:{version}", type="primary",
                         disabled=store.get_store() is None or not usable, width="stretch"):
                proposed = actions.choose_submission(state, pipeline.submissions, code, record.submission_key, actor=_actor(),
                                                     reason=f"Se eligió el envío {position} ({record.recibido_ecuador}) para la mesa {code}")
                _recalculate(config, candidates, collectors, assignments, pipeline, master, proposed)
                _commit(config, proposed, revision)
            if not usable:
                st.caption("No se puede usar: tiene cifras inválidas o le falta la foto.")


def _mismatch_summary(row):
    incident = next((item for item in row.numeric_incidents if item["tipo"] == "VOTOS_NO_COINCIDEN_CON_FIRMAS"), None)
    if incident:
        return f"votos {incident['reportado']} ≠ votantes {incident['referencia']} ({incident['diferencia']:+d})"
    if row.correccion_desactualizada:
        return "el envío cambió después de corregirlo"
    return "; ".join(str(message) for message in row.validation_errors)[:90]


def render_alert_inbox(config, master, candidates, collectors, assignments, pipeline, version, state, revision, detail_renderer):
    submissions = pipeline.submissions
    eligible = submissions.loc[~submissions.rechazada_seguridad & submissions.en_catalogo & submissions.jrv_activa]
    duplicate_codes = sorted(set(eligible.loc[eligible.conflicto_duplicado | eligible.decision_desactualizada, "codigo_jrv"]))
    actas = eligible.loc[
        ~eligible.estado.isin(["DESCARTADA", "DUPLICADA"]) & ~eligible.codigo_jrv.isin(duplicate_codes)
        & (eligible.validation_errors.map(bool) | eligible.correccion_desactualizada)
    ].sort_values(["codigo_jrv", "orden_envio"])
    pending = len(duplicate_codes) + len(actas)
    if not pending:
        st.success("Todo en orden: no hay alertas pendientes.")
    else:
        st.markdown(f"**{pending} alerta{'s' if pending != 1 else ''} pendiente{'s' if pending != 1 else ''}.** Al resolver cada una, desaparece de esta lista.")
    first = True
    for code in duplicate_codes:
        count = int((eligible.codigo_jrv == code).sum())
        with st.expander(f"Mesa {code} · llegaron {count} envíos: elija cuál vale", expanded=first):
            render_duplicate_card(config, master, candidates, collectors, assignments, pipeline, version, state, revision, code, detail_renderer)
        first = False
    for row in actas.itertuples():
        with st.expander(f"Mesa {row.codigo_jrv} · {_mismatch_summary(row)}", expanded=first):
            render_acta_editor(config, master, candidates, collectors, assignments, pipeline, version, row.submission_key, detail_renderer)
        first = False
    others = eligible.loc[~eligible.submission_key.isin(actas.submission_key) & eligible.estado.ne("DESCARTADA")]
    if not others.empty:
        with st.expander("Corregir otra acta (sin alerta)"):
            labels = {row.submission_key: acta_label(row) for row in others.sort_values(["codigo_jrv", "orden_envio"]).itertuples()}
            selected = st.selectbox("Acta", list(labels), format_func=labels.get, key="acta_selected")
            render_acta_editor(config, master, candidates, collectors, assignments, pipeline, version, selected, detail_renderer, prefix="acta-any")


def render_admin_tools(config, master, candidates, collectors, assignments, pipeline, config_path, version, detail_renderer):
    st.header("GESTIÓN ADMINISTRATIVA")
    if st.session_state.get("admin_clear_reason"):
        st.session_state[st.session_state.pop("admin_clear_reason")] = ""
    notice = st.empty()
    if st.session_state.get("admin_saved_notice"):
        notice.success(st.session_state.pop("admin_saved_notice"))
    root, revision = store.snapshot()
    if version.rsplit(":", 1)[-1] != revision:
        st.warning("Hay cambios más recientes. Actualice la página antes de editar.")
        return
    state = store.election_state(config, root)
    original = load_master(config.data_path("jrv"))
    writable = store.get_store() is not None
    if not writable:
        st.warning("Las herramientas están listas. Falta conectar el almacenamiento persistente en Secrets para guardar cambios.")
        with st.expander("Conectar almacenamiento privado"):
            st.markdown("En **Manage app → Settings → Secrets**, añada esta sección al final. Use un token de GitHub con acceso a este repositorio y permiso **Contents: Read and write**.")
            st.code('[admin_storage]\nrepository = "TU_USUARIO/TU_REPOSITORIO"\nbranch = "urnivo-state"\ntoken = "PEGAR_TOKEN_AQUI"', language="toml")
    elif store.settings()["local_path"]:
        st.caption("Simulacro: las correcciones se guardan en este ordenador.")
    else:
        st.caption("Cambios guardados en almacenamiento privado compartido. El panel público los consulta automáticamente.")
    actas, padron, history, backup = st.tabs(["Alertas", "Mesas y recintos", "Historial y reversiones", "Respaldos"])
    try:
        with actas:
            render_alert_inbox(config, master, candidates, collectors, assignments, pipeline, version, state, revision, detail_renderer)
        with padron:
            reference_enabled = config.validation.check_reference_register
            st.subheader("Mesas que esperamos recibir")
            _totals_view(actions.totals(master), include_electors=reference_enabled)
            st.caption("Este listado identifica las mesas, su recinto y si están activas. Se usa para conocer qué mesas faltan y a quién corresponde cada reporte.")
            st.caption("Para retirar una mesa, desactívela. Las mesas con actas recibidas conservan su identificación; los votos se corrigen en Alertas.")
            st.subheader("Editar mesas y recintos")
            st.info("Edite las celdas de la tabla y pulse Enter para terminar cada celda. Los cambios quedan pendientes en esta sesión; los resultados solo cambian al pulsar Guardar cambios.")
            draft_key = f"padron_draft:{version}"
            if draft_key not in st.session_state:
                st.session_state[draft_key] = master.copy()
            batch, value, apply_batch = [], None, False
            if reference_enabled:
                with st.expander("Cambiar electores de varias JRV"):
                    st.caption("Esta herramienta escribe la misma cifra en las filas seleccionadas de la tabla. Pulse Guardar cambios debajo de la tabla para guardarlas.")
                    batch = st.multiselect("JRV a modificar", master.codigo_jrv.tolist(), key="padron_batch_codes")
                    value = st.number_input("Electores para las JRV seleccionadas", min_value=1, value=350, step=1, key="padron_batch_value")
                    apply_batch = st.button("Actualizar filas seleccionadas", disabled=not batch)
            edited = st.data_editor(
                st.session_state[draft_key], hide_index=True, width="stretch", num_rows="dynamic" if reference_enabled else "fixed",
                column_order=["codigo_jrv", "numero_junta", "sexo_junta", "recinto", "direccion", "activa", "codigo_recinto", "provincia", "canton", "parroquia", *(["electores", "nota_padron"] if reference_enabled else [])],
                key=f"padron_editor:{version}:{st.session_state.get('padron_editor_nonce', 0)}",
                column_config={"codigo_jrv": st.column_config.TextColumn("Código de mesa", required=True), "numero_junta": st.column_config.TextColumn("Número de mesa", required=True),
                               "recinto": st.column_config.TextColumn("Recinto"), "direccion": st.column_config.TextColumn("Dirección"), "nota_padron": st.column_config.TextColumn("Nota / cifra provisional") if reference_enabled else None, "sexo_junta": st.column_config.SelectboxColumn("Sexo", options=["M", "F"], required=True),
                               "electores": st.column_config.NumberColumn("Electores", min_value=1, step=1, required=True) if reference_enabled else None,
                               "activa": st.column_config.CheckboxColumn("Activa", required=True, default=True)},
            )
            # Keep the editor's input stable: Streamlit reapplies its row deltas on
            # every rerun. Feeding its output back as input corrupts added/deleted rows.
            if apply_batch:
                draft = edited.copy()
                draft.loc[draft.codigo_jrv.isin(batch), "electores"] = value
                st.session_state[draft_key] = draft
                st.session_state["padron_editor_nonce"] = st.session_state.get("padron_editor_nonce", 0) + 1
                st.rerun()
            dirty = actions.master_records(edited) != actions.master_records(master)
            if dirty:
                st.warning("Hay cambios pendientes sin guardar. El resumen sigue mostrando las mesas guardadas.")
            else:
                st.caption("No hay cambios pendientes.")
            reason = st.text_input(
                "Motivo del cambio", key="padron_reason",
                placeholder="Ejemplo: dirección del recinto corregida tras verificarla.",
                help="Se guardará en el historial junto con los valores anteriores y nuevos.",
            )
            save_column, discard_column = st.columns(2)
            save = save_column.button("Guardar cambios", type="primary", disabled=not writable or not dirty)
            if discard_column.button("Descartar cambios pendientes", disabled=not dirty):
                st.session_state[draft_key] = master.copy()
                st.session_state["admin_clear_reason"] = "padron_reason"
                st.session_state["padron_editor_nonce"] = st.session_state.get("padron_editor_nonce", 0) + 1
                st.rerun()
            if save:
                proposed = actions.change_master(state, original, edited, config, candidates, collectors, assignments, actor=_actor(), reason=reason)
                old = master.set_index("codigo_jrv")
                new = actions.validate_master(edited).set_index("codigo_jrv")
                shared = old.index.intersection(new.index)
                for code in shared:
                    if any(str(old.loc[code, col]) != str(new.loc[code, col]) for col in ["codigo_recinto", "numero_junta", "sexo_junta"]):
                        if (pipeline.submissions.codigo_jrv == code).any():
                            raise ValueError("Una mesa con actas recibidas no puede cambiar su identificación. Puede corregir el nombre o la dirección del recinto.")
                proposed_master = actions.effective_master(original, proposed)
                _recalculate(config, candidates, collectors, assignments, pipeline, proposed_master, proposed)
                _commit(config, proposed, revision, clear_reason="padron_reason")
        with history:
            events = state.get("history", [])
            if not events:
                st.info("Todavía no hay cambios administrativos.")
            else:
                display = pd.DataFrame(events).iloc[::-1].copy()
                display["hora_ecuador"] = pd.to_datetime(display["at"], utc=True).dt.tz_convert("America/Guayaquil").astype(str)
                st.dataframe(display[["id", "hora_ecuador", "actor", "kind", "target", "reason"]], hide_index=True, width="stretch")
                event_id = st.selectbox("Cambio a consultar", [item["id"] for item in reversed(events)], format_func=lambda value: next(f"{item['kind']} · {item['target']} · {item['reason']}" for item in events if item['id'] == value))
                selected = next(item for item in events if item["id"] == event_id)
                with st.expander("Valores anteriores y posteriores"):
                    st.json({"antes": selected["before"], "despues": selected["after"]})
                reason = st.text_input("Motivo de la reversión", key="undo_reason")
                if st.button("Revisar reversión", disabled=not writable or selected["kind"] == "REVERSION"):
                    proposed = actions.undo_event(state, event_id, actor=_actor(), reason=reason)
                    proposed_master = actions.effective_master(original, proposed)
                    validate_configuration(config, candidates, proposed_master, collectors, assignments)
                    _preview(config, master, candidates, collectors, assignments, pipeline, proposed_master, proposed)
                    st.session_state["undo_review"] = {"version": version, "id": event_id, "reason": reason.strip(), "proposed": proposed}
                review = st.session_state.get("undo_review")
                if review and (review["version"], review["id"], review.get("reason")) != (version, event_id, reason.strip()):
                    st.session_state.pop("undo_review", None)
                    review = None
                if review:
                    st.warning("La reversión conservará tanto el cambio original como su anulación en el historial.")
                    if st.button("Guardar reversión revisada", disabled=not writable):
                        _commit(config, review["proposed"], revision)
        with backup:
            export = {"schema": 1, "scope": store.scope(config), "exported_at": datetime.now(ZoneInfo("UTC")).isoformat(), "revision": revision,
                      "state": state, "effective_master": actions.master_records(master),
                      "source_submissions": json.loads(pipeline.source_submissions.to_json(orient="records")),
                      "submissions": json.loads(pipeline.submissions.to_json(orient="records")),
                      "totals": election_totals(pipeline.submissions)}
            st.download_button("Descargar respaldo completo", json.dumps(export, ensure_ascii=False, indent=2), file_name="urnivo-respaldo.json", mime="application/json")
            st.download_button("Descargar mesas y recintos CSV", master.to_csv(index=False).encode("utf-8-sig"), file_name="urnivo-padron.csv", mime="text/csv")
            discarded = pipeline.submissions.loc[pipeline.submissions.estado == "DESCARTADA"]
            st.subheader("Envíos descartados por revisión")
            st.dataframe(discarded[["codigo_reporte", "codigo_jrv", "recibido_ecuador", "estado"]], hide_index=True, width="stretch")
            resolved = []
            for item in state.get("history", []):
                for alert in item.get("effects", {}).get("resolved", []):
                    resolved.append({**alert, "resuelta_en": item["at"], "motivo_cambio": item["reason"]})
            st.subheader("Historial de alertas resueltas")
            if resolved:
                active_ids = {item["id"] for item in actions.alert_snapshot(pipeline)}
                for item in resolved:
                    item["estado_actual"] = "ACTIVA NUEVAMENTE" if item["id"] in active_ids else "RESUELTA"
                st.dataframe(pd.DataFrame(resolved).drop(columns=["id"]), hide_index=True, width="stretch")
            else:
                st.info("No hay resoluciones registradas todavía.")
            st.caption("Las alertas se recalculan con los datos guardados. Las decisiones y los valores anteriores se conservan en el historial y en el respaldo.")
    except (store.StoreError, ValueError) as error:
        st.error(md_text(error))
