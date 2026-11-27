import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from src.markdown_safe import md_text


PAYLOADS = [
    "![x](https://example.com/a.png)",
    "[click](https://x)",
    "<img src=x onerror=alert(1)>",
    "**negrita** _cursiva_ `codigo` $x^2$ :red[rojo] # título",
    "línea 1\n# Encabezado\n- lista",
]
# Characters that could start Markdown/HTML/Streamlit syntax in these payloads.
ACTIVE = set("![]()<>*_`$:#-")


def unescaped(text):
    """Remove backslash-escaped pairs; whatever active syntax remains would render."""
    return set(re.sub(r"\\.", "", text)) & ACTIVE


@pytest.mark.parametrize("payload", PAYLOADS)
def test_md_text_neutralizes_markdown_and_html(payload):
    escaped = md_text(payload)
    assert not unescaped(escaped)
    assert "\n" not in escaped
    # Removing the escapes gives back the visible text (line breaks become spaces).
    assert re.sub(r"\\(.)", r"\1", escaped) == payload.replace("\n", " ")


def test_md_text_handles_missing_values():
    assert md_text(None) == ""
    assert md_text(float("nan")) == ""
    assert md_text(pd.NA) == ""
    assert md_text(12) == "12"


def _render_malicious_detail():
    import pandas as pd
    from types import SimpleNamespace
    from src.dashboard_app import show_jrv_detail

    image, link = "![x](https://example.com/a.png)", "[click](https://x)"
    config = SimpleNamespace(
        validation=SimpleNamespace(check_reference_register=False),
        system=SimpleNamespace(data_source="csv"), project_root=None,
    )
    juntas = pd.DataFrame([{
        "codigo_jrv": link, "provincia": image, "canton": link, "parroquia": image,
        "recinto": link, "codigo_recinto": image, "numero_junta": link, "sexo_junta": image,
        "direccion": image,
    }])
    submissions = pd.DataFrame([{
        "codigo_jrv": link, "codigo_reporte": image, "recibido_ecuador": link, "orden_envio": 1,
        "submission_id": image, "incluida_en_conteo": True, "numero_acta": image,
        "numero_control": link, "candidate_votes": {}, "votos_validos": 1, "votos_blancos": 0,
        "votos_nulos": 0, "total_contabilizado": 1, "total_sufragantes": 1, "estado": "OBSERVADA",
        "diferencia": 0, "validation_errors": [image + " " + link], "usuario_recolector": image,
        "fecha_envio": link, "hora_envio": image, "observacion_delegado": image + " " + link,
        "foto_acta": "",
    }])
    candidates = pd.DataFrame(columns=["candidate_id", "nombre", "lista", "orden", "activo"]).astype({"activo": bool})
    show_jrv_detail(link, juntas, submissions, candidates, config)


def test_admin_detail_renders_field_values_as_literal_text():
    app = AppTest.from_function(_render_malicious_detail, default_timeout=15).run()
    assert not app.exception
    texts = [element.value for element in [*app.markdown, *app.caption, *app.error]]
    rendered = "\n".join(texts)
    assert "Recolector" in rendered and "Observación" in rendered
    # Bold labels still render as Markdown...
    assert "**Recolector:**" in rendered
    # ...but no untrusted value can form an image or a link.
    assert "![x](" not in rendered and "](https://" not in rendered
    assert "[click]" not in rendered
    assert md_text("![x](https://example.com/a.png)") in rendered
    assert md_text("[click](https://x)") in rendered
