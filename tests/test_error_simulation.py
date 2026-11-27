from pathlib import Path

from scripts.run_error_simulation import build_scenario
from src.config import load_config
from src.processor import process_submissions
from src.simulator import load_simulation_catalogs


def test_live_error_scenario_has_exactly_five_numeric_observations():
    root = Path(__file__).resolve().parents[1]
    rows, plan = build_scenario()
    config = load_config(root / "config/election.yaml")
    master, candidates, collectors, assignments = load_simulation_catalogs(config)
    pipeline = process_submissions(master, rows, candidates,
                                   validation_settings=config.validation,
                                   collectors=collectors, assignments=assignments)
    assert len(rows) == rows.codigo_jrv.nunique() == 25
    assert pipeline.submissions.estado.value_counts().to_dict() == {"VALIDADA": 20, "OBSERVADA": 5}
    assert pipeline.submissions.incluida_en_conteo.all()
    observed = pipeline.submissions.loc[pipeline.submissions.estado == "OBSERVADA"]
    assert set(observed.codigo_jrv) == set(plan.loc[plan.diferencia != 0, "codigo_jrv"])
    kinds = {incident["tipo"] for incidents in observed.numeric_incidents for incident in incidents}
    assert kinds == {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}
    assert (rows.ausentes >= 0).all()
    assert rows.foto_acta.map(lambda value: (root / value).is_file()).all()
