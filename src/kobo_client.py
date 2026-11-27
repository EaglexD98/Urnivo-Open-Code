"""Read-only KoboToolbox KPI v2 HTTP client.

This module deliberately contains no electoral validation or aggregation logic.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

from src.config import load_config
from src.token_loader import KoboTokenError, load_kobo_token


LOGGER = logging.getLogger(__name__)


class KoboError(RuntimeError):
    """Base class for safe, user-facing Kobo errors."""


class KoboAuthenticationError(KoboError):
    pass


class KoboPermissionError(KoboError):
    pass


class KoboNotFoundError(KoboError):
    pass


class KoboRateLimitError(KoboError):
    pass


class KoboServerError(KoboError):
    pass


class KoboTimeoutError(KoboError):
    pass


class KoboConnectionError(KoboError):
    pass


class KoboResponseError(KoboError):
    pass


def _validated_server(server: str) -> str:
    value = str(server).strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("El servidor Kobo debe ser una URL HTTPS válida y sin credenciales")
    if parsed.query or parsed.fragment:
        raise ValueError("El servidor Kobo no debe incluir query ni fragmento")
    return value


class KoboClient:
    """Small read-only client for assets, submissions and attachments."""

    def __init__(
        self,
        *,
        server: str,
        token: str,
        asset_uid: str = "",
        timeout_seconds: int = 15,
        session: requests.Session | None = None,
    ) -> None:
        if not str(token).strip():
            raise ValueError("Se requiere una credencial Kobo")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser positivo")
        self.server = _validated_server(server)
        self.asset_uid = str(asset_uid).strip()
        self.timeout_seconds = timeout_seconds
        self.session = session or requests.Session()
        self.session.headers.update({
            "Authorization": f"Token {str(token).strip()}",
            "Accept": "application/json",
        })

    def _url(self, path_or_url: str) -> str:
        candidate = urljoin(f"{self.server}/", str(path_or_url).lstrip("/"))
        parsed_server = urlparse(self.server)
        parsed_candidate = urlparse(candidate)
        if (
            parsed_candidate.scheme != "https"
            or parsed_candidate.netloc != parsed_server.netloc
            or parsed_candidate.username
            or parsed_candidate.password
        ):
            raise KoboResponseError("Kobo devolvió una URL externa o no segura")
        return candidate

    def _raise_http_error(self, response: requests.Response) -> None:
        try:
            response.raise_for_status()
            return
        except requests.HTTPError as error:
            status = response.status_code
            LOGGER.warning("Kobo HTTP error status=%s", status)
            if status == 401:
                raise KoboAuthenticationError("Credencial/API token de Kobo inválida") from error
            if status == 403:
                raise KoboPermissionError("La cuenta Kobo no tiene permisos para este recurso") from error
            if status == 404:
                raise KoboNotFoundError("Recurso Kobo no encontrado; revise el Asset UID") from error
            if status == 429:
                raise KoboRateLimitError("KoboToolbox limitó temporalmente las consultas") from error
            if 500 <= status <= 599:
                raise KoboServerError("KoboToolbox presentó un error temporal") from error
            raise KoboError(f"KoboToolbox respondió con HTTP {status}") from error

    def _get_response(
        self, path_or_url: str, *, params: Mapping[str, object] | None = None
    ) -> requests.Response:
        url = self._url(path_or_url)
        started = time.monotonic()
        try:
            response = self.session.get(url, params=params, timeout=self.timeout_seconds)
        except requests.Timeout as error:
            raise KoboTimeoutError("KoboToolbox no respondió dentro del tiempo esperado") from error
        except requests.ConnectionError as error:
            raise KoboConnectionError("No se pudo conectar con KoboToolbox; revise red o DNS") from error
        except requests.RequestException as error:
            raise KoboConnectionError("Falló la comunicación con KoboToolbox") from error
        self._raise_http_error(response)
        LOGGER.debug(
            "Kobo GET completed status=%s elapsed=%.3fs",
            response.status_code, time.monotonic() - started,
        )
        return response

    def _get_json(
        self, path_or_url: str, *, params: Mapping[str, object] | None = None
    ) -> Any:
        response = self._get_response(path_or_url, params=params)
        try:
            return response.json()
        except (ValueError, requests.JSONDecodeError) as error:
            raise KoboResponseError("KoboToolbox devolvió una respuesta JSON inválida") from error

    def _paginate(
        self, path_or_url: str, *, params: Mapping[str, object] | None = None
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        next_url: str | None = path_or_url
        page_number = 0
        next_params = params
        seen: set[str] = set()
        while next_url:
            resolved = self._url(next_url)
            if resolved in seen:
                raise KoboResponseError("KoboToolbox devolvió una paginación cíclica")
            seen.add(resolved)
            page = self._get_json(next_url, params=next_params)
            next_params = None
            page_number += 1
            if not isinstance(page, dict):
                raise KoboResponseError("La página Kobo no es un objeto JSON")
            page_results = page.get("results")
            if not isinstance(page_results, list):
                raise KoboResponseError("La respuesta Kobo no contiene una lista 'results'")
            if not all(isinstance(item, dict) for item in page_results):
                raise KoboResponseError("La respuesta Kobo contiene registros inválidos")
            results.extend(page_results)
            next_value = page.get("next")
            if next_value is not None and not isinstance(next_value, str):
                raise KoboResponseError("El campo 'next' de Kobo es inválido")
            next_url = next_value
            LOGGER.info(
                "Kobo page=%s records=%s accumulated=%s",
                page_number, len(page_results), len(results),
            )
        LOGGER.info(
            "Kobo synchronization complete pages=%s submissions=%s",
            page_number, len(results),
        )
        return results

    def list_assets(self) -> list[dict[str, Any]]:
        return self._paginate("/api/v2/assets/", params={"asset_type": "survey"})

    def fetch_asset(self, asset_uid: str | None = None) -> dict[str, Any]:
        uid = self._require_asset_uid(asset_uid)
        payload = self._get_json(f"/api/v2/assets/{uid}/")
        if not isinstance(payload, dict):
            raise KoboResponseError("El detalle del proyecto Kobo es inválido")
        return payload

    def fetch_submissions(self, asset_uid: str | None = None) -> list[dict[str, Any]]:
        uid = self._require_asset_uid(asset_uid)
        LOGGER.info("Starting Kobo submissions synchronization")
        return self._paginate(f"/api/v2/assets/{uid}/data/")

    def fetch_submission(
        self, submission_id: str | int, asset_uid: str | None = None
    ) -> dict[str, Any]:
        uid = self._require_asset_uid(asset_uid)
        payload = self._get_json(f"/api/v2/assets/{uid}/data/{submission_id}/")
        if not isinstance(payload, dict):
            raise KoboResponseError("El submission Kobo es inválido")
        return payload

    def get_attachment_metadata(self, submission: Mapping[str, Any]) -> list[dict[str, Any]]:
        attachments = submission.get("_attachments", [])
        if attachments in (None, ""):
            return []
        if not isinstance(attachments, list):
            raise KoboResponseError("La metadata de adjuntos Kobo es inválida")
        return [dict(item) for item in attachments if isinstance(item, Mapping)]

    def download_attachment(self, attachment_url: str) -> tuple[bytes, str]:
        response = self._get_response(attachment_url)
        content_type = response.headers.get(
            "Content-Type", "application/octet-stream"
        ).split(";", 1)[0]
        if not content_type.startswith("image/"):
            raise KoboResponseError("El adjunto Kobo no es una imagen")
        return response.content, content_type

    def test_connection(self) -> dict[str, Any]:
        if self.asset_uid:
            asset = self.fetch_asset()
            submissions = self.fetch_submissions()
            return {"asset": asset, "submission_count": len(submissions)}
        assets = self.list_assets()
        return {"assets": assets, "submission_count": None}

    def _require_asset_uid(self, asset_uid: str | None) -> str:
        uid = str(asset_uid or self.asset_uid).strip()
        if not uid:
            raise ValueError("Configure kobo.asset_uid para consultar este recurso")
        if not uid.replace("_", "").replace("-", "").isalnum():
            raise ValueError("kobo.asset_uid contiene caracteres no válidos")
        return uid


def deployment_status(asset: Mapping[str, Any]) -> str:
    if asset.get("deployment__active") is True:
        return "deployed"
    if asset.get("deployment__active") is False:
        return "not deployed"
    return str(
        asset.get("deployment_status")
        or asset.get("deployment__status")
        or "unknown"
    )


def _main() -> int:
    parser = argparse.ArgumentParser(
        description="Prueba segura y de solo lectura de Kobo KPI v2"
    )
    parser.add_argument("--test", action="store_true", help="prueba autenticación y proyecto")
    parser.add_argument("--config", default="config/election.yaml")
    parser.add_argument("--server", help="sobrescribe temporalmente el servidor HTTPS")
    args = parser.parse_args()
    if not args.test:
        parser.print_help()
        return 0
    try:
        config = load_config(Path(args.config))
        token = load_kobo_token(
            env_name=config.kobo.api_token_env,
            local_file=config.kobo_token_path(),
        )
        client = KoboClient(
            server=args.server or config.kobo.server,
            token=token,
            asset_uid=config.kobo.asset_uid,
            timeout_seconds=config.kobo.timeout_seconds,
        )
        result = client.test_connection()
        print("Kobo connection: OK")
        print(f"Server: {client.server}")
        if client.asset_uid:
            asset = result["asset"]
            print(f"Asset UID: {client.asset_uid}")
            print(f"Project: {asset.get('name', '(sin nombre)')}")
            print(f"Deployment: {deployment_status(asset)}")
            print(f"Submissions found: {result['submission_count']}")
        else:
            assets = result["assets"]
            print("Asset UID: not configured")
            print(f"Accessible projects: {len(assets)}")
            for asset in assets:
                print(
                    f"- {asset.get('uid', '')} | {asset.get('name', '(sin nombre)')} "
                    f"| {deployment_status(asset)}"
                )
        return 0
    except (KoboError, KoboTokenError, ValueError, OSError) as error:
        print(f"Kobo connection: ERROR — {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())
