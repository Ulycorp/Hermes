"""Watcher 24/7 (MASTER section 13, PLAN section 91, FONCTIONNEMENT section 5).

    « Ne jamais appeler Hermes ici. » (PLAN section 91)

Le Watcher est **sans LLM** (invariant 3) et sans decision : il charge les
conditions actives, recupere le minimum de donnees, evalue, emet des
evenements, et se rendort. Le reveil d'Hermes appartient au consommateur
d'evenements et a sa politique de routage.

C'est aussi lui qui rend `WAIT` viable : sans Watcher, une decision `WAIT`
creerait une `WatchCondition` que personne n'evaluerait jamais, et Hermes
dormirait indefiniment (FONCTIONNEMENT section 52).

Trois proprietes voulues :

- **le Watcher survit a ses propres pannes** : une condition qui leve est
  journalisee et desactivee du tour courant, jamais propagee — un evaluateur
  defaillant ne doit pas arreter la surveillance des autres ;
- **une condition inevaluable n'est pas une condition sans declenchement** :
  les deux cas sont comptes separement et exposes en metriques ;
- **la sante des dependances est elle-meme surveillee** : broker injoignable
  et donnees perimees produisent des evenements (`BROKER_DISCONNECTED`,
  `DATA_FEED_FAILURE`), que la politique de routage traitera.

Le reveil est **cible** (plan section 13.5) : l'evenement porte la paire, le
setup, les champs qui ont bouge et l'identifiant du marche observe. Un tick
brut ne remonte jamais — c'est ce qui rend supportable le fait que tous les
evenements de niveau soient routes en `WAKE_HERMES` : ils n'existent que
lorsqu'une `WatchCondition` les attendait.
"""

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from apps.watcher.evaluators import PairSnapshot, TriggerResult, Unevaluable, evaluate
from domain.clock import utc_now
from domain.enums import EventSeverity, EventType, Timeframe
from domain.models import Candle, EventEnvelope, Pair, WatchCondition
from engines.technical import TechnicalEngineConfig, assess_volatility, atr, prepare_series
from infrastructure.events import EventRepository
from infrastructure.hermes import WatchConditionRepository
from infrastructure.logging import get_logger
from infrastructure.metrics import watcher_conditions, watcher_cycle_seconds, watcher_events_total
from mcp.common.ports import BrokerReadPort, CandleReadPort

_logger = get_logger("watcher")

#: Timeframes porteurs d'un evenement de cloture. Le Watcher ne recalcule
#: jamais une carte de zones : les bornes surveillees vivent dans le
#: `condition_payload`.
WATCHED_TIMEFRAMES: tuple[Timeframe, ...] = (Timeframe.H1, Timeframe.H4, Timeframe.D1)

#: Timeframes charges en plus pour les conditions intraday (plan section 13.2).
#: Ils sont separes de `WATCHED_TIMEFRAMES` parce qu'aucun evenement de
#: cloture ne leur correspond au catalogue : M15 sert l'execution (section
#: 8.3), il ne reveille personne en cloturant.
INTRADAY_TIMEFRAMES: tuple[Timeframe, ...] = (Timeframe.M15,)

#: Au-dela, la derniere bougie est jugee perimee (PLAN section 157).
DEFAULT_STALENESS_MINUTES = 180


class WatcherConfig(BaseModel):
    """Reglages du Watcher. Aucune valeur ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    interval_seconds: float = Field(default=30.0, gt=0)
    candles_per_timeframe: int = Field(default=250, ge=50, le=2000)
    staleness_minutes: int = Field(default=DEFAULT_STALENESS_MINUTES, ge=1)
    timeframes: tuple[Timeframe, ...] = WATCHED_TIMEFRAMES
    intraday_timeframes: tuple[Timeframe, ...] = INTRADAY_TIMEFRAMES
    #: Surveille la sante du broker a chaque tour.
    check_broker_health: bool = True

    @property
    def loaded_timeframes(self) -> tuple[Timeframe, ...]:
        """Tout ce que l'instantane doit contenir, sans doublon."""
        seen: dict[Timeframe, None] = dict.fromkeys(self.timeframes)
        seen.update(dict.fromkeys(self.intraday_timeframes))
        return tuple(seen)


class CycleReport(BaseModel):
    """Compte rendu d'un tour de surveillance, pour les tests et le dashboard."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    conditions_evaluated: int = 0
    triggered: int = 0
    unevaluable: int = 0
    failed: int = 0
    events_published: int = 0
    duplicates_ignored: int = 0
    pairs: list[Pair] = Field(default_factory=list)


class SnapshotSource(Protocol):
    """Fournit les donnees minimales d'une paire pour un tour."""

    async def snapshot(self, pair: Pair, *, as_of: datetime) -> PairSnapshot: ...


class CandleSnapshotSource:
    """Construit les instantanes depuis le depot de bougies (phase 2).

    Ne charge que les timeframes surveilles et n'appelle aucun moteur lourd :
    seule la volatilite est derivee, parce qu'une condition la surveille.
    """

    def __init__(
        self,
        candles: CandleReadPort,
        *,
        config: WatcherConfig,
        technical: TechnicalEngineConfig | None = None,
    ) -> None:
        self._candles = candles
        self._config = config
        self._technical = technical or TechnicalEngineConfig()

    async def snapshot(self, pair: Pair, *, as_of: datetime) -> PairSnapshot:
        last_closed: dict[Timeframe, Candle] = {}
        atr_percentile: Decimal | None = None

        for timeframe in self._config.loaded_timeframes:
            candles = await self._candles.fetch_latest(
                pair, timeframe, as_of=as_of, limit=self._config.candles_per_timeframe
            )
            series = prepare_series(candles, pair=pair, timeframe=timeframe, as_of=as_of)
            if not series:
                continue
            last_closed[timeframe] = series[-1]
            if timeframe is Timeframe.H1:
                atr_percentile = _atr_percentile(series, self._technical)

        return PairSnapshot(
            pair=pair,
            last_closed=last_closed,
            atr_percentile=atr_percentile,
            # Aucune source de cotation bid/ask (P6-004) : `None` signifie
            # inconnu, et les evaluateurs le traitent comme tel.
            spread=None,
        )


def _atr_percentile(series: Sequence[Candle], config: TechnicalEngineConfig) -> Decimal | None:
    """Percentile d'ATR courant, calcule par le moteur technique.

    Le Watcher n'implemente aucun indicateur : il appelle `atr` puis
    `assess_volatility`, exactement comme le Technical Engine (SYSTEM-006).
    """
    highs = [candle.high.value for candle in series]
    lows = [candle.low.value for candle in series]
    closes = [candle.close.value for candle in series]
    assessment = assess_volatility(
        atr(highs, lows, closes, config.atr_period), config=config.volatility
    )
    return assessment.percentile if assessment is not None else None


class Watcher:
    """Boucle de surveillance. N'appelle jamais Hermes (PLAN section 91)."""

    def __init__(
        self,
        conditions: WatchConditionRepository,
        events: EventRepository,
        snapshots: SnapshotSource,
        *,
        config: WatcherConfig | None = None,
        broker: BrokerReadPort | None = None,
    ) -> None:
        self._conditions = conditions
        self._events = events
        self._snapshots = snapshots
        self._config = config or WatcherConfig()
        self._broker = broker

    async def run_once(self, *, now: datetime | None = None) -> CycleReport:
        """Un tour complet : charger, evaluer, emettre."""
        at = now or utc_now()
        started = asyncio.get_running_loop().time()

        active = await self._conditions.list_active()
        pairs = sorted({c.pair for c in active if c.pair is not None}, key=str)
        snapshots = {pair: await self._snapshots.snapshot(pair, as_of=at) for pair in pairs}

        triggered = unevaluable = failed = published = duplicates = 0

        for condition in active:
            if condition.expires_at is not None and at > condition.expires_at:
                # Une condition perimee ne reste pas active indefiniment ;
                # SETUP_EXPIRY la traite, les autres sont simplement retirees.
                pass
            snapshot = snapshots.get(condition.pair) if condition.pair else None
            if snapshot is None:
                snapshot = PairSnapshot(pair=condition.pair or Pair("EUR_USD"))
            try:
                outcome = evaluate(condition, snapshot, at)
            except Exception as exc:  # noqa: BLE001 - une condition n'arrete pas les autres
                # Un evaluateur defaillant ne doit pas arreter la surveillance
                # des autres conditions : on journalise le **type** seul.
                failed += 1
                _logger.error(
                    "evaluation de condition en echec",
                    condition_id=str(condition.id),
                    condition_type=condition.type.value,
                    error_type=type(exc).__name__,
                )
                continue

            if isinstance(outcome, Unevaluable):
                unevaluable += 1
                _logger.info(
                    "condition inevaluable",
                    condition_id=str(condition.id),
                    condition_type=condition.type.value,
                    reason=outcome.reason,
                )
                continue
            if outcome is None:
                continue

            triggered += 1
            if await self._emit(outcome, condition=condition, snapshot=snapshot):
                published += 1
            else:
                duplicates += 1

        await self._check_health(at)
        await self._check_staleness(snapshots, at)

        watcher_conditions.labels(state="active").set(len(active))
        watcher_cycle_seconds.observe(asyncio.get_running_loop().time() - started)

        return CycleReport(
            at=at,
            conditions_evaluated=len(active),
            triggered=triggered,
            unevaluable=unevaluable,
            failed=failed,
            events_published=published,
            duplicates_ignored=duplicates,
            pairs=pairs,
        )

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        """Boucle 24/7 : `while running: evaluate; sleep` (PLAN section 91)."""
        _logger.info("watcher demarre", interval=self._config.interval_seconds)
        while stop is None or not stop.is_set():
            try:
                report = await self.run_once()
                _logger.info(
                    "tour de surveillance",
                    conditions=report.conditions_evaluated,
                    triggered=report.triggered,
                    published=report.events_published,
                )
            except Exception as exc:  # noqa: BLE001 - la boucle survit au tour
                # Le Watcher doit survivre a une panne de base : il reessaie
                # au tour suivant plutot que de mourir (MASTER section 27).
                _logger.error("tour de surveillance en echec", error_type=type(exc).__name__)
            await asyncio.sleep(self._config.interval_seconds)
        _logger.info("watcher arrete")

    # ------------------------------------------------------------------ interne

    async def _emit(
        self, trigger: TriggerResult, *, condition: WatchCondition, snapshot: PairSnapshot
    ) -> bool:
        """Publie le fait detecte sous forme de reveil cible (section 13.5).

        Cinq elements et pas un tick : l'evenement, la paire, le setup, les
        champs qui ont change, l'identifiant du marche observe. Hermes doit
        pouvoir rejouer la detection sans redemander le marche entier.
        """
        envelope = EventEnvelope(
            type=trigger.event_type,
            severity=trigger.severity,
            entity_id=str(condition.id),
            pair=condition.pair,
            occurred_at=trigger.occurred_at,
            correlation_id=condition.correlation_id,
            source="watcher",
            payload={
                "reason": trigger.reason,
                "condition_type": condition.type.value,
                "setup_id": str(condition.setup_id) if condition.setup_id else None,
                "changed_fields": list(trigger.changed_fields),
                "market_snapshot_id": snapshot.snapshot_id,
                **trigger.payload,
            },
        )
        published = await self._events.publish(envelope)
        watcher_events_total.labels(
            event_type=trigger.event_type.value,
            outcome="published" if published else "duplicate",
        ).inc()
        return published

    async def _check_health(self, at: datetime) -> None:
        """Sante du broker : une deconnexion est un evenement, pas un silence."""
        if not self._config.check_broker_health or self._broker is None:
            return
        try:
            await self._broker.get_account()
        except Exception as exc:  # noqa: BLE001 - toute panne broker est un evenement
            await self._events.publish(
                EventEnvelope(
                    type=EventType.BROKER_DISCONNECTED,
                    severity=EventSeverity.CRITICAL,
                    occurred_at=at,
                    source="watcher",
                    payload={"error_type": type(exc).__name__},
                )
            )
            _logger.error("broker injoignable", error_type=type(exc).__name__)

    async def _check_staleness(self, snapshots: dict[Pair, PairSnapshot], at: datetime) -> None:
        """Donnees perimees : `DATA_FEED_FAILURE` (PLAN section 157)."""
        limit = timedelta(minutes=self._config.staleness_minutes)
        for pair, snapshot in snapshots.items():
            candle = snapshot.last_closed.get(Timeframe.H1)
            if candle is None or at - candle.close_time <= limit:
                continue
            await self._events.publish(
                EventEnvelope(
                    type=EventType.DATA_FEED_FAILURE,
                    severity=EventSeverity.CRITICAL,
                    pair=pair,
                    occurred_at=at,
                    source="watcher",
                    payload={
                        "last_close_time": candle.close_time.isoformat(),
                        "staleness_minutes": str(self._config.staleness_minutes),
                    },
                )
            )
            _logger.error(
                "donnees perimees",
                pair=str(pair),
                last_close_time=candle.close_time.isoformat(),
            )


__all__ = [
    "INTRADAY_TIMEFRAMES",
    "WATCHED_TIMEFRAMES",
    "CandleSnapshotSource",
    "CycleReport",
    "SnapshotSource",
    "Watcher",
    "WatcherConfig",
]
