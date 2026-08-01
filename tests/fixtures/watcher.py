"""Fixtures des tests Watcher / Event Bus (phase 9)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from apps.watcher import PairSnapshot
from domain.enums import EventType, Timeframe, WatchConditionType
from domain.models import Candle, EventEnvelope, Pair, Price, WatchCondition

D = Decimal
NOW = datetime(2026, 8, 3, 13, 0, tzinfo=UTC)
PAIR = Pair("EUR_USD")


def make_candle(
    *,
    pair: Pair = PAIR,
    timeframe: Timeframe = Timeframe.H1,
    close_time: datetime = NOW,
    open_: str = "1.0800",
    high: str = "1.0850",
    low: str = "1.0790",
    close: str = "1.0820",
) -> Candle:
    return Candle(
        source="test",
        pair=pair,
        timeframe=timeframe,
        open_time=close_time - timeframe.duration,
        close_time=close_time,
        open=Price(D(open_)),
        high=Price(D(high)),
        low=Price(D(low)),
        close=Price(D(close)),
        is_closed=True,
    )


def make_snapshot(
    *,
    pair: Pair = PAIR,
    candles: dict[Timeframe, Candle] | None = None,
    atr_percentile: Decimal | None = None,
    spread: Decimal | None = None,
) -> PairSnapshot:
    return PairSnapshot(
        pair=pair,
        last_closed=candles if candles is not None else {Timeframe.H1: make_candle()},
        atr_percentile=atr_percentile,
        spread=spread,
    )


def make_condition(
    condition_type: WatchConditionType,
    *,
    pair: Pair | None = PAIR,
    payload: dict[str, str | float | bool | None] | None = None,
    expires_at: datetime | None = None,
    last_evaluated_at: datetime | None = None,
    setup_id: object = None,
) -> WatchCondition:
    return WatchCondition(
        source="test",
        setup_id=setup_id or uuid4(),  # type: ignore[arg-type]
        type=condition_type,
        pair=pair,
        condition_payload=payload or {},
        expires_at=expires_at,
        last_evaluated_at=last_evaluated_at,
    )


def make_event(
    event_type: EventType,
    *,
    pair: Pair | None = PAIR,
    occurred_at: datetime = NOW,
    entity_id: str | None = None,
    payload: dict[str, object] | None = None,
) -> EventEnvelope:
    return EventEnvelope(
        type=event_type,
        pair=pair,
        entity_id=entity_id,
        occurred_at=occurred_at,
        source="test",
        payload=payload or {},  # type: ignore[arg-type]
    )


class StubSnapshotSource:
    """Source d'instantanes programmee, pour tester le Watcher sans base."""

    def __init__(self, snapshots: dict[Pair, PairSnapshot] | None = None) -> None:
        self._snapshots = snapshots or {}
        self.requested: list[Pair] = []

    def set(self, pair: Pair, snapshot: PairSnapshot) -> None:
        self._snapshots[pair] = snapshot

    async def snapshot(self, pair: Pair, *, as_of: datetime) -> PairSnapshot:
        self.requested.append(pair)
        return self._snapshots.get(pair, PairSnapshot(pair=pair))


class StaleSnapshotSource(StubSnapshotSource):
    """Instantane dont la derniere bougie est volontairement perimee."""

    async def snapshot(self, pair: Pair, *, as_of: datetime) -> PairSnapshot:
        self.requested.append(pair)
        old = make_candle(pair=pair, close_time=as_of - timedelta(days=2))
        return PairSnapshot(pair=pair, last_closed={Timeframe.H1: old})
