"""Pruebas del cliente Wialon (sin red real)."""

from __future__ import annotations

import json

import pytest
import requests

from dumax_fleet_health.wialon_client import WialonClient, WialonError


class FakeResponse:
    def __init__(self, payload, status_code=200, is_json=True):
        self._payload = payload
        self.status_code = status_code
        self._is_json = is_json

    def json(self):
        if not self._is_json:
            raise json.JSONDecodeError("no json", "", 0)
        return self._payload


def test_empty_token_raises():
    with pytest.raises(WialonError):
        WialonClient("", "http://host")


def test_login_success(monkeypatch):
    client = WialonClient("tok", "http://host", max_retries=1, backoff_seconds=0)
    monkeypatch.setattr(client._session, "post", lambda *a, **k: FakeResponse({"eid": "SID123"}))
    client.login()
    # El sid no se expone públicamente; verificamos vía búsqueda posterior.
    monkeypatch.setattr(
        client._session, "post", lambda *a, **k: FakeResponse({"items": [{"id": 1, "nm": "U"}]})
    )
    units = client.search_units()
    assert units == [{"id": 1, "nm": "U"}]


def test_wialon_error_response(monkeypatch):
    client = WialonClient("tok", "http://host", max_retries=2, backoff_seconds=0)
    monkeypatch.setattr(
        client._session, "post", lambda *a, **k: FakeResponse({"error": 7, "reason": "Access denied"})
    )
    with pytest.raises(WialonError) as exc:
        client.login()
    assert "7" in str(exc.value)


def test_timeout_retries_then_fails(monkeypatch):
    client = WialonClient("tok", "http://host", max_retries=2, backoff_seconds=0)

    def always_timeout(*args, **kwargs):
        raise requests.Timeout()

    monkeypatch.setattr(client._session, "post", always_timeout)
    with pytest.raises(WialonError) as exc:
        client.login()
    assert "intentos" in str(exc.value)


def test_invalid_json_retries_then_fails(monkeypatch):
    client = WialonClient("tok", "http://host", max_retries=2, backoff_seconds=0)
    monkeypatch.setattr(
        client._session, "post", lambda *a, **k: FakeResponse(None, is_json=False)
    )
    with pytest.raises(WialonError):
        client.login()
