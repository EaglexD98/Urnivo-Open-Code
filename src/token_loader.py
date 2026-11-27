"""Load Kobo credentials without leaking or coupling them to the HTTP client."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path


class KoboTokenError(RuntimeError):
    """A safe credential-loading error that never contains the token."""


def load_kobo_token(
    *,
    env_name: str = "KOBO_API_TOKEN",
    local_file: str | Path = "apikey.txt",
    secret_values: Mapping[str, object] | None = None,
) -> str:
    """Return token from env, injected secrets, or local file, in that order."""
    env_name = str(env_name).strip()
    token = os.environ.get(env_name, "").strip() if env_name else ""
    if token:
        return token

    if secret_values is not None and env_name:
        try:
            secret_token = str(secret_values.get(env_name, "")).strip()
        except Exception:
            secret_token = ""
        if secret_token:
            return secret_token

    source = Path(local_file)
    try:
        token = source.read_text(encoding="utf-8").strip()
    except FileNotFoundError as error:
        raise KoboTokenError(
            f"No se encontró {env_name or 'KOBO_API_TOKEN'} ni el archivo local de token"
        ) from error
    except OSError as error:
        raise KoboTokenError("No se pudo leer el archivo local del token de Kobo") from error
    if not token:
        raise KoboTokenError("El token de Kobo está vacío")
    return token
