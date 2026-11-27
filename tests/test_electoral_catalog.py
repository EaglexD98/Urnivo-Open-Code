from pathlib import Path

import pandas as pd
import pytest

from src.config import load_config
from src.dashboard_data import load_csv_data
from src.data_loader import load_master
from src.metrics import build_summary, election_totals


ROOT = Path(__file__).resolve().parents[1]


def test_ejemplo_catalog_matches_approved_distribution_and_provisional_total():
    master = load_master(ROOT / "data/juntas.csv")
    assert len(master) == 25
    assert master["activa"].all()
    assert not master.duplicated(["numero_junta", "sexo_junta"]).any()
    assert master["codigo_jrv"].is_unique
    assert int(master.electores.sum()) == 8517
    assert int((master.electores == 350).sum()) == 23
    men = master.loc[master.sexo_junta == "M"]
    women = master.loc[master.sexo_junta == "F"]
    assert len(men) == 12 and int(men.electores.sum()) == 4164
    assert len(women) == 13 and int(women.electores.sum()) == 4353
    assert int(men.loc[men.numero_junta == "012", "electores"].iloc[0]) == 314
    last = women.loc[women.numero_junta == "013"].iloc[0]
    assert last.electores == 153
    assert "provisional" in last.nota_padron
    assert "154" in last.nota_padron
    assert master.loc[master.nota_padron != ""].shape[0] == 1


def test_recintos_have_correct_ranges_addresses_and_registered_electors():
    master = load_master(ROOT / "data/juntas.csv")
    for code, total, count in [("R01", 4200, 12), ("R02", 4317, 13)]:
        group = master.loc[master.codigo_recinto == code]
        assert len(group) == count
        assert int(group.electores.sum()) == total
        assert group.direccion.nunique() == 1
        assert group.recinto.nunique() == 1
        for sex, end in [("M", 12), ("F", 13)]:
            expected = set(range(1, 7)) if code == "R01" else set(range(7, end + 1))
            assert set(group.loc[group.sexo_junta == sex, "numero_junta"].astype(int)) == expected
    assert "Calle Principal y Calle Secundaria" in set(master.direccion)
    assert "Avenida Ejemplo S/N y Calle Dos" in set(master.direccion)


def test_preparation_keeps_electors_separate_from_votes_and_starts_pending():
    config_path = str(ROOT / "config/election.yaml")
    config = load_config(config_path)
    from src.data_loader import load_candidates, load_submissions
    from src.processor import process_submissions
    candidates = load_candidates(config.data_path("candidates"))
    raw = load_submissions(source="csv", candidates=candidates, csv_path=ROOT / "data/resultados_preparacion.csv")
    pipeline = process_submissions(load_master(config.data_path("jrv")), raw, candidates)
    summary = build_summary(pipeline.juntas, pipeline.submissions)
    assert summary.expected == summary.pending == 25
    assert summary.received == summary.validated == 0
    assert int(pipeline.juntas.electores.sum()) == 8517
    assert election_totals(pipeline.submissions)["total_contabilizado"] == 0


@pytest.mark.parametrize("value", ["", "0", "-1", "350.5", "no-numerico", "inf"])
def test_electors_must_be_positive_integers(tmp_path, value):
    frame = pd.read_csv(ROOT / "data/juntas.csv", dtype=str, keep_default_na=False)
    frame.loc[0, "electores"] = value
    path = tmp_path / "juntas.csv"
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="electores debe contener enteros positivos"):
        load_master(path)
