"""Journalisation JSON et redaction des secrets (PLAN section 17)."""

import json
from typing import Any

import pytest
from pydantic import SecretStr

from infrastructure.logging import (
    CONTEXT_FIELDS,
    REDACTED,
    bind_log_context,
    clear_log_context,
    configure_logging,
    get_logger,
)


@pytest.fixture(autouse=True)
def _configured_logging() -> None:
    configure_logging(service="test-service", level="DEBUG", output="json")
    clear_log_context()


def emit(capsys: pytest.CaptureFixture[str], **fields: Any) -> dict[str, Any]:
    get_logger("test").info("evenement de test", **fields)
    captured = capsys.readouterr().out.strip()
    parsed: dict[str, Any] = json.loads(captured)
    return parsed


def test_output_is_json_with_mandatory_fields(capsys: pytest.CaptureFixture[str]) -> None:
    line = emit(capsys)

    for field in ("timestamp", "level", "service", "message", *CONTEXT_FIELDS):
        assert field in line, f"champ obligatoire manquant : {field}"
    assert line["service"] == "test-service"
    assert line["message"] == "evenement de test"


def test_context_fields_default_to_null(capsys: pytest.CaptureFixture[str]) -> None:
    line = emit(capsys)

    assert line["correlation_id"] is None
    assert line["decision_id"] is None


def test_bound_context_is_propagated(capsys: pytest.CaptureFixture[str]) -> None:
    bind_log_context(correlation_id="corr-1", decision_id="dec-1", pair="EUR_USD")

    line = emit(capsys)

    assert line["correlation_id"] == "corr-1"
    assert line["decision_id"] == "dec-1"
    assert line["pair"] == "EUR_USD"


def test_context_is_cleared(capsys: pytest.CaptureFixture[str]) -> None:
    bind_log_context(correlation_id="corr-1")
    clear_log_context()

    assert emit(capsys)["correlation_id"] is None


@pytest.mark.parametrize(
    "key",
    ["api_key", "broker_api_key", "access_token", "password", "authorization", "secret"],
)
def test_secret_like_keys_are_redacted(capsys: pytest.CaptureFixture[str], key: str) -> None:
    line = emit(capsys, **{key: "valeur-sensible"})

    assert line[key] == REDACTED
    assert "valeur-sensible" not in json.dumps(line)


def test_nested_secrets_are_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    line = emit(capsys, broker={"account": "demo-1", "api_key": "valeur-sensible"})

    assert line["broker"]["api_key"] == REDACTED
    assert line["broker"]["account"] == "demo-1"


def test_secretstr_values_are_redacted_whatever_the_key(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Filet de securite : meme sous un nom anodin, un SecretStr est masque."""
    line = emit(capsys, broker_handle=SecretStr("valeur-sensible"))

    assert line["broker_handle"] == REDACTED
