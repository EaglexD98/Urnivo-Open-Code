from src.alerts import assignment_progress, collection_audit, operational_alerts
from src.processor import process_submissions
from tests.helpers import (
    assignments_frame,
    candidates_frame,
    collectors_frame,
    master_frame,
    submission,
    submissions_frame,
)


def test_collection_and_assignment_dashboards_are_data_driven():
    collectors = collectors_frame()
    assignments = assignments_frame(
        ("V001", "JRV", "EJM-R01-J001-M"),
        ("V002", "JRV", "EJM-R01-J001-F"),
    )
    pipeline = process_submissions(
        master_frame(), submissions_frame(submission()), candidates_frame(),
        collectors=collectors, assignments=assignments,
    )
    audit = collection_audit(collectors, assignments, pipeline.submissions).set_index("collector_id")
    coverage = assignment_progress(
        collectors, assignments, master_frame(), pipeline.juntas
    ).set_index("collector_id")
    assert audit.loc["V001", "jrv_recibidas"] == 1
    assert audit.loc["V002", "jrv_recibidas"] == 0
    assert coverage.loc["V001", "jrv_pendientes"] == 0
    assert coverage.loc["V002", "jrv_pendientes"] == 1


def test_operational_alerts_include_no_send_outside_scope_and_unknown_user():
    collectors = collectors_frame()
    assignments = assignments_frame(("V001", "RECINTO", "R01"))
    raw = submissions_frame(
        submission("EJM-R01-J001-M", "OUT", usuario_recolector="delegado_2"),
        submission("EJM-R01-J001-F", "UNKNOWN", usuario_recolector="nadie"),
    )
    pipeline = process_submissions(
        master_frame(), raw, candidates_frame(), collectors=collectors,
        assignments=assignments,
    )
    alerts = operational_alerts(
        collectors, assignments, master_frame(), pipeline.juntas, pipeline.submissions
    )
    assert {"RECOLECTOR_SIN_ENVIOS", "FUERA_DE_ASIGNACION", "RECOLECTOR_DESCONOCIDO"}.issubset(
        set(alerts["tipo"])
    )

