import pytest

from src.alerts import operational_alerts
from src.config import ValidationSettings
from src.incidents import numeric_incident_report
from src.metrics import build_summary, candidate_results, election_totals, progress_by_recinto
from src.processor import process_submissions
from tests.helpers import (
    assignments_frame, candidates_frame, collectors_frame, master_frame,
    submission, submissions_frame,
)


def master_with_limit(limit=350):
    master = master_frame()
    master["electores"] = limit
    return master


def numeric_submission(counted, signed, **kwargs):
    return submission(
        votos_candidato_01=str(counted - 3), votos_candidato_02="0",
        total_sufragantes=str(signed), **kwargs,
    )


def process(*rows, master=None, settings=None):
    return process_submissions(
        master_with_limit() if master is None else master,
        submissions_frame(*rows), candidates_frame(),
        validation_settings=settings,
        collectors=collectors_frame(), assignments=assignments_frame(),
    )


@pytest.mark.parametrize("counted,signed,kinds", [
    (350, 350, set()),
    (351, 351, {"VOTOS_SUPERAN_PADRON", "SUFRAGANTES_SUPERAN_PADRON"}),
    (351, 350, {"VOTOS_SUPERAN_PADRON", "VOTOS_NO_COINCIDEN_CON_FIRMAS"}),
    (350, 351, {"SUFRAGANTES_SUPERAN_PADRON", "VOTOS_NO_COINCIDEN_CON_FIRMAS"}),
    (349, 350, {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}),
    (350, 349, {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}),
])
def test_single_vote_differences_are_observed_and_counted(counted, signed, kinds):
    result = process(numeric_submission(counted, signed))
    report = numeric_incident_report(result.submissions)
    assert set(report.tipo) == kinds
    assert result.submissions.iloc[0].estado == ("OBSERVADA" if kinds else "VALIDADA")
    assert election_totals(result.submissions)["total_contabilizado"] == counted
    for row in report.itertuples():
        assert row.diferencia == row.reportado - row.referencia


@pytest.mark.parametrize("limit", [153, 314])
def test_shorter_jrv_use_their_own_limit_and_show_provisional_reference(limit):
    master = master_with_limit(limit)
    master["nota_padron"] = ""
    if limit == 153:
        master.loc[0, "nota_padron"] = "153 provisional; cifra original 154."
    exact = process(numeric_submission(limit, limit), master=master)
    assert exact.submissions.iloc[0].estado == "VALIDADA"
    excess = process(numeric_submission(limit + 1, limit + 1), master=master)
    report = numeric_incident_report(excess.submissions)
    assert len(report) == 2
    assert set(report.diferencia) == {1}
    assert set(report.padron_provisional) == {limit == 153}
    assert election_totals(excess.submissions)["total_contabilizado"] == limit + 1
    if limit == 153:
        assert all("provisional" in message for message in report.mensaje)


def test_opposite_differences_in_two_jrv_cannot_cancel_each_other():
    result = process(
        numeric_submission(301, 300, submission_id="EXCESO"),
        numeric_submission(299, 300, code="EJM-R01-J001-F", submission_id="FALTANTE"),
    )
    report = numeric_incident_report(result.submissions)
    assert report.diferencia.sum() == 0
    assert set(report.diferencia) == {-1, 1}
    assert report.codigo_jrv.nunique() == 2
    assert set(result.submissions.estado) == {"OBSERVADA"}
    assert election_totals(result.submissions)["votos_validos"] == 594


def test_valid_and_excess_actas_both_count_with_alerts():
    result = process(
        numeric_submission(350, 350, submission_id="CORRECTA"),
        numeric_submission(351, 351, code="EJM-R01-J001-F", submission_id="EXCESO"),
    )
    assert len(result.submissions) == 2
    assert build_summary(result.juntas, result.submissions).included == 2
    assert candidate_results(result.submissions, candidates_frame()).votos.tolist() == [695, 0]
    assert progress_by_recinto(result.juntas).jrv_incluidas.sum() == 2
    assert election_totals(result.submissions)["total_contabilizado"] == 701
    report = numeric_incident_report(result.submissions)
    assert set(report.submission_id) == {"EXCESO"}
    alerts = operational_alerts(
        collectors_frame(), assignments_frame(), master_with_limit(), result.juntas, result.submissions,
    )
    numeric = alerts.loc[alerts.tipo.isin(report.tipo)]
    assert len(numeric) == 2
    assert all("EXCESO" in message for message in numeric.mensaje)


def test_later_duplicates_keep_incidents_without_displacing_first():
    result = process(
        numeric_submission(350, 350, submission_id="PRIMERA"),
        numeric_submission(351, 351, submission_id="SEGUNDA"),
    )
    assert result.submissions.estado.tolist() == ["VALIDADA", "DUPLICADA"]
    assert set(numeric_incident_report(result.submissions).estado) == {"DUPLICADA"}
    assert election_totals(result.submissions)["total_contabilizado"] == 350


def test_catalog_without_electorate_does_not_invent_a_limit():
    result = process(numeric_submission(351, 351), master=master_frame())
    assert result.submissions.iloc[0].estado == "VALIDADA"
    assert numeric_incident_report(result.submissions).empty


def test_explicitly_disabled_total_checks_do_not_produce_numeric_incidents():
    result = process(numeric_submission(351, 350), settings=ValidationSettings(validate_totals=False))
    assert result.submissions.iloc[0].estado == "VALIDADA"
    assert numeric_incident_report(result.submissions).empty


@pytest.mark.parametrize("value", ["-1", "2.5", "texto", ""])
def test_uncountable_numeric_fields_are_preserved_for_review(value):
    row = numeric_submission(350, 350)
    row["votos_candidato_01"] = value
    result = process(row)
    assert result.submissions.iloc[0].estado == "OBSERVADA"
    assert not result.submissions.iloc[0].incluida_en_conteo
    assert election_totals(result.submissions)["total_contabilizado"] == 0


def test_acta_identifiers_and_counted_status_survive_incident_report():
    result = process(numeric_submission(351, 351, numero_acta="ACT-51", numero_control="CTRL-77"))
    report = numeric_incident_report(result.submissions)
    assert set(report.numero_acta) == {"ACT-51"}
    assert set(report.numero_control) == {"CTRL-77"}
    assert report.incluida_en_conteo.all()
    assert result.juntas.loc[result.juntas.estado == "OBSERVADA", "incluida_en_conteo"].all()


def test_suffragants_plus_absent_must_match_electorate_without_adding_absent_to_votes():
    row = numeric_submission(300, 300, ausentes="50")
    assert process(row).submissions.iloc[0].estado == "VALIDADA"
    row["ausentes"] = "49"
    result = process(row)
    report = numeric_incident_report(result.submissions)
    assert set(report.tipo) == {"SUFRAGANTES_Y_AUSENTES_NO_COINCIDEN_CON_PADRON"}
    assert report.iloc[0].diferencia == -1
    assert election_totals(result.submissions)["total_contabilizado"] == 300
    row["ausentes"] = "texto"
    result = process(row)
    assert not result.submissions.iloc[0].incluida_en_conteo
    assert "Ausentes" in result.submissions.iloc[0].motivos_validacion


def test_register_and_absence_are_unused_when_disabled():
    settings = ValidationSettings(check_reference_register=False)
    row = numeric_submission(399, 399, ausentes="texto")
    result = process(row, settings=settings)
    assert result.submissions.iloc[0].estado == "VALIDADA"
    assert result.submissions.iloc[0].incluida_en_conteo
    assert numeric_incident_report(result.submissions).empty
    row["total_sufragantes"] = "407"
    result = process(row, settings=settings)
    report = numeric_incident_report(result.submissions)
    assert set(report.tipo) == {"VOTOS_NO_COINCIDEN_CON_FIRMAS"}
    assert report.iloc[0].diferencia == -8
