"""Catalog-based colors and local candidate photos, with a neutral fallback."""
from base64 import b64encode
from functools import lru_cache
from hashlib import sha256
import os
from io import BytesIO
from pathlib import Path
import re

from PIL import Image, UnidentifiedImageError


IMAGE_DIR = Path(__file__).resolve().parents[1] / "assets" / "candidates"
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
MAX_PHOTO_BYTES = 2 * 1024 * 1024
MIME_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _photo_data(path, folder):
    """Only embed valid local raster images inside the designated public folder."""
    path = path.resolve()
    if not path.is_relative_to(folder.resolve()) or path.suffix.lower() not in PHOTO_EXTENSIONS:
        return None
    try:
        if not 0 < path.stat().st_size <= MAX_PHOTO_BYTES:
            return None
        content = path.read_bytes()
        with Image.open(BytesIO(content)) as photo:
            mime = MIME_TYPES.get(photo.format)
            if not mime or max(photo.size) > 4096:
                return None
            photo.verify()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None
    return f"data:{mime};base64,{b64encode(content).decode()}"


def _folder_stamp(folder):
    """Cheap change marker: names, sizes and inode times of every file in the folder."""
    stamp = []
    for root, _, files in os.walk(folder):
        for name in files:
            try:
                info = os.stat(os.path.join(root, name))
            except OSError:
                continue
            stamp.append((os.path.relpath(os.path.join(root, name), folder), info.st_size,
                          info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
    return tuple(sorted(stamp))


def candidate_visuals(candidates, image_dir=None):
    """Visuals for each candidate, recomputed only when the catalog or photo folders change.

    Every public refresh of every visitor calls this; resolving and validating photos
    on each call was the largest share of server time under load.
    """
    folder = Path(image_dir) if image_dir is not None else IMAGE_DIR
    rows = tuple((str(row.candidate_id), int(row.orden), str(getattr(row, "color", "")), str(getattr(row, "foto", "")))
                 for row in candidates.itertuples(index=False))
    stamps = (_folder_stamp(folder), _folder_stamp(IMAGE_DIR) if folder != IMAGE_DIR else ())
    cached = _cached_visuals(rows, str(folder), str(IMAGE_DIR), stamps)
    return {key: dict(value) for key, value in cached.items()}


@lru_cache(maxsize=16)
def _cached_visuals(rows, folder, generic_dir, _stamps):
    folder, generic_dir = Path(folder), Path(generic_dir)
    generic = "data:image/svg+xml;base64," + b64encode((generic_dir / "default-avatar.svg").read_bytes()).decode()
    visuals = {}
    for row in (SimpleRow(*values) for values in rows):
        color = str(getattr(row, "color", "")).strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            # Stable fallback for any additional catalog entry; no fixed count.
            color = f"hsl({(int(row.orden) * 137.508 + 152) % 360:.2f} 52% 38%)"
        avatar = None
        configured = str(getattr(row, "foto", "")).strip()
        if configured:
            avatar = _photo_data(folder / configured, folder)
        if avatar is None and re.fullmatch(r"[A-Za-z0-9_-]+", str(row.candidate_id)):
            for extension in PHOTO_EXTENSIONS:
                avatar = _photo_data(folder / f"{row.candidate_id}{extension}", folder)
                if avatar:
                    break
        visuals[str(row.candidate_id)] = {"color": color, "avatar": avatar or generic, "has_photo": avatar is not None}
    return visuals


class SimpleRow:
    __slots__ = ("candidate_id", "orden", "color", "foto")

    def __init__(self, candidate_id, orden, color, foto):
        self.candidate_id, self.orden, self.color, self.foto = candidate_id, orden, color, foto


def visuals_version():
    """Photo-only deployments must also refresh open public dashboards."""
    digest = sha256()
    for path in sorted(IMAGE_DIR.rglob("*")):
        if not path.is_file() or not path.resolve().is_relative_to(IMAGE_DIR.resolve()):
            continue
        if path.suffix.lower() not in {*PHOTO_EXTENSIONS, ".svg"} or path.stat().st_size > MAX_PHOTO_BYTES:
            continue
        digest.update(str(path.relative_to(IMAGE_DIR)).encode())
        digest.update(path.read_bytes())
    return digest.digest()
