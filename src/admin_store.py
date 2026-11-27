"""Versioned administrative state, kept outside the application deployment."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

import requests
import streamlit as st


class StoreError(ValueError):
    pass


class StoreConflict(StoreError):
    pass


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2).encode()


def empty_state():
    return {"schema": 1, "elections": {}}


def validate_state(value):
    if not isinstance(value, dict) or value.get("schema") != 1 or not isinstance(value.get("elections"), dict):
        raise StoreError("El respaldo administrativo tiene un formato incompatible.")
    return value


class FileStore:
    """Explicit local/simulation backend; atomic replace plus process-safe CAS."""
    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            content = self.path.read_bytes()
        except FileNotFoundError:
            return empty_state(), ""
        return validate_state(json.loads(content)), hashlib.sha256(content).hexdigest()

    def write(self, value, expected):
        import fcntl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(self.path.suffix + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _, actual = self.read()
            if expected != actual:
                raise StoreConflict("Otro administrador guardó cambios. Actualice la página y vuelva a revisar.")
            payload = encode(validate_state(value))
            fd, temporary = tempfile.mkstemp(dir=self.path.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return hashlib.sha256(payload).hexdigest()


class GitHubStore:
    """Private repository, dedicated branch, GitHub blob SHA compare-and-swap."""
    def __init__(self, repository, branch, token, path="admin-state.json", session=None):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository) or not re.fullmatch(r"[\w./-]+", branch):
            raise StoreError("Repositorio o rama de almacenamiento inválidos.")
        if branch in {"main", "master"}:
            raise StoreError("El almacenamiento debe utilizar una rama separada del código.")
        self.repository, self.branch, self.path = repository, branch, path
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        self.url = f"https://api.github.com/repos/{repository}/contents/{path}"

    def _request(self, method, url, **kwargs):
        try:
            response = self.session.request(method, url, timeout=15, **kwargs)
        except requests.RequestException:
            if method == "PUT":
                # A timeout can happen after GitHub accepted the commit.
                raise StoreError("No se pudo confirmar el guardado. Actualice la página y revise el historial antes de reintentar.") from None
            raise StoreError("No se pudo conectar con el almacenamiento. Actualice la página para volver a intentarlo.") from None
        if response.status_code in {409, 422}:
            raise StoreConflict("El almacenamiento cambió. Actualice la página antes de guardar otra vez.")
        if not response.ok:
            raise StoreError(f"Almacenamiento GitHub: HTTP {response.status_code}. Revise la conexión y los permisos.")
        return response.json()

    def read(self):
        result = self._request("GET", self.url, params={"ref": self.branch})
        try:
            if result.get("encoding") == "none":
                result = self._request("GET", f"https://api.github.com/repos/{self.repository}/git/blobs/{result['sha']}")
            return validate_state(json.loads(base64.b64decode(result["content"]))), result["sha"]
        except (KeyError, ValueError, TypeError):
            raise StoreError("No se pudo leer el respaldo administrativo de GitHub.") from None

    def write(self, value, expected):
        result = self._request("PUT", self.url, json={
            "message": "Urnivo: guardar revisión administrativa", "branch": self.branch,
            "sha": expected, "content": base64.b64encode(encode(validate_state(value))).decode(),
        })
        return result["content"]["sha"]


def settings(secret_values=None):
    if secret_values is None:
        try:
            secret_values = st.secrets.to_dict()
        except Exception:
            secret_values = {}
    values = secret_values.get("admin_storage", {})
    return {
        "local_path": os.environ.get("URNIVO_ADMIN_STORE_PATH", ""),
        "repository": str(values.get("repository", "TU_USUARIO/TU_REPOSITORIO")),
        "branch": str(values.get("branch", "urnivo-state")),
        "token": os.environ.get("URNIVO_ADMIN_STORE_TOKEN", "") or str(values.get("token", "")),
    }


def get_store():
    options = settings()
    if options["local_path"]:
        return FileStore(options["local_path"])
    if options["token"]:
        return GitHubStore(options["repository"], options["branch"], options["token"])
    return None


# Every save from this app clears this cache, so a longer TTL only delays edits made
# outside the app. At 5 s, every visitor blocked on GitHub whenever it expired.
@st.cache_data(ttl=30, max_entries=8, show_spinner=False)
def _remote_snapshot(repository, branch, credential_fingerprint, _token):
    return GitHubStore(repository, branch, _token).read()


def snapshot():
    options = settings()
    if options["local_path"]:
        return FileStore(options["local_path"]).read()
    if not options["token"]:
        return empty_state(), ""
    fingerprint = hashlib.sha256(options["token"].encode()).hexdigest()
    return _remote_snapshot(options["repository"], options["branch"], fingerprint, options["token"])


def scope(config):
    return f"{config.election.id}:{config.system.mode.upper()}"


def election_state(config, state=None):
    state = snapshot()[0] if state is None else state
    return copy.deepcopy(state["elections"].get(scope(config), {"master": None, "decisions": {}, "history": []}))


def save_election(config, value, *, expected):
    store = get_store()
    if store is None:
        raise StoreError("Configure el almacenamiento persistente antes de guardar.")
    root, revision = store.read()
    if revision != expected:
        _remote_snapshot.clear()
        raise StoreConflict("Otro administrador guardó cambios. Actualice la página y vuelva a revisar.")
    root["elections"][scope(config)] = copy.deepcopy(value)
    try:
        result = store.write(root, expected)
    finally:
        # Includes conflicts and writes whose response was lost: the next read
        # must establish the actual remote state instead of reusing our cache.
        _remote_snapshot.clear()
    return result
