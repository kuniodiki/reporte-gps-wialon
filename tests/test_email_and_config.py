"""Pruebas de correo (dry-run) y validación de configuración."""

from __future__ import annotations

import pytest

from dumax_fleet_health.config import ConfigError, EmailConfig, load_config
from dumax_fleet_health.notifications.email_notifier import send_notification

from conftest import build_result, make_raw_unit


def _dry_run_config() -> EmailConfig:
    return EmailConfig(
        dry_run=True,
        always_send=False,
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="u",
        smtp_password="p",
        email_from="from@example.com",
        email_to=("to@example.com",),
        email_cc=(),
    )


def test_email_dry_run_does_not_send(rules):
    units = [make_raw_unit(1, hours_ago=100)]  # genera una incidencia (novedad)
    result = build_result(units, rules)
    res = send_notification(result, _dry_run_config(), html_body="<p>hola</p>")
    assert res.sent is False
    assert res.attempted is False
    assert "DRY_RUN" in res.reason


def test_email_skips_when_no_novelty(rules):
    units = [make_raw_unit(1, hours_ago=1)]  # todo OPERANDO, sin novedad
    result = build_result(units, rules)
    cfg = _dry_run_config()
    res = send_notification(result, cfg, html_body="<p>hola</p>")
    assert res.attempted is False
    assert "novedad" in res.reason.lower()


def test_missing_token_raises(monkeypatch):
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    monkeypatch.setenv("MOCK", "false")
    with pytest.raises(ConfigError):
        load_config(require_token=True)


def test_mock_mode_allows_no_token(monkeypatch):
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    monkeypatch.setenv("MOCK", "true")
    config = load_config()
    assert config.mock is True
    assert config.wialon_token is None
