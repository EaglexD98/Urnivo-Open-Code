from dataclasses import replace

import pandas as pd
import pytest

from src.config import ConfigurationError, load_config, validate_configuration
from src.data_loader import load_candidates, load_master
from tests.helpers import (
    assignments_frame,
    candidates_frame,
    collectors_frame,
    master_frame,
)


def base_config():
    config = load_config("config/election.yaml")
    return replace(
        config,
        election=replace(config.election, province="Provincia Ejemplo", canton="Ejemplo"),
    )


def test_configuration_rejects_empty_candidates():
    empty = candidates_frame().iloc[0:0]
    with pytest.raises(ConfigurationError, match="candidato activo"):
        validate_configuration(
            base_config(), empty, master_frame(), collectors_frame(), assignments_frame()
        )


def test_configuration_reports_unknown_assignment_references():
    assignments = assignments_frame(
        ("NO-EXISTE", "RECINTO", "R99"),
        ("V001", "JRV", "JRV-NO-EXISTE"),
    )
    with pytest.raises(ConfigurationError) as captured:
        validate_configuration(
            base_config(), candidates_frame(), master_frame(), collectors_frame(), assignments
        )
    message = str(captured.value)
    assert "recolector inexistente" in message
    assert "recinto inexistente" in message
    assert "JRV inexistente" in message


def test_candidate_loader_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "candidatos.csv"
    path.write_text(
        "candidate_id,nombre,lista,orden,activo\n"
        "C01,A,L1,1,true\nC01,B,L2,2,true\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="deben ser únicos"):
        load_candidates(path)


def test_master_loader_rejects_duplicate_jrv(tmp_path):
    frame = master_frame().iloc[[0, 0]]
    path = tmp_path / "juntas.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="codigo_jrv duplicado"):
        load_master(path)

