"""Verrou de securite demo (PLAN sections 14 et 150).

Ces tests protegent l'invariant le plus important de la phase 1 : le systeme
ne peut pas basculer en reel par accident.
"""

import pytest
from pydantic import SecretStr

from domain.enums import BrokerEnvironment, Environment, TradingMode, TradingStatus
from infrastructure.config import Settings, evaluate_trading_safety
from infrastructure.config.safety import LIVE_CONFIRMATION_PHRASE


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "database_url": "postgresql+asyncpg://test:test@localhost:5432/test",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_defaults_are_demo() -> None:
    settings = make_settings()

    assert settings.demo_mode is True
    assert settings.environment is Environment.DEV
    assert settings.broker_environment is BrokerEnvironment.DEMO
    assert settings.trading_mode is TradingMode.OBSERVE


def test_default_configuration_is_enabled_without_broker_writes() -> None:
    safety = evaluate_trading_safety(make_settings())

    assert safety.status is TradingStatus.ENABLED
    # OBSERVE n'emet aucun ordre (FONCTIONNEMENT section 42).
    assert safety.broker_writes_allowed is False


@pytest.mark.parametrize(
    "mode",
    [TradingMode.DEMO_MANUAL_APPROVAL, TradingMode.DEMO_AUTONOMOUS],
)
def test_demo_execution_modes_allow_broker_writes(mode: TradingMode) -> None:
    safety = evaluate_trading_safety(make_settings(trading_mode=mode))

    assert safety.status is TradingStatus.ENABLED
    assert safety.broker_writes_allowed is True


def test_live_broker_is_refused_even_with_every_control_set() -> None:
    """Le reel n'est pas implemente : aucune combinaison ne doit l'autoriser."""
    safety = evaluate_trading_safety(
        make_settings(
            environment=Environment.LIVE,
            demo_mode=False,
            broker_environment=BrokerEnvironment.LIVE,
            trading_mode=TradingMode.LIVE,
            live_trading_unlocked=True,
            live_trading_confirmation=SecretStr(LIVE_CONFIRMATION_PHRASE),
        )
    )

    assert safety.status is TradingStatus.DISABLED
    assert safety.broker_writes_allowed is False
    assert any("mode reel non implemente" in reason for reason in safety.reasons)


def test_live_broker_refused_when_demo_mode_still_true() -> None:
    safety = evaluate_trading_safety(make_settings(broker_environment=BrokerEnvironment.LIVE))

    assert safety.status is TradingStatus.DISABLED
    assert any("demo_mode=true" in reason for reason in safety.reasons)


def test_single_unlock_flag_is_not_enough() -> None:
    """Un seul controle ne doit jamais suffire (PLAN section 14)."""
    safety = evaluate_trading_safety(
        make_settings(
            broker_environment=BrokerEnvironment.LIVE,
            live_trading_unlocked=True,
        )
    )

    assert safety.status is TradingStatus.DISABLED
    assert len(safety.reasons) > 1


def test_wrong_confirmation_phrase_is_refused() -> None:
    safety = evaluate_trading_safety(
        make_settings(
            environment=Environment.LIVE,
            demo_mode=False,
            broker_environment=BrokerEnvironment.LIVE,
            trading_mode=TradingMode.LIVE,
            live_trading_unlocked=True,
            live_trading_confirmation=SecretStr("yes"),
        )
    )

    assert safety.status is TradingStatus.DISABLED
    assert any("confirmation" in reason for reason in safety.reasons)


def test_inconsistent_demo_configuration_is_refused() -> None:
    safety = evaluate_trading_safety(
        make_settings(demo_mode=False, broker_environment=BrokerEnvironment.DEMO)
    )

    assert safety.status is TradingStatus.DISABLED
    assert any("CONFIG_INCONSISTENT" in reason for reason in safety.reasons)


def test_live_trading_mode_on_demo_broker_is_refused() -> None:
    safety = evaluate_trading_safety(make_settings(trading_mode=TradingMode.LIVE))

    assert safety.status is TradingStatus.DISABLED
    assert any("MODE_MISMATCH" in reason for reason in safety.reasons)


def test_secrets_never_appear_in_repr_or_dump() -> None:
    """MASTER section 23 : aucun secret ne doit fuir par un dump ou un log."""
    settings = make_settings(broker_api_key=SecretStr("super-secret-key"))

    assert "super-secret-key" not in repr(settings)
    assert "super-secret-key" not in str(settings.model_dump())
