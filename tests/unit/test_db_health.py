"""Sonde de sante de la base (PLAN section 18).

Non-regression : la sonde doit repondre DOWN quelle que soit la panne, y
compris lorsque le pilote leve une exception hors hierarchie SQLAlchemy
(identifiants errones -> `asyncpg.InvalidPasswordError`). Une sonde qui
propage transforme une base indisponible en erreur 500 : le systeme ne sait
alors plus dire *pourquoi* il est en panne.
"""

import asyncio
from typing import Never

import pytest

from domain.enums import HealthState
from infrastructure.db.health import DEPENDENCY_NAME, check_database


class _DriverError(Exception):
    """Simule une exception propre au pilote, hors hierarchie SQLAlchemy."""


class _FailingEngine:
    def __init__(self, error: BaseException) -> None:
        self._error = error

    def connect(self) -> Never:
        raise self._error


class _HangingEngine:
    class _Connection:
        async def __aenter__(self) -> "_HangingEngine._Connection":
            await asyncio.sleep(60)
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    def connect(self) -> "_HangingEngine._Connection":
        return self._Connection()


@pytest.mark.parametrize(
    "error",
    [
        _DriverError("password authentication failed"),
        ConnectionRefusedError("connection refused"),
        RuntimeError("boucle asyncio fermee"),
    ],
    ids=["driver-error", "os-error", "runtime-error"],
)
async def test_any_failure_is_reported_as_down(error: Exception) -> None:
    component = await check_database(_FailingEngine(error), timeout_seconds=1.0)  # type: ignore[arg-type]

    assert component.name == DEPENDENCY_NAME
    assert component.state is HealthState.DOWN
    assert component.detail == type(error).__name__


async def test_failure_detail_never_leaks_the_message() -> None:
    """Le message d'un pilote contient souvent la DSN complete."""
    error = _DriverError("postgresql://hermes:motdepasse@db:5432/hermes_forex")

    component = await check_database(_FailingEngine(error), timeout_seconds=1.0)  # type: ignore[arg-type]

    assert component.detail is not None
    assert "motdepasse" not in component.detail


async def test_slow_database_times_out_instead_of_hanging() -> None:
    component = await check_database(_HangingEngine(), timeout_seconds=0.05)  # type: ignore[arg-type]

    assert component.state is HealthState.DOWN
    assert component.detail is not None
    assert "timeout" in component.detail
