import pytest

from src.token_loader import KoboTokenError, load_kobo_token


def test_environment_token_has_priority(tmp_path, monkeypatch):
    token_file = tmp_path / "token.txt"
    token_file.write_text("file-token", encoding="utf-8")
    monkeypatch.setenv("KOBO_TEST_TOKEN", "env-token")
    assert load_kobo_token(env_name="KOBO_TEST_TOKEN", local_file=token_file) == "env-token"


def test_local_token_is_development_fallback(tmp_path, monkeypatch):
    token_file = tmp_path / "token.txt"
    token_file.write_text("file-token\n", encoding="utf-8")
    monkeypatch.delenv("KOBO_TEST_TOKEN", raising=False)
    assert load_kobo_token(env_name="KOBO_TEST_TOKEN", local_file=token_file) == "file-token"


def test_missing_token_error_does_not_contain_secret(tmp_path, monkeypatch):
    monkeypatch.delenv("KOBO_TEST_TOKEN", raising=False)
    with pytest.raises(KoboTokenError, match="No se encontró"):
        load_kobo_token(env_name="KOBO_TEST_TOKEN", local_file=tmp_path / "missing")
