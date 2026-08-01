"""Lecture en base des faits de journee, pour le Risk Engine (plan §11.7).

    « Comme pour le R/R, le Risk Engine doit recalculer les hard gates depuis
      les donnees persistees et ne pas faire confiance uniquement au contexte
      transmis par Hermes ou a un outil MCP accessible par le LLM. »

`PersistedSessionContext` implemente `SessionContextSource` sur les depots
reels. Il ne contient aucune regle : il lit, et c'est tout. L'arbitrage reste
dans `engines/risk/gates.py`, ou il est testable sans base.

Deux details de conception meritent d'etre expliques.

**La journee est resolue une seule fois.** Watchlist et plans conditionnels
sont indexes par `trading_day_id`, pas par date ; les traduire demande de lire
la journee. Cette lecture est memorisee par date le temps d'une evaluation :
sans cela, une seule evaluation ferait quatre fois la meme requete, et surtout
deux appels pourraient tomber de part et d'autre d'un reset et repondre sur
deux journees differentes.

**Une lecture qui echoue n'est jamais un feu vert.** Une panne de base ne doit
pas se lire comme « aucune contrainte » : l'exception remonte, l'evaluation
echoue, et le trade n'a pas lieu. C'est le sens de la marche par defaut du
systeme, `TRADING_DISABLED`.
"""

from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID

from domain.enums import RegulatorState, TradingDayStatus
from domain.models import BackgroundBias, ConditionalPlan, Pair, TradingDay, WatchlistEntry
from engines.calendar import ScheduledEvent
from infrastructure.routine.repository import (
    ConditionalPlanRepository,
    MorningBriefRepository,
    TradingDayRepository,
    WatchlistRepository,
)
from infrastructure.statistics.repository import RegulatorRepository


class PersistedSessionContext:
    """Faits de journee relus dans PostgreSQL.

    Cette classe est la raison pour laquelle les controles de session sont des
    hard gates et pas des indications : ce qu'elle rend fait autorite sur ce
    que l'appelant a declare.
    """

    def __init__(
        self,
        *,
        days: TradingDayRepository,
        watchlists: WatchlistRepository,
        plans: ConditionalPlanRepository,
        briefs: MorningBriefRepository,
        regulator: RegulatorRepository,
    ) -> None:
        self._days = days
        self._watchlists = watchlists
        self._plans = plans
        self._briefs = briefs
        self._regulator = regulator
        self._day_cache: dict[date, TradingDay | None] = {}

    async def _day(self, trading_date: date) -> TradingDay | None:
        """Journee logique, lue une fois puis memorisee.

        Le cache est volontairement sans expiration : une instance vit le temps
        d'une requete d'evaluation. Le partager entre journees rendrait la
        bascule de 23h00 invisible.
        """
        if trading_date not in self._day_cache:
            self._day_cache[trading_date] = await self._days.get(trading_date)
        return self._day_cache[trading_date]

    async def trading_day_status(self, trading_date: date) -> TradingDayStatus | None:
        day = await self._day(trading_date)
        return day.status if day is not None else None

    async def morning_brief_id(self, trading_date: date) -> UUID | None:
        """Identifiant du brief **valide**, pas seulement genere.

        Un brief redige mais jamais valide par Hermes ne compte pas : la
        routine exige une validation explicite avant que la journee soit
        ouverte a l'entree (ROUTINE-005).
        """
        brief = await self._briefs.get_brief_for_date(trading_date)
        if brief is None or brief.validated_by_hermes_at is None:
            return None
        return brief.id

    async def watchlist_entry(self, trading_date: date, pair: Pair) -> WatchlistEntry | None:
        day = await self._day(trading_date)
        if day is None:
            return None
        return await self._watchlists.get_entry(day.id, pair)

    async def conditional_plan(
        self, trading_date: date, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        day = await self._day(trading_date)
        if day is None:
            return None
        return await self._plans.plan_at(day.id, pair, at)

    async def background_bias(self, currency: str, at: datetime) -> BackgroundBias | None:
        return await self._briefs.background_bias_at(currency, at)

    async def regulator_state(self, trading_date: date) -> RegulatorState | None:
        state = await self._regulator.get(trading_date)
        return state.state if state is not None else None

    async def scheduled_events(self, at: datetime) -> Sequence[ScheduledEvent]:
        """Publications macro connues autour de cet instant.

        Aucune source de calendrier macro n'est branchee (P6-005), donc la
        liste est vide et le blackout **evenementiel** ne peut pas etre
        applique. Les blackouts **horaires** de `DEFAULT_BLACKOUTS`, eux, le
        sont : ils ne dependent d'aucune source externe. Le jour ou la source
        existera, elle se branche ici et nulle part ailleurs.
        """
        del at
        return ()


__all__ = ["PersistedSessionContext"]
