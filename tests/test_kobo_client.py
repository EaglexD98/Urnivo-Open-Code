from unittest.mock import Mock

import pytest
import requests

from src.kobo_client import (
    KoboAuthenticationError,
    KoboClient,
    KoboConnectionError,
    KoboNotFoundError,
    KoboPermissionError,
    KoboRateLimitError,
    KoboResponseError,
    KoboServerError,
    KoboTimeoutError,
)


def response(payload=None, status=200):
    item = Mock()
    item.status_code = status
    item.headers = {"Content-Type": "application/json"}
    item.json.return_value = payload
    if status >= 400:
        item.raise_for_status.side_effect = requests.HTTPError(response=item)
    return item


def client_with(*responses):
    session = Mock()
    session.headers = {}
    session.get.side_effect = list(responses)
    client = KoboClient(
        server="https://kf.kobotoolbox.org", token="test-token",
        asset_uid="asset123", timeout_seconds=7, session=session,
    )
    return client, session


def test_fetch_submissions_200_uses_v2_get_and_timeout():
    client, session = client_with(response({"results": [{"_id": 1}], "next": None}))
    assert client.fetch_submissions() == [{"_id": 1}]
    session.get.assert_called_once_with(
        "https://kf.kobotoolbox.org/api/v2/assets/asset123/data/",
        params=None, timeout=7,
    )


def test_fetch_submissions_follows_all_pages():
    client, session = client_with(
        response({"results": [{"_id": 1}], "next": "https://kf.kobotoolbox.org/api/v2/assets/asset123/data/?page=2"}),
        response({"results": [{"_id": 2}], "next": None}),
    )
    assert client.fetch_submissions() == [{"_id": 1}, {"_id": 2}]
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (401, KoboAuthenticationError), (403, KoboPermissionError),
        (404, KoboNotFoundError), (429, KoboRateLimitError),
        (500, KoboServerError),
    ],
)
def test_http_errors_are_mapped_to_safe_messages(status, error_type):
    client, _ = client_with(response({}, status=status))
    with pytest.raises(error_type):
        client.fetch_submissions()


@pytest.mark.parametrize(
    ("network_error", "error_type"),
    [(requests.Timeout(), KoboTimeoutError), (requests.ConnectionError(), KoboConnectionError)],
)
def test_network_errors_are_mapped(network_error, error_type):
    session = Mock()
    session.headers = {}
    session.get.side_effect = network_error
    client = KoboClient(
        server="https://kf.kobotoolbox.org", token="secret",
        asset_uid="asset123", session=session,
    )
    with pytest.raises(error_type):
        client.fetch_submissions()


def test_invalid_json_is_rejected():
    item = response({})
    item.json.side_effect = ValueError("bad json")
    client, _ = client_with(item)
    with pytest.raises(KoboResponseError, match="JSON inválida"):
        client.fetch_submissions()


def test_missing_results_is_rejected():
    client, _ = client_with(response({"count": 0, "next": None}))
    with pytest.raises(KoboResponseError, match="results"):
        client.fetch_submissions()


def test_external_pagination_url_is_rejected_before_sending_token():
    client, session = client_with(response({"results": [], "next": "https://example.org/data"}))
    with pytest.raises(KoboResponseError, match="externa"):
        client.fetch_submissions()
    assert session.get.call_count == 1


def test_server_must_use_https():
    with pytest.raises(ValueError, match="HTTPS"):
        KoboClient(server="http://kf.kobotoolbox.org", token="x")
