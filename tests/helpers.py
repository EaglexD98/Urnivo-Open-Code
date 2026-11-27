import pandas as pd


def login_admin(app, monkeypatch):
    """Use the actual login form with isolated test credentials."""
    monkeypatch.setenv("URNIVO_ADMIN_USERNAME", "test-admin")
    monkeypatch.setenv("URNIVO_ADMIN_PASSWORD", "test-password")
    app.run()
    app.text_input(key="urnivo_login_user").set_value("test-admin")
    app.text_input(key="urnivo_login_password").set_value("test-password")
    next(button for button in app.button if button.label == "Entrar").click().run()
    return app


def candidates_frame(count: int = 2) -> pd.DataFrame:
    return pd.DataFrame([
        {
            "candidate_id": f"C{index:02d}", "nombre": f"Candidato {index}",
            "lista": f"L{index}", "orden": index, "activo": True,
            "campo_votos": f"votos_candidato_{index:02d}",
        }
        for index in range(1, count + 1)
    ])


def master_frame() -> pd.DataFrame:
    return pd.DataFrame([
        {"codigo_jrv": "EJM-R01-J001-M", "provincia": "Provincia Ejemplo", "canton": "Ejemplo", "parroquia": "Ejemplo", "recinto": "Recinto 1", "codigo_recinto": "R01", "numero_junta": "001", "sexo_junta": "M", "activa": True},
        {"codigo_jrv": "EJM-R01-J001-F", "provincia": "Provincia Ejemplo", "canton": "Ejemplo", "parroquia": "Ejemplo", "recinto": "Recinto 1", "codigo_recinto": "R01", "numero_junta": "001", "sexo_junta": "F", "activa": True},
        {"codigo_jrv": "EJM-R01-J002-M", "provincia": "Provincia Ejemplo", "canton": "Ejemplo", "parroquia": "Ejemplo", "recinto": "Recinto 1", "codigo_recinto": "R01", "numero_junta": "002", "sexo_junta": "M", "activa": False},
    ])


def collectors_frame() -> pd.DataFrame:
    return pd.DataFrame([
        {"collector_id": "V001", "nombre": "Veedor 1", "usuario": "delegado_1", "activo": True},
        {"collector_id": "V002", "nombre": "Veedor 2", "usuario": "delegado_2", "activo": True},
        {"collector_id": "V003", "nombre": "Veedor 3", "usuario": "delegado_inactivo", "activo": False},
    ])


def assignments_frame(*rows: tuple[str, str, str]) -> pd.DataFrame:
    values = rows or (("V001", "RECINTO", "R01"),)
    return pd.DataFrame(values, columns=["collector_id", "tipo", "objeto_id"])


def submission(
    code: str = "EJM-R01-J001-M",
    submission_id: str = "S1",
    candidate_count: int = 2,
    **changes,
) -> dict:
    votes = [40, 20] if candidate_count == 2 else [10 + index for index in range(candidate_count)]
    candidate_values = {
        f"votos_candidato_{index:02d}": str(value)
        for index, value in enumerate(votes, start=1)
    }
    row = {
        "submission_id": submission_id, "codigo_jrv": code,
        "numero_acta": "A-1", "numero_control": "C-1",
        **candidate_values,
        "votos_blancos": "2", "votos_nulos": "1",
        "total_sufragantes": str(sum(votes) + 3),
        "foto_acta": "data/mock_actas/acta_simulada.svg",
        "observacion_delegado": "", "usuario_recolector": "delegado_1",
        "fecha_envio": "2026-08-30", "hora_envio": "18:30:00",
    }
    row.update(changes)
    return row


def submissions_frame(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(rows)
