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

from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from domain.enums import BrokerEnvironment, Timeframe
from domain.models import (
    BrokerAccount,
    BrokerOrder,
    BrokerPosition,
    Candle,
    DailyRoutineState,
    InstrumentMetadata,
    Order,
    Pair,
    PortfolioContext,
    Position,
    RiskEvaluation,
    RiskState,
    TradeProposal,
    TradingDay,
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


class RoutineReadPort(Protocol):
    """Lecture de la journee logique et de son avancement (plan section 12.2).

    Deliberement depourvu de toute methode d'ouverture, de fermeture ou de
    transition : la journee est ouverte par le reset de 23h00 et avancee par le
    Scheduler. Un outil d'analyse la lit, il ne la fait pas avancer.

    Les deux methodes rendent `None` quand la ligne n'existe pas encore. C'est
    une information — « la journee n'a pas ete ouverte » — que l'appelant
    traduit en refus explicite, jamais en journee par defaut.
    """

    async def get_trading_day(self, trading_date: date) -> TradingDay | None: ...

    async def get_routine_state(self, trading_date: date) -> DailyRoutineState | None: ...


class PerformanceReadPort(Protocol):
    """Historique des resultats en R net, pour le regulateur statistique.

    Le port existe pour distinguer deux situations que le regulateur ne doit
    jamais confondre : « aucun trade clos a ce jour » (liste vide, echantillon
    insuffisant, aucune conclusion) et « historique illisible » (port absent,
    donc `SOURCE_UNAVAILABLE`). Passer une liste vide dans le second cas
    reviendrait a affirmer une absence de trades que personne n'a verifiee.
    """

    async def recent_net_r(self, *, limit: int, as_of: datetime) -> list[Decimal]:
        """R nets des derniers trades clos, du plus ancien au plus recent.

        L'ordre chronologique est contractuel : le drawdown en depend, et une
        serie inversee ferait apparaitre un creux qui n'a jamais eu lieu.
        """
        ...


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
