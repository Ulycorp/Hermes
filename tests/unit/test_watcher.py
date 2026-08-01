"""Watcher et evaluateurs (phase 9 — PLAN sections 90-91, MASTER section 44).

Critere de sortie de la phase : « Hermes peut dormir entre deux evenements ».
Cela suppose deux choses testees ici : le Watcher n'appelle jamais Hermes, et
une condition qui se declenche produit bien un evenement.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.watcher import (
    EVALUATORS,
    PairSnapshot,
    TriggerResult,
    Unevaluable,
    Watcher,
    WatcherConfig,
    evaluate,
)
from domain.enums import EventType, Timeframe, WatchConditionType
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import InMemoryWatchConditionRepository
from tests.fixtures.watcher import (
    NOW,
    PAIR,
    StaleSnapshotSource,
    StubSnapshotSource,
    make_candle,
    make_condition,
    make_snapshot,
)

D = Decimal


class TestEvaluatorCoverage:
    def test_every_condition_type_has_an_evaluator(self) -> None:
        """Un type sans evaluateur serait une condition qui dort pour toujours."""
        assert set(EVALUATORS) == set(WatchConditionType)


class TestPriceInZone:
    async def test_a_candle_touching_the_zone_triggers(self) -> None:
        condition = make_condition(
            WatchConditionType.PRICE_IN_ZONE, payload={"lower": "1.0800", "upper": "1.0830"}
        )

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, TriggerResult)
        assert result.event_type is EventType.PRICE_ZONE_ENTERED

    async def test_a_candle_entirely_outside_does_not_trigger(self) -> None:
        condition = make_condition(
            WatchConditionType.PRICE_IN_ZONE, payload={"lower": "1.1000", "upper": "1.1050"}
        )

        assert evaluate(condition, make_snapshot(), NOW) is None

    async def test_missing_bounds_are_unevaluable_not_silent(self) -> None:
        condition = make_condition(WatchConditionType.PRICE_IN_ZONE, payload={})

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, Unevaluable)

    async def test_without_a_candle_the_condition_is_unevaluable(self) -> None:
        """Pas de donnee n'est pas « rien ne s'est produit » (SYSTEM-007)."""
        condition = make_condition(
            WatchConditionType.PRICE_IN_ZONE, payload={"lower": "1.08", "upper": "1.09"}
        )

        result = evaluate(condition, PairSnapshot(pair=PAIR), NOW)

        assert isinstance(result, Unevaluable)


class TestPriceBreaksLevel:
    async def test_a_break_is_judged_on_the_close(self) -> None:
        """TECH-011 : une meche qui traverse et revient est une reaction."""
        # High 1.0850 traverse le niveau 1.0840, mais la cloture 1.0820 non.
        condition = make_condition(
            WatchConditionType.PRICE_BREAKS_LEVEL,
            payload={"level": "1.0840", "direction": "ABOVE"},
        )

        assert evaluate(condition, make_snapshot(), NOW) is None

    async def test_a_close_beyond_the_level_triggers(self) -> None:
        condition = make_condition(
            WatchConditionType.PRICE_BREAKS_LEVEL,
            payload={"level": "1.0810", "direction": "ABOVE"},
        )

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, TriggerResult)
        assert result.event_type is EventType.ZONE_BROKEN

    async def test_the_below_direction_mirrors(self) -> None:
        condition = make_condition(
            WatchConditionType.PRICE_BREAKS_LEVEL,
            payload={"level": "1.0830", "direction": "BELOW"},
        )

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, TriggerResult)

    async def test_an_invalid_direction_is_unevaluable(self) -> None:
        condition = make_condition(
            WatchConditionType.PRICE_BREAKS_LEVEL,
            payload={"level": "1.0810", "direction": "SIDEWAYS"},
        )

        assert isinstance(evaluate(condition, make_snapshot(), NOW), Unevaluable)


class TestCandleClose:
    async def test_a_new_close_triggers_the_matching_event(self) -> None:
        condition = make_condition(
            WatchConditionType.CANDLE_CLOSE,
            payload={"timeframe": "H4"},
            last_evaluated_at=NOW - timedelta(hours=8),
        )
        snapshot = make_snapshot(
            candles={Timeframe.H4: make_candle(timeframe=Timeframe.H4, close_time=NOW)}
        )

        result = evaluate(condition, snapshot, NOW)

        assert isinstance(result, TriggerResult)
        assert result.event_type is EventType.CANDLE_H4_CLOSED

    async def test_the_same_candle_does_not_retrigger(self) -> None:
        """Sans borne, la condition se redeclencherait a chaque tour."""
        condition = make_condition(
            WatchConditionType.CANDLE_CLOSE,
            payload={"timeframe": "H1"},
            last_evaluated_at=NOW,
        )

        assert evaluate(condition, make_snapshot(), NOW) is None

    async def test_an_unsupported_timeframe_is_unevaluable(self) -> None:
        condition = make_condition(WatchConditionType.CANDLE_CLOSE, payload={"timeframe": "W1"})

        assert isinstance(evaluate(condition, make_snapshot(), NOW), Unevaluable)


class TestOtherConditions:
    async def test_setup_expiry_triggers_after_the_deadline(self) -> None:
        condition = make_condition(
            WatchConditionType.SETUP_EXPIRY, expires_at=NOW - timedelta(minutes=1)
        )

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, TriggerResult)
        assert result.event_type is EventType.SETUP_EXPIRED

    async def test_setup_expiry_stays_quiet_before_the_deadline(self) -> None:
        condition = make_condition(
            WatchConditionType.SETUP_EXPIRY, expires_at=NOW + timedelta(hours=1)
        )

        assert evaluate(condition, make_snapshot(), NOW) is None

    async def test_volatility_above_the_threshold_triggers(self) -> None:
        condition = make_condition(
            WatchConditionType.VOLATILITY_THRESHOLD, payload={"max_percentile": "0.90"}
        )

        result = evaluate(condition, make_snapshot(atr_percentile=D("0.97")), NOW)

        assert isinstance(result, TriggerResult)
        assert result.event_type is EventType.VOLATILITY_SPIKE

    async def test_spread_without_a_source_is_unevaluable(self) -> None:
        """P6-004 : sans flux bid/ask, on ne conclut pas a un spread normal."""
        condition = make_condition(
            WatchConditionType.SPREAD_THRESHOLD, payload={"max_spread": "0.0003"}
        )

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, Unevaluable)
        assert "P6-004" in result.reason

    async def test_macro_without_a_calendar_is_unevaluable(self) -> None:
        """P6-005 : rendre None ferait croire qu'aucun evenement n'approche."""
        condition = make_condition(WatchConditionType.MACRO_EVENT)

        result = evaluate(condition, make_snapshot(), NOW)

        assert isinstance(result, Unevaluable)
        assert "P6-005" in result.reason


class TestWatcherLoop:
    async def test_a_triggered_condition_publishes_an_event(self) -> None:
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_IN_ZONE,
                payload={"lower": "1.0800", "upper": "1.0830"},
            )
        )
        source = StubSnapshotSource({PAIR: make_snapshot()})
        watcher = Watcher(conditions, events, source)

        report = await watcher.run_once(now=NOW)

        assert report.triggered == 1
        assert report.events_published == 1
        assert len(events.of_type(EventType.PRICE_ZONE_ENTERED)) == 1

    async def test_the_same_fact_twice_is_deduplicated(self) -> None:
        """PLAN section 89 : la cle de deduplication tranche."""
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_IN_ZONE,
                payload={"lower": "1.0800", "upper": "1.0830"},
            )
        )
        watcher = Watcher(conditions, events, StubSnapshotSource({PAIR: make_snapshot()}))

        first = await watcher.run_once(now=NOW)
        second = await watcher.run_once(now=NOW)

        assert first.events_published == 1
        assert second.events_published == 0
        assert second.duplicates_ignored == 1
        assert len(events) == 1

    async def test_an_unevaluable_condition_is_counted_separately(self) -> None:
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(WatchConditionType.SPREAD_THRESHOLD, payload={"max_spread": "0.0003"})
        )
        watcher = Watcher(conditions, events, StubSnapshotSource({PAIR: make_snapshot()}))

        report = await watcher.run_once(now=NOW)

        assert report.unevaluable == 1
        assert report.triggered == 0
        assert len(events) == 0

    async def test_a_failing_evaluator_does_not_stop_the_others(self, monkeypatch) -> None:
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(make_condition(WatchConditionType.SETUP_EXPIRY, expires_at=NOW))
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_IN_ZONE,
                payload={"lower": "1.0800", "upper": "1.0830"},
            )
        )

        def explode(condition, snapshot, now):
            raise RuntimeError("evaluateur casse")

        monkeypatch.setitem(EVALUATORS, WatchConditionType.SETUP_EXPIRY, explode)
        watcher = Watcher(conditions, events, StubSnapshotSource({PAIR: make_snapshot()}))

        report = await watcher.run_once(now=NOW)

        assert report.failed == 1
        assert report.triggered == 1  # l'autre condition a bien ete evaluee

    async def test_stale_data_produces_a_feed_failure(self) -> None:
        """PLAN section 157 : une donnee perimee est un evenement."""
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_IN_ZONE, payload={"lower": "1.0", "upper": "1.1"}
            )
        )
        watcher = Watcher(conditions, events, StaleSnapshotSource())

        await watcher.run_once(now=NOW)

        assert len(events.of_type(EventType.DATA_FEED_FAILURE)) == 1

    async def test_a_disconnected_broker_produces_an_event(self) -> None:
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()

        class DeadBroker:
            name = "mock"

            @property
            def environment(self):
                from domain.enums import BrokerEnvironment

                return BrokerEnvironment.DEMO

            async def get_account(self):
                raise ConnectionError("injoignable")

            async def get_positions(self):
                return []

            async def get_orders(self):
                return []

        watcher = Watcher(
            conditions,
            events,
            StubSnapshotSource(),
            broker=DeadBroker(),  # type: ignore[arg-type]
        )

        await watcher.run_once(now=NOW)

        assert len(events.of_type(EventType.BROKER_DISCONNECTED)) == 1

    async def test_the_watcher_never_calls_hermes(self) -> None:
        """PLAN section 91, litteralement : « ne jamais appeler Hermes ici »."""
        import inspect

        from apps.watcher import watcher as module

        source = inspect.getsource(module)

        assert "AnalysisCycle" not in source
        assert "HermesInvoker" not in source
        assert "invoke(" not in source


class TestWatcherConfig:
    def test_the_interval_must_be_positive(self) -> None:
        with pytest.raises(ValueError):  # noqa: PT011 - ValidationError
            WatcherConfig(interval_seconds=0)

    def test_watched_timeframes_default_to_the_event_carrying_ones(self) -> None:
        from apps.watcher import CANDLE_EVENTS

        assert set(WatcherConfig().timeframes) == set(CANDLE_EVENTS)
