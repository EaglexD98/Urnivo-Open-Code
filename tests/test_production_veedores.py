from pathlib import Path

from src.config import load_config, validate_configuration
from src.data_loader import load_assignments, load_candidates, load_collectors, load_master


ROOT = Path(__file__).resolve().parents[1]


def test_production_has_one_active_veedor_per_jrv_identified_by_personal_key():
    config = load_config(ROOT / "config/election.production.yaml")
    master = load_master(config.data_path("jrv"))
    collectors = load_collectors(config.data_path("collectors"))
    assignments = load_assignments(config.data_path("assignments"))
    validate_configuration(config, load_candidates(config.data_path("candidates")), master, collectors, assignments)
    assert config.kobo.collector_key_field == "clave_veedor"
    assert config.validation.check_collector_assignment
    active_jrv = set(master.loc[master["activa"], "codigo_jrv"])
    assert collectors["activo"].all() and collectors["usuario"].is_unique
    assert (assignments["tipo"] == "JRV").all() and assignments["collector_id"].is_unique
    assert set(assignments["objeto_id"]) == active_jrv and assignments["objeto_id"].is_unique
    assert set(assignments["collector_id"]) == set(collectors["collector_id"])


def test_kobo_simulacro_reuses_production_form_but_isolates_admin_state():
    from src import admin_store

    production = load_config(ROOT / "config/election.production.yaml")
    drill = load_config(ROOT / "config/election.simulacro.yaml")
    validate_configuration(
        drill, load_candidates(drill.data_path("candidates")), load_master(drill.data_path("jrv")),
        load_collectors(drill.data_path("collectors")), load_assignments(drill.data_path("assignments")),
    )
    assert drill.system.mode == "SIMULATION" and drill.system.data_source == "kobo"
    assert drill.kobo.asset_uid == production.kobo.asset_uid
    assert drill.kobo.collector_key_field == production.kobo.collector_key_field
    assert admin_store.scope(drill) != admin_store.scope(production)
