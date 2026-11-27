"""Public chart semantics, dynamic catalogs, and safe optional image association."""
from html.parser import HTMLParser
from pathlib import Path
import re

import pytest
from PIL import Image

from src.candidate_visuals import candidate_visuals
from src.config import load_config
from src.processor import process_submissions
from src.public_view import public_overview
from tests.helpers import candidates_frame, master_frame, submission, submissions_frame

ROOT = Path(__file__).resolve().parents[1]


class Chart(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.rows = []; self.images = []; self.dots = []; self.labels = []
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "li" and "data-candidate-id" in attrs:
            self.rows.append(attrs)
        if tag == "img" and attrs.get("class") == "uv-avatar":
            self.images.append(attrs)
        if tag == "span" and attrs.get("class") == "uv-dot":
            self.dots.append(attrs)
        if attrs.get("class") == "uv-chart":
            self.labels.append(attrs["aria-label"])


def render(votes, candidates=None, blank=0, null=0):
    candidates = candidates_frame(len(votes)) if candidates is None else candidates
    row = submission(candidate_count=len(votes), votos_blancos=str(blank), votos_nulos=str(null), total_sufragantes=str(sum(votes) + blank + null))
    row.update({f"votos_candidato_{i:02d}": str(value) for i, value in enumerate(votes, 1)})
    pipeline = process_submissions(master_frame(), submissions_frame(row), candidates)
    return public_overview(load_config(ROOT / "config/election.yaml"), pipeline, candidates, "09/11/2026 · 12:00:00")


def shares(chart):
    return [float(re.search(r"--share:([\d.]+)%", row["style"]).group(1)) for row in chart.rows]


def test_common_absolute_scale_order_ties_and_valid_vote_denominator():
    candidates = candidates_frame(9).iloc[::-1].copy()
    chart = Chart(render([50, 25, 25, 0, 0, 0, 0, 0, 0], candidates, blank=100, null=50))
    assert [row["data-candidate-id"] for row in chart.rows] == [f"C{i:02d}" for i in range(1,10)]
    assert shares(chart) == [50,25,25,0,0,0,0,0,0]
    assert "50,00% de votos válidos, 50 votos" in chart.labels[0]
    assert "25,00% de votos válidos, 25 votos" in chart.labels[1]
    assert len(chart.images) == 9


@pytest.mark.parametrize("count", [2, 9, 12])
def test_every_active_candidate_renders_without_fixed_candidate_count(count, tmp_path, monkeypatch):
    # Real campaign photos live in assets/candidates; this check is about the generic avatar.
    import shutil
    import src.candidate_visuals as visuals_module
    shutil.copy(visuals_module.IMAGE_DIR / "default-avatar.svg", tmp_path / "default-avatar.svg")
    monkeypatch.setattr(visuals_module, "IMAGE_DIR", tmp_path)
    candidates = candidates_frame(count)
    candidates.loc[candidates.index[-1], "activo"] = False
    # Ignore the inactive field's zero votes without creating a total discrepancy.
    chart = Chart(render([0]*count, candidates))
    assert len(chart.rows) == count - 1
    assert shares(chart) == [0]*(count-1)
    assert all("0,00%" in label and "0 votos" in label for label in chart.labels)
    assert all(image["src"].startswith("data:image/svg+xml;base64,") for image in chart.images)


def test_hundred_percent_and_tiny_values_are_not_rescaled_to_leader_or_min_width():
    chart = Chart(render([999999, 1, 0]))
    assert shares(chart) == pytest.approx([99.9999, .0001, 0])
    assert "100,00%" in chart.labels[0]  # display rounds, bar preserves real share
    assert "0,00%" in chart.labels[1]
    assert shares(Chart(render([1,0,0]))) == [100,0,0]


def test_catalog_colors_follow_ids_when_vote_order_changes_and_escape_names():
    candidates = candidates_frame(3)
    candidates["color"] = ["#21734B", "#3275B7", "#C77A16"]
    candidates.loc[1,"nombre"] = '<script>alert("x")</script>'
    chart = Chart(render([1,8,1], candidates))
    assert chart.rows[0]["data-candidate-id"] == "C02"
    assert "--candidate-color:#3275B7" in chart.rows[0]["style"]
    html = render([1,8,1], candidates)
    assert '<script>alert("x")</script>' not in html
    assert "&lt;script&gt;" in html


def photo(path, color="green"):
    Image.new("RGB", (16,16), color).save(path)


def test_photos_associate_by_id_or_optional_catalog_filename_and_fallback(tmp_path):
    candidates = candidates_frame(3)
    candidates["foto"] = ["", "custom.png", "missing.jpg"]
    photo(tmp_path / "C01.jpg")
    photo(tmp_path / "custom.png")
    visuals = candidate_visuals(candidates, tmp_path)
    assert visuals["C01"]["avatar"].startswith("data:image/jpeg;base64,")
    assert visuals["C02"]["avatar"].startswith("data:image/png;base64,")
    assert visuals["C03"]["avatar"].startswith("data:image/svg+xml;base64,")
    candidates = candidates.iloc[::-1]
    assert candidate_visuals(candidates, tmp_path) == visuals


def test_invalid_colors_and_private_or_broken_photos_do_not_enter_public_html(tmp_path):
    folder = tmp_path / "candidates"; folder.mkdir()
    photo(tmp_path / "outside.png")
    (folder / "broken.png").write_bytes(b"this is not a photograph")
    candidates = candidates_frame(3)
    candidates["color"] = ['red;position:fixed', '', '#123456" onclick="bad']
    candidates["foto"] = ["../outside.png", "broken.png", str(tmp_path / "outside.png")]
    visuals = candidate_visuals(candidates, folder)
    assert all(visual["color"].startswith("hsl(") for visual in visuals.values())
    assert all(visual["avatar"].startswith("data:image/svg+xml;base64,") for visual in visuals.values())


def test_long_names_and_no_votes_keep_accessible_labels_and_existing_information():
    candidates = candidates_frame(3)
    candidates.loc[0, "nombre"] = "Nombre largo de candidatura para comprobar adaptación a móviles"
    html = render([0,0,0], candidates)
    assert any(candidates.iloc[0].nombre in label for label in Chart(html).labels)
    for text in ["AVANCE DE JRV", "Última actualización de datos", "MODO SIMULACIÓN", "Blancos", "Nulos"]:
        assert text in html


def test_no_votes_is_alphabetical_without_ranks_and_ties_share_a_rank():
    candidates = candidates_frame(3)
    candidates["nombre"] = ["Zoila Pérez", "ana Ruiz", "Mario León"]
    html = render([0, 0, 0], candidates)
    assert [row["data-candidate-id"] for row in Chart(html).rows] == ["C02", "C03", "C01"]
    assert 'class="uv-rank"' not in html and "Aún no hay votos contabilizados" in html
    html = render([5, 5, 1], candidates)
    assert re.findall(r'class="uv-rank" aria-hidden="true">(\d+)<', html) == ["1", "1", "3"]
    assert "Aún no hay votos" not in html
    assert "1 <small>voto</small>" in html and "5 <small>votos</small>" in html


def test_photo_content_changes_invalidate_visual_revision_even_with_same_timestamp(tmp_path, monkeypatch):
    import os
    from src import candidate_visuals as module
    path = tmp_path / "C01.png"
    photo(path, "green")
    monkeypatch.setattr(module, "IMAGE_DIR", tmp_path)
    original_time = path.stat().st_mtime_ns
    before = module.visuals_version()
    photo(path, "blue")
    os.utime(path, ns=(original_time, original_time))
    assert module.visuals_version() != before


def test_cached_visuals_pick_up_a_photo_added_later(tmp_path):
    candidates = candidates_frame(2)
    assert candidate_visuals(candidates, tmp_path)["C01"]["avatar"].startswith("data:image/svg+xml;base64,")
    photo(tmp_path / "C01.png")
    assert candidate_visuals(candidates, tmp_path)["C01"]["avatar"].startswith("data:image/png;base64,")
    visuals = candidate_visuals(candidates, tmp_path)
    visuals["C01"]["color"] = "tampered"
    assert candidate_visuals(candidates, tmp_path)["C01"]["color"] != "tampered"
