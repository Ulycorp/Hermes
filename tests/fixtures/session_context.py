"""Faits de journee en memoire, pour les tests qui ne testent pas la journee.

Depuis que le Risk Engine relit les hard gates en base (plan §11.7), toute
evaluation qui doit aboutir a une approbation suppose une journee **conforme** :
journee ouverte, brief valide, paire en watchlist, plan conditionnel en
vigueur, aucun biais opposant, regulateur normal.

C'est voulu, et c'est meme tout l'interet : ne pas pouvoir verifier n'est pas
une raison d'autoriser. Mais la plupart des tests du Gateway, du flat manager
ou de la reconciliation ne parlent pas de la routine du matin — ils ont juste
besoin qu'une approbation soit possible. Leur faire decrire une journee
complete a la main les rendrait illisibles et ferait de chaque evolution de la
routine une reecriture de vingt fichiers.

D'ou `ConformingSessionSource` : une journee valide par defaut, dont on degrade
un fait a la fois quand c'est le sujet du test. Les tests qui verifient
vraiment les controles vivent dans `tests/regression/test_daytrading_hard_gates.py`
et construisent leurs propres cas.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from domain.enums import RegulatorState, TradingDayStatus, TradingSession
from domain.models import BackgroundBias, ConditionalPlan, Pair, WatchlistEntry
from engines.calendar import ScheduledEvent

#: Les plans conditionnels sont bornes dans le temps ; ceux des fixtures
#: couvrent volontairement une plage tres large, parce que les tests qui les
#: utilisent choisissent des instants varies et que leur sujet n'est pas la
#: peremption d'un plan.
_FROM = datetime(2020, 1, 1, tzinfo=UTC)
_UNTIL = datetime(2100, 1, 1, tzinfo=UTC)

#: Types de setup acceptes par defaut. Couvre les libelles employes par les
#: fixtures existantes, de sorte qu'un test qui ne parle pas de setup ne se
#: fasse pas refuser sur un vocabulaire.
DEFAULT_SETUP_TYPES = ("BREAKOUT_RETEST", "PULLBACK", "RANGE_REVERSAL", "CONTINUATION")


class ConformingSessionSource:
    """Journee conforme en memoire, degradable fait par fait.

    Repond a toutes les paires et a toutes les dates : le sujet des tests qui
    s'en servent est ailleurs, et un montage qui refuserait selon le jour de la
    semaine transformerait chaque suite en piege temporel.
    """

    def __init__(self, **overrides: object) -> None:
        self.status: TradingDayStatus | None = TradingDayStatus.OPEN
        self.brief_id: UUID | None = uuid4()
        self.allowed_setup_types: tuple[str, ...] = DEFAULT_SETUP_TYPES
        self.biases: dict[str, BackgroundBias] = {}
        self.regulator: RegulatorState | None = RegulatorState.NORMAL
        self.events: tuple[ScheduledEvent, ...] = ()
        #: Paires hors watchlist. Vide par defaut : toute paire est surveillee.
        self.excluded: frozenset[str] = frozenset()
        for key, value in overrides.items():
            setattr(self, key, value)

    async def trading_day_status(self, trading_date: date) -> TradingDayStatus | None:
        del trading_date
        return self.status

    async def morning_brief_id(self, trading_date: date) -> UUID | None:
        del trading_date
        return self.brief_id

    async def watchlist_entry(self, trading_date: date, pair: Pair) -> WatchlistEntry | None:
        del trading_date
        if str(pair) in self.excluded:
            return None
        return WatchlistEntry(
            pair=pair,
            rank=1,
            liquidity_tier="TIER_1",
            driver_alignment="ALIGNED",
            allowed_sessions=(TradingSession.LONDON, TradingSession.OVERLAP),
            reason="fixture de test",
        )

    async def conditional_plan(
        self, trading_date: date, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        del trading_date, at
        if str(pair) in self.excluded:
            return None
        return ConditionalPlan(
            trading_day_id=uuid4(),
            pair=pair,
            fundamental_scenario="fixture de test",
            trigger="fixture de test",
            expected_reaction="fixture de test",
            technical_location="fixture de test",
            allowed_setup_types=self.allowed_setup_types,
            invalidation="fixture de test",
            source="tests.fixtures.session_context",
            valid_from=_FROM,
            expires_at=_UNTIL,
        )

    async def background_bias(self, currency: str, at: datetime) -> BackgroundBias | None:
        del at
        return self.biases.get(currency)

    async def regulator_state(self, trading_date: date) -> RegulatorState | None:
        del trading_date
        return self.regulator

    async def scheduled_events(self, at: datetime) -> Sequence[ScheduledEvent]:
        del at
        return self.events


__all__ = ["DEFAULT_SETUP_TYPES", "ConformingSessionSource"]
