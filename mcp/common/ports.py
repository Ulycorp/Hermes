"""Ports etroits : le moindre privilege au niveau du typage.

Un serveur MCP ne recoit jamais un objet plus puissant que ce dont il a
besoin. Le Market Data MCP obtient un port qui sait lire des bougies, pas un
depot qui sait aussi en ecrire ; le Broker MCP **read** obtient un port sans
`place_order`. La regle n'est donc pas seulement verifiee a l'appel : elle
est verifiee par mypy a la construction.

C'est la traduction en types de MASTER section 8 (« principe du moindre
privilege ») et de MASTER section 22 (« seul l'Execution Gateway ecrit chez
le broker »).
"""

from datetime import datetime
from typing import Protocol

from domain.enums import BrokerEnvironment, Timeframe
from domain.models import (
    BrokerAccount,
    BrokerOrder,
    BrokerPosition,
    Candle,
    InstrumentMetadata,
    Order,
    Pair,
    PortfolioContext,
    Position,
    RiskEvaluation,
    RiskState,
    TradeProposal,
)
from engines.risk import RiskEngineConfig


class CandleReadPort(Protocol):
    """Lecture de bougies cloturees. Aucune ecriture possible."""

    async def fetch_latest(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        as_of: datetime,
        limit: int,
    ) -> list[Candle]: ...


class PositionReadPort(Protocol):
    """Lecture de l'etat local des ordres et positions."""

    async def list_positions(self, *, include_closed: bool = False) -> list[Position]: ...

    async def list_orders(self, *, active_only: bool = False) -> list[Order]: ...


class BrokerReadPort(Protocol):
    """Sous-ensemble **lecture** du `BrokerAdapter`.

    Volontairement depourvu de `place_order`, `cancel_order`, `modify_stop`,
    `modify_target` et `close_position` : un serveur qui recoit ce port ne
    peut pas ecrire, quelle que soit la configuration des permissions.
    """

    @property
    def name(self) -> str: ...

    @property
    def environment(self) -> BrokerEnvironment: ...

    async def get_account(self) -> BrokerAccount: ...

    async def get_positions(self) -> list[BrokerPosition]: ...

    async def get_orders(self) -> list[BrokerOrder]: ...


class RiskReadPort(Protocol):
    """Sous-ensemble du Risk Engine expose aux outils.

    MASTER section 8.5 : « ce MCP expose le Risk Engine mais ne permet jamais
    de modifier ses regles ». Les transitions d'etat (`order_placed`,
    `position_closed`, `set_kill_switch`) sont hors de ce port : elles
    appartiennent au Gateway et au Watcher, pas a un outil d'analyse.
    """

    @property
    def config(self) -> RiskEngineConfig: ...

    async def current_state(self, *, now: datetime | None = None) -> RiskState: ...

    async def evaluate(
        self,
        proposal: TradeProposal,
        *,
        portfolio: PortfolioContext | None = None,
        instrument: InstrumentMetadata | None = None,
        now: datetime | None = None,
    ) -> RiskEvaluation: ...
