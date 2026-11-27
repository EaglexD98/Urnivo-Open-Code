from pathlib import Path

import pandas as pd
import yaml
from streamlit.testing.v1 import AppTest

from src.simulator import write_simulation
from tests.helpers import candidates_frame, login_admin
from tests.test_scalability import variable_master


ROOT = Path(__file__).resolve().parents[1]


def write_configuration(
    root: Path,
    *,
    candidate_count: int,
    jrv_count: int,
    recinto_count: int,
    collector_count: int,
) -> Path:
    config_dir, data_dir = root / "config", root / "data"
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    candidates_frame(candidate_count).drop(columns="campo_votos").to_csv(
        data_dir / "candidatos.csv", index=False
    )
    master = variable_master(jrv_count, recinto_count)
    master["provincia"] = "Provincia Test"
    master["canton"] = "Cantón Test"
    master.to_csv(data_dir / "juntas.csv", index=False)
    collectors = pd.DataFrame([
        {
            "collector_id": f"V{index:03d}", "nombre": f"Veedor {index}",
            "usuario": f"usuario_{index:03d}", "activo": True,
        }
        for index in range(1, collector_count + 1)
    ])
    collectors.to_csv(data_dir / "recolectores.csv", index=False)
    assignments = pd.DataFrame([
        {
            "collector_id": f"V{index % collector_count + 1:03d}",
            "tipo": "JRV", "objeto_id": code,
        }
        for index, code in enumerate(master["codigo_jrv"])
    ])
    assignments.to_csv(data_dir / "asignaciones.csv", index=False)
    payload = {
        "election": {
            "id": f"test_{candidate_count}_{jrv_count}",
            "name": f"Elección Test {candidate_count} candidatos",
            "province": "Provincia Test", "canton": "Cantón Test", "office": "Alcaldía",
        },
        "system": {"mode": "SIMULATION"},
        "validation": {
            "require_photo": True, "validate_totals": True,
            "reject_negative_votes": True, "check_collector_assignment": True,
            "reject_unknown_jrv": True,
        },
        "dashboard": {
            "show_candidate_percentages": True, "show_blank_votes": True,
            "show_null_votes": True, "show_global_consistency": True,
        },
        "data": {
            "candidates": "data/candidatos.csv", "jrv": "data/juntas.csv",
            "collectors": "data/recolectores.csv", "assignments": "data/asignaciones.csv",
            "submissions": "data/resultados.csv", "mock_photo": "data/mock.svg",
        },
    }
    config_path = config_dir / "election.yaml"
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    write_simulation(
        config_path, pending=3, observed=2, duplicates=1,
        invalid_assignment=1, unknown_collector=1, unknown_jrv=1, seed=42,
    )
    return config_path


def test_streamlit_renders_configuration_a_and_b_without_python_changes(
    tmp_path, monkeypatch
):
    scenarios = [
        ("a", 3, 30, 2, 4),
        ("b", 8, 80, 15, 20),
    ]
    for name, candidate_count, jrv_count, recinto_count, collector_count in scenarios:
        config_path = write_configuration(
            tmp_path / name, candidate_count=candidate_count, jrv_count=jrv_count,
            recinto_count=recinto_count, collector_count=collector_count,
        )
        monkeypatch.setenv("ELECTION_CONFIG", str(config_path))
        app = login_admin(AppTest.from_file(str(ROOT / "app.py"), default_timeout=20), monkeypatch)
        assert not app.exception
        progress_blocks = [
            element.value for element in app.get("html")
            if 'class="jrv-progress"' in element.value
        ]
        assert len(progress_blocks) == 1
        assert f">{jrv_count}</strong>" in progress_blocks[0]
        result_blocks = [
            element.value for element in app.get("html")
            if 'class="candidate-results"' in element.value
        ]
        assert len(result_blocks) == 1
        for index in range(1, candidate_count + 1):
            assert f"Candidato {index}" in result_blocks[0]
