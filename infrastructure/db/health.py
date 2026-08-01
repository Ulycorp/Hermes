"""Verification de la dependance base de donnees (PLAN section 18)."""

import asyncio
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from domain.enums import HealthState
from domain.models import ComponentHealth

DEPENDENCY_NAME = "postgresql"


async def check_database(engine: AsyncEngine, *, timeout_seconds: float) -> ComponentHealth:
    """Execute un `SELECT 1` borne dans le temps.

    Un check de sante ne doit ni bloquer, ni echouer :

    - **timeout** : sans borne, une base injoignable fige `/health/ready` et,
      par ricochet, le health check Docker et l'orchestration au demarrage ;
    - **capture large** : le pilote peut remonter ses propres exceptions sans
      passer par la hierarchie SQLAlchemy (par exemple
      `asyncpg.InvalidPasswordError` sur des identifiants errones). Une
      dependance en panne doit produire `DOWN`, jamais une erreur 500 : c'est
      precisement quand tout va mal que la sonde doit repondre.

    Seul le **type** de l'exception est expose : les messages des pilotes
    contiennent frequemment la DSN complete, mot de passe inclus, et une
    reponse de health check est lisible sans authentification
    (MASTER section 23).
    """
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_seconds), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except TimeoutError:
        return _down(f"timeout apres {timeout_seconds}s", started)
    except Exception as exc:  # noqa: BLE001 - une sonde ne propage jamais
        return _down(type(exc).__name__, started)

    return ComponentHealth(
        name=DEPENDENCY_NAME,
        state=HealthState.UP,
        latency_ms=_elapsed_ms(started),
    )


def _down(detail: str, started: float) -> ComponentHealth:
    return ComponentHealth(
        name=DEPENDENCY_NAME,
        state=HealthState.DOWN,
        detail=detail,
        latency_ms=_elapsed_ms(started),
    )


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)
