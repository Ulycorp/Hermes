"""Monitoring des positions ouvertes (PLAN sections 94-96, plan section 14).

    « A chaque update broker : price, PnL, stop distance, target distance.
      Persist snapshots a frequence raisonnable. » (PLAN section 94)
    « Hermes n'est pas reveille pour chaque tick. » (PLAN section 95)

Ce service est **sans LLM** (invariant 3), comme le Watcher : il mesure,
persiste, et n'interprete rien.

**Changement de doctrine assume : le moniteur emet desormais un evenement, et
un seul.** Jusqu'ici il n'en emettait aucun, parce que le seul candidat
plausible — « le prix approche du stop » — ne figure ni dans les declencheurs
de reanalyse de PLAN section 95, ni dans le catalogue d'evenements de MASTER
section 14. Ce refus tient toujours : `STOP_APPROACHING` n'existe pas et ne
doit pas exister, sur un stop deja pose chez le broker qui se declenchera
seul.

`TIME_STOP_REVIEW_DUE`, lui, **est** au catalogue (plan section 13.1), et la
question qu'il pose — « le trade a-t-il encore une raison d'exister dans sa
fenetre ? » (section 14.2) — n'a aucune reponse deterministe : c'est une
question de these, donc une question pour Hermes. Le moniteur est le seul
composant qui connaisse l'instant d'ouverture de chaque position, donc son
echeance ; l'emettre ailleurs obligerait a dupliquer ce suivi. Il emet le
fait, il ne le tranche pas : la reponse par defaut (`CLOSE`) et la fermeture
appartiennent au Flat Manager et au Risk Engine.

La distinction avec le Watcher reste nette : le Watcher surveille des
**conditions declarees** par une decision `WAIT` ; le moniteur suit des
**positions ouvertes**, qui existent que quelqu'un les surveille ou non. Un
trade en cours ne depend donc jamais de l'existence d'une WatchCondition.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import EventSeverity, EventType, PositionState, Timeframe
from domain.models import (
    EventEnvelope,
    Pair,
    Position,
    PositionExcursion,
    PositionHealth,
    PositionSnapshot,
    Price,
    TimeStopPolicy,
)
from engines.calendar import TradingCalendarService
from engines.portfolio.excursion import (
    proximity,
    r_multiple,
    unrealized_pnl,
    update_excursion,
)
from infrastructure.events import EventRepository
from infrastructure.logging import get_logger
from infrastructure.metrics import position_r_multiple, positions_open
from infrastructure.monitoring import SnapshotRepository
from mcp.common.ports import CandleReadPort, PositionReadPort

_logger = get_logger("position-monitor")


class MonitorConfig(BaseModel):
    """Reglages du moniteur. Aucun ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    interval_seconds: float = Field(default=60.0, gt=0)
    #: Timeframe servant de prix de reference (derniere cloture).
    mark_timeframe: Timeframe = Timeframe.H1
    #: Persistance d'un instantane a chaque tour. Desactivable pour limiter
    #: le volume sur un run long.
    persist_snapshots: bool = True


class MonitorReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    positions: int = 0
    snapshots_written: int = 0
    events_published: int = 0
    unpriced: list[str] = Field(default_factory=list)
    health: list[PositionHealth] = Field(default_factory=list)
    #: Echeance attachee a chaque position suivie (plan section 14.1).
    time_stops: list[TimeStopPolicy] = Field(default_factory=list)
    #: Positions sans `opened_at` : leur fenetre n'est pas mesurable.
    undated: list[str] = Field(default_factory=list)


class ExcursionStore(Protocol):
    """Conserve les excursions accumulees, par position."""

    async def get(self, position_id: str) -> PositionExcursion: ...

    async def save(self, position_id: str, excursion: PositionExcursion) -> None: ...


class InMemoryExcursionStore:
    """Accumulateur en memoire ; la version persistee vit dans `positions`."""

    def __init__(self) -> None:
        self._data: dict[str, PositionExcursion] = {}

    async def get(self, position_id: str) -> PositionExcursion:
        return self._data.get(position_id, PositionExcursion())

    async def save(self, position_id: str, excursion: PositionExcursion) -> None:
        self._data[position_id] = excursion


def time_stop_policy(
    position: Position, *, calendar: TradingCalendarService
) -> TimeStopPolicy | None:
    """Echeance effective d'une position ouverte (plan section 14.1).

        `min(ouverture + duree max, fin de la session du setup, flat)`

    Rend `None` si la position n'a pas d'instant d'ouverture : sans lui, ni la
    session du setup ni la duree de detention ne sont calculables, et poser
    une echeance a partir de l'heure courante ferait glisser la fenetre a
    chaque tour. L'absence remonte au rapport, elle ne se comble pas.

    Les trois bornes viennent du calendrier et de lui seul : aucune heure de
    Paris n'est recalculee ici.
    """
    opened_at = position.opened_at
    if opened_at is None:
        return None
    trading_date = calendar.trading_day_id(opened_at)
    return TimeStopPolicy(
        position_id=position.id,
        opened_at=opened_at,
        setup_session=calendar.current_session(opened_at),
        session_end_at=calendar.session_end(opened_at),
        max_holding_deadline=opened_at + timedelta(hours=calendar.config.max_holding_hours),
        mandatory_flat_deadline=calendar.flat_deadline(trading_date),
    )


class PositionMonitor:
    """Suit les positions ouvertes ; ne decide jamais."""

    def __init__(
        self,
        positions: PositionReadPort,
        candles: CandleReadPort,
        events: EventRepository,
        *,
        snapshots: SnapshotRepository | None = None,
        excursions: ExcursionStore | None = None,
        config: MonitorConfig | None = None,
        calendar: TradingCalendarService | None = None,
    ) -> None:
        self._positions = positions
        self._candles = candles
        self._events = events
        self._snapshots = snapshots
        self._excursions = excursions or InMemoryExcursionStore()
        self._config = config or MonitorConfig()
        self._calendar = calendar or TradingCalendarService()

    async def run_once(self, *, now: datetime | None = None) -> MonitorReport:
        at = now or utc_now()
        open_positions = [
            position
            for position in await self._positions.list_positions(include_closed=False)
            if position.state is PositionState.OPEN
        ]
        positions_open.set(len(open_positions))

        written = published = 0
        unpriced: list[str] = []
        undated: list[str] = []
        health_reports: list[PositionHealth] = []
        policies: list[TimeStopPolicy] = []

        for position in open_positions:
            # L'echeance se calcule avant toute mesure de prix : une position
            # doit sortir de sa fenetre meme si le flux de cotations est mort.
            policy = time_stop_policy(position, calendar=self._calendar)
            if policy is None:
                undated.append(str(position.id))
            else:
                policies.append(policy)
                published += int(await self._review_time_stop(position, policy, at=at))

            mark = await self._mark(position.pair, at=at)
            if mark is None or position.filled_entry is None:
                # Sans prix ni entree, rien n'est mesurable : on le declare
                # plutot que de produire un instantane invente.
                unpriced.append(str(position.id))
                continue

            price, mark_time = mark
            health = await self._assess(position, price, mark_time, at=at)
            health_reports.append(health)

            if self._config.persist_snapshots and self._snapshots is not None:
                await self._snapshots.insert(health.snapshot)
                written += 1

            if health.warnings:
                _logger.warning(
                    "position sans protection complete",
                    position_id=str(position.id),
                    warnings=health.warnings,
                )

        return MonitorReport(
            at=at,
            positions=len(open_positions),
            snapshots_written=written,
            events_published=published,
            unpriced=unpriced,
            health=health_reports,
            time_stops=policies,
            undated=undated,
        )

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        _logger.info("moniteur de positions demarre", interval=self._config.interval_seconds)
        while stop is None or not stop.is_set():
            try:
                report = await self.run_once()
                if report.positions:
                    _logger.info(
                        "positions suivies",
                        positions=report.positions,
                        snapshots=report.snapshots_written,
                    )
            except Exception as exc:  # noqa: BLE001 - la boucle survit au tour
                _logger.error("tour de monitoring en echec", error_type=type(exc).__name__)
            await asyncio.sleep(self._config.interval_seconds)
        _logger.info("moniteur de positions arrete")

    # ------------------------------------------------------------------ interne

    async def _review_time_stop(
        self, position: Position, policy: TimeStopPolicy, *, at: datetime
    ) -> bool:
        """Emet `TIME_STOP_REVIEW_DUE` a l'echeance (plan section 14.2).

        L'evenement est date de l'**echeance**, jamais de l'instant du tour :
        la cle de deduplication devient stable, donc une position ne provoque
        qu'une revue par echeance, quel que soit le nombre de tours ou de
        redemarrages qui suivent.

        Le moniteur ne repond pas a la question posee et ne ferme rien : la
        reponse par defaut (`CLOSE`) et son execution appartiennent au Risk
        Engine et au Flat Manager.
        """
        if not policy.is_expired(at):
            return False
        deadline = policy.effective_deadline
        published = await self._events.publish(
            EventEnvelope(
                type=EventType.TIME_STOP_REVIEW_DUE,
                severity=EventSeverity.WARNING,
                entity_id=str(position.id),
                pair=position.pair,
                occurred_at=deadline,
                correlation_id=position.correlation_id,
                source="position-monitor",
                payload={
                    "position_id": str(position.id),
                    "setup_session": policy.setup_session.value,
                    "opened_at": policy.opened_at.isoformat(),
                    "effective_deadline": deadline.isoformat(),
                    "session_end_at": policy.session_end_at.isoformat(),
                    "max_holding_deadline": policy.max_holding_deadline.isoformat(),
                    "mandatory_flat_deadline": policy.mandatory_flat_deadline.isoformat(),
                },
            )
        )
        if published:
            _logger.info(
                "revue de time stop due",
                position_id=str(position.id),
                effective_deadline=deadline.isoformat(),
            )
        return published

    async def _mark(self, pair: Pair, *, at: datetime) -> tuple[Price, datetime] | None:
        candles = await self._candles.fetch_latest(
            pair, self._config.mark_timeframe, as_of=at, limit=1
        )
        if not candles:
            return None
        last = candles[-1]
        return (last.close, last.close_time)

    async def _assess(
        self, position: Position, mark: Price, mark_time: datetime, *, at: datetime
    ) -> PositionHealth:
        entry = position.filled_entry
        assert entry is not None  # noqa: S101 - garanti par l'appelant

        key = str(position.id)
        excursion = update_excursion(
            await self._excursions.get(key),
            entry=entry,
            mark=mark,
            stop=position.stop,
            direction=position.direction,
            at=mark_time,
        )
        await self._excursions.save(key, excursion)

        pnl = unrealized_pnl(entry, mark, position.quantity, position.direction)
        snapshot = PositionSnapshot(
            source="position-monitor",
            position_id=key,
            pair=position.pair,
            direction=position.direction,
            at=at,
            mark=mark,
            mark_time=mark_time,
            entry=entry,
            stop=position.stop,
            target=position.target,
            quantity=position.quantity,
            unrealized_pnl=pnl,
            pnl_currency=position.pair.quote,
            stop_distance=(
                abs(mark.value - position.stop.value) if position.stop is not None else None
            ),
            target_distance=(
                abs(position.target.value - mark.value) if position.target is not None else None
            ),
            r_multiple=r_multiple(entry, mark, position.stop, position.direction),
            correlation_id=position.correlation_id,
        )
        if snapshot.r_multiple is not None:
            position_r_multiple.labels(pair=str(position.pair)).set(float(snapshot.r_multiple))

        warnings: list[str] = []
        if position.stop is None:
            warnings.append("POSITION_WITHOUT_STOP")
        if position.target is None:
            warnings.append("POSITION_WITHOUT_TARGET")

        return PositionHealth(
            position_id=key,
            pair=position.pair,
            snapshot=snapshot,
            excursion=excursion,
            stop_proximity=proximity(entry, mark, position.stop),
            target_proximity=proximity(entry, mark, position.target),
            warnings=warnings,
        )


__all__ = [
    "ExcursionStore",
    "InMemoryExcursionStore",
    "MonitorConfig",
    "MonitorReport",
    "PositionMonitor",
    "time_stop_policy",
]
