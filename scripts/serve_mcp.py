"""Sert un serveur MCP sur stdio, pour un role fixe (phase 7, ADR 004).

Chaque entree d'un fichier `--mcp-config` de `hermes/config/mcp/` lance ce
script : un processus = un serveur = un role. Le role est fige a la ligne de
commande — le client ne peut pas le negocier — et le serveur applique en plus
ses propres permissions (`ToolSpec.allowed_roles`).

Usage :
    python scripts/serve_mcp.py --server market-data --role HERMES

Serveurs disponibles ici : market-data, macro-data, technical-analysis,
portfolio, risk. Les serveurs broker exigent le connecteur demo reel
(P5-006) : les servir sur un MockBroker vide dans un processus isole
mentirait a l'appelant — refus explicite plutot que donnee trompeuse.
"""

import argparse
import asyncio
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from domain.enums import Timeframe
from domain.models import (
    Candle,
    Money,
    Order,
    Pair,
    Position,
    RiskEvaluation,
    RiskState,
    SimilarTradesQuery,
    TradeFeatures,
)
from engines.risk import RiskEngineConfig
from infrastructure.config import get_settings
from infrastructure.db import create_engine, create_session_factory
from infrastructure.execution.repository import PostgresExecutionRepository
from infrastructure.experience import PostgresFeatureRepository
from infrastructure.logging import configure_logging
from infrastructure.macro_data import NullMacroDataProvider
from infrastructure.market_data import PostgresCandleRepository
from infrastructure.risk import (
    PostgresRiskEvaluationRepository,
    PostgresRiskStateRepository,
    RiskService,
)
from mcp.common import MCPServer, Role, run_stdio
from mcp.experience import build_experience_server
from mcp.macro_data import build_macro_data_server
from mcp.market_data import build_market_data_server
from mcp.portfolio import build_portfolio_server
from mcp.risk import build_risk_server
from mcp.technical_analysis import build_technical_analysis_server

_UNSERVABLE = {
    "broker-read": "exige le connecteur demo reel (backlog P5-006)",
    "broker-write": "reserve au processus de l'Execution Gateway, jamais servi a un LLM",
}


class _SessionCandlePort:
    """Port de lecture de bougies : une session par appel.

    Un serveur stdio vit des heures ; garder une session ouverte en
    permanence la rendrait fragile aux coupures. Chaque lecture ouvre et
    ferme la sienne.
    """

    def __init__(self, session_factory: object) -> None:
        self._factory = session_factory

    async def fetch_latest(
        self, pair: Pair, timeframe: Timeframe, *, as_of: datetime, limit: int
    ) -> list[Candle]:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresCandleRepository(session).fetch_latest(
                pair, timeframe, as_of=as_of, limit=limit
            )


class _SessionPositionPort:
    """Port de lecture des ordres et positions : une session par appel."""

    def __init__(self, session_factory: object) -> None:
        self._factory = session_factory

    async def list_positions(self, *, include_closed: bool = False) -> list[Position]:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresExecutionRepository(session).list_positions(
                include_closed=include_closed
            )

    async def list_orders(self, *, active_only: bool = False) -> list[Order]:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresExecutionRepository(session).list_orders(active_only=active_only)


class _SessionRiskStates:
    """Depot d'etats de risque : une session par appel."""

    def __init__(self, session_factory: object) -> None:
        self._factory = session_factory

    async def load(self, business_date: date) -> RiskState | None:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresRiskStateRepository(session).load(business_date)

    async def load_latest_before(self, business_date: date) -> RiskState | None:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresRiskStateRepository(session).load_latest_before(business_date)

    async def save(self, state: RiskState) -> None:
        async with self._factory() as session:  # type: ignore[operator]
            await PostgresRiskStateRepository(session).save(state)


class _SessionFeaturePort:
    """Index de trades : une session par appel."""

    def __init__(self, session_factory: object) -> None:
        self._factory = session_factory

    async def index(self, features: TradeFeatures) -> bool:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresFeatureRepository(session).index(features)

    async def search(self, query: SimilarTradesQuery) -> list[TradeFeatures]:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresFeatureRepository(session).search(query)

    async def count(self) -> int:
        async with self._factory() as session:  # type: ignore[operator]
            return await PostgresFeatureRepository(session).count()


class _SessionRiskEvaluations:
    """Depot d'evaluations : une session par appel."""

    def __init__(self, session_factory: object) -> None:
        self._factory = session_factory

    async def insert(self, evaluation: RiskEvaluation) -> None:
        async with self._factory() as session:  # type: ignore[operator]
            await PostgresRiskEvaluationRepository(session).insert(evaluation)


def build_server(name: str) -> MCPServer:
    settings = get_settings()
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    candles = _SessionCandlePort(factory)

    if name == "market-data":
        return build_market_data_server(candles)
    if name == "macro-data":
        # Aucune source macro n'est branchee (P6-005) : le serveur repond
        # SOURCE_UNAVAILABLE — un refus honnete, jamais une valeur inventee.
        return build_macro_data_server(NullMacroDataProvider())
    if name == "technical-analysis":
        return build_technical_analysis_server(candles)
    if name == "experience":
        return build_experience_server(_SessionFeaturePort(factory))
    if name in {"portfolio", "risk"}:
        risk = RiskService(
            _SessionRiskStates(factory),
            _SessionRiskEvaluations(factory),
            config=RiskEngineConfig(),
            reference_equity=Money.of(
                Decimal(settings.risk_reference_equity), settings.risk_account_currency
            ),
            # Pas de cle de signature : ce processus est en lecture ; il ne
            # doit pas pouvoir emettre de jeton d'approbation.
            signing_key=None,
        )
        if name == "risk":
            return build_risk_server(risk)
        return build_portfolio_server(_SessionPositionPort(factory), risk, candles_port=candles)
    if name in _UNSERVABLE:
        msg = f"serveur {name} : {_UNSERVABLE[name]}"
        raise SystemExit(msg)
    msg = f"serveur inconnu : {name}"
    raise SystemExit(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="nom du serveur MCP")
    parser.add_argument("--role", required=True, choices=[role.value for role in Role])
    args = parser.parse_args()

    # Les logs vont sur stderr : stdout est reserve au JSON-RPC.
    configure_logging(service=f"mcp-{args.server}", level="INFO", output="json")
    server = build_server(args.server)
    asyncio.run(run_stdio(server, role=Role(args.role)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
