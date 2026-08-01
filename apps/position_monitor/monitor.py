"""Monitoring des positions ouvertes (PLAN sections 94-96, MASTER section 45).

    « A chaque update broker : price, PnL, stop distance, target distance.
      Persist snapshots a frequence raisonnable. » (PLAN section 94)
    « Hermes n'est pas reveille pour chaque tick. » (PLAN section 95)

Ce service est **sans LLM** (invariant 3), comme le Watcher : il mesure et
persiste, il n'emet aucun evenement et ne decide rien.

Ce dernier point est delibere. Les declencheurs de reanalyse sont enumeres
par PLAN section 95 — invalidation fondamentale, macro majeure, zone cassee,
volatilite anormale, declencheur de strategie — et ils viennent tous du
Watcher ou du calendrier. « Le prix approche du stop » n'y figure pas, et le
catalogue d'evenements de MASTER section 14 est ferme : inventer un
`STOP_APPROACHING` pour reveiller Hermes ajouterait un declencheur que la
strategie n'a pas demande, sur un stop qui est deja chez le broker et se
declenchera seul.

La distinction avec le Watcher est nette : le Watcher surveille des
**conditions declarees** par une decision `WAIT` ; le moniteur suit des
**positions ouvertes**, qui existent que quelqu'un les surveille ou non. Un
trade en cours ne depend donc jamais de l'existence d'une WatchCondition.
"""

import asyncio
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import PositionState, Timeframe
from domain.models import (
    Pair,
    Position,
    PositionExcursion,
    PositionHealth,
    PositionSnapshot,
    Price,
)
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
    #: Fraction du trajet vers le stop au-dela de laquelle un evenement
    #: d'information est emis. Purement indicatif : le stop reste chez le
    #: broker et se declenchera seul.
    stop_alert_proximity: Decimal = Field(default=Decimal("0.80"), gt=0, le=1)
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
    ) -> None:
        self._positions = positions
        self._candles = candles
        self._events = events
        self._snapshots = snapshots
        self._excursions = excursions or InMemoryExcursionStore()
        self._config = config or MonitorConfig()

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
        health_reports: list[PositionHealth] = []

        for position in open_positions:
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
]
