"""Contrat d'evenement et idempotence (MASTER sections 14 et 30)."""

from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from domain.enums import EventSeverity, EventType
from domain.models import EventEnvelope, Pair, build_deduplication_key

OCCURRED_AT = datetime(2026, 8, 1, 15, 0, tzinfo=UTC)


def make_event(**overrides: object) -> EventEnvelope:
    payload: dict[str, object] = {
        "type": EventType.CANDLE_H1_CLOSED,
        "occurred_at": OCCURRED_AT,
        "pair": Pair("EUR_USD"),
        "source": "watcher",
    }
    payload.update(overrides)
    return EventEnvelope(**payload)  # type: ignore[arg-type]


def test_deduplication_key_matches_documented_format() -> None:
    event = make_event()

    assert event.deduplication_key == "CANDLE_H1_CLOSED:EUR_USD:2026-08-01T15:00:00Z"


def test_same_fact_produces_same_key_regardless_of_event_id() -> None:
    """Deux emissions du meme fait doivent etre dedupliquables."""
    first = make_event(event_id=uuid4())
    second = make_event(event_id=uuid4())

    assert first.event_id != second.event_id
    assert first.deduplication_key == second.deduplication_key


def test_key_is_timezone_independent() -> None:
    tokyo = timezone(timedelta(hours=9))
    same_instant = OCCURRED_AT.astimezone(tokyo)

    assert make_event(occurred_at=same_instant).deduplication_key == (
        make_event().deduplication_key
    )


def test_explicit_key_is_preserved() -> None:
    event = make_event(deduplication_key="custom:key")

    assert event.deduplication_key == "custom:key"


def test_event_without_pair_uses_placeholder_segment() -> None:
    key = build_deduplication_key(event_type=EventType.BROKER_DISCONNECTED, occurred_at=OCCURRED_AT)

    assert key == "BROKER_DISCONNECTED:-:2026-08-01T15:00:00Z"


def test_entity_id_is_appended_when_present() -> None:
    key = build_deduplication_key(
        event_type=EventType.SETUP_EXPIRED,
        occurred_at=OCCURRED_AT,
        entity_id="setup_42",
    )

    assert key.endswith(":setup_42")


def test_envelope_is_frozen_and_strict() -> None:
    event = make_event()

    with pytest.raises(ValidationError):
        event.severity = EventSeverity.CRITICAL  # type: ignore[misc]

    with pytest.raises(ValidationError):
        make_event(unexpected_field="x")


def test_pair_serialises_as_plain_string() -> None:
    dumped = make_event().model_dump(mode="json")

    assert dumped["pair"] == "EUR_USD"
    assert dumped["severity"] == "INFO"


def test_naive_occurred_at_is_refused() -> None:
    with pytest.raises(ValidationError):
        make_event(occurred_at=datetime(2026, 8, 1, 15, 0))  # noqa: DTZ001
