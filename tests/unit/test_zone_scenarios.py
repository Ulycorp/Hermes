"""Les quatre scenarios imposes par PLAN section 44.

    weekly resistance blocks daily target
    support flip after breakout
    multiple H1 zones inside one Daily zone
    broken zone

Plus le critere de sortie de la phase (MASTER section 38) : zones
reproductibles.
"""

from datetime import UTC, datetime
from decimal import Decimal

from domain.enums import Direction, Timeframe, ZoneStatus
from domain.models import Pair, Price
from engines.zones import ZoneEngineConfig, build_zone_map, find_obstacles
from tests.fixtures.zones import (
    broken_zone,
    daily_range_containing_h1,
    daily_uptrend_below_resistance,
    nested_h1_zones,
    support_flip_after_breakout,
    weekly_resistance,
)

D = Decimal
PAIR = Pair("EUR_USD")
CONFIG = ZoneEngineConfig()
FAR_FUTURE = datetime(2030, 1, 1, tzinfo=UTC)


class TestWeeklyResistanceBlocksDailyTarget:
    """Scenario 1 — la hierarchie Weekly > Daily prime (strategie §5 et §6)."""

    def test_weekly_zone_sits_where_price_kept_failing(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.W1: weekly_resistance()}, config=CONFIG
        )

        zones = zone_map.timeframes[Timeframe.W1].zones
        blocking = [zone for zone in zones if zone.contains(D("1.0850"))]
        assert blocking, "aucune zone Weekly autour du niveau refuse a repetition"
        assert blocking[0].status is ZoneStatus.ACTIVE

    def _report(self):  # type: ignore[no-untyped-def]
        """Entree en zone degagee, objectif place au-dela de la resistance W1."""
        zone_map = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {
                Timeframe.W1: weekly_resistance(),
                Timeframe.D1: daily_uptrend_below_resistance(),
            },
            config=CONFIG,
        )
        return zone_map, find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0760")),
            Price(D("1.0900")),
            zone_map.all_zones(),
            stop=Price(D("1.0730")),
            atr=zone_map.timeframes[Timeframe.W1].atr,
            config=CONFIG,
        )

    def test_weekly_zone_is_on_the_path(self) -> None:
        _, report = self._report()

        weekly = [item for item in report.obstacles if item.zone.timeframe is Timeframe.W1]
        assert weekly, "la resistance Weekly doit apparaitre sur le trajet"

    def test_weekly_zone_is_the_strongest_obstacle(self) -> None:
        """Hierarchie Weekly > Daily (strategie technique section 5)."""
        _, report = self._report()

        assert report.strongest is not None
        assert report.strongest.zone.timeframe is Timeframe.W1

    def test_realistic_target_collapses_the_reward_risk(self) -> None:
        """Strategie technique section 24 : le R/R ramene devient insuffisant."""
        _, report = self._report()

        assert report.original_rr is not None
        assert report.original_rr > D("1.5")
        assert report.suggested_target is not None
        assert report.suggested_target.value < D("1.0900")
        assert report.suggested_rr is not None
        assert report.suggested_rr < D("1.5")


class TestSupportFlipAfterBreakout:
    """Scenario 2 — ancienne resistance devenue support (strategie §14.3)."""

    def test_zone_is_flipped(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: support_flip_after_breakout()}, config=CONFIG
        )

        zones = zone_map.timeframes[Timeframe.H1].zones
        flipped = [zone for zone in zones if zone.status is ZoneStatus.FLIPPED]
        assert len(flipped) == 1
        assert flipped[0].contains(D("1.1000"))
        assert flipped[0].role_flipped is True
        assert flipped[0].broken_at is not None
        assert flipped[0].flipped_at is not None
        assert flipped[0].flipped_at > flipped[0].broken_at

    def test_flipped_zone_still_counts_as_an_obstacle(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: support_flip_after_breakout()}, config=CONFIG
        )
        flipped = next(
            zone
            for zone in zone_map.timeframes[Timeframe.H1].zones
            if zone.status is ZoneStatus.FLIPPED
        )

        report = find_obstacles(
            PAIR,
            Direction.SHORT,
            Price(D("1.1100")),
            Price(D("1.0900")),
            [flipped],
            config=CONFIG,
        )

        assert len(report.obstacles) == 1

    def test_role_flip_raises_the_score(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: support_flip_after_breakout()}, config=CONFIG
        )
        flipped = next(
            zone
            for zone in zone_map.timeframes[Timeframe.H1].zones
            if zone.status is ZoneStatus.FLIPPED
        )

        assert flipped.score.role_flip == D(1)


class TestBrokenZone:
    """Scenario 3 — invalidation d'une zone (MASTER section 38)."""

    def test_support_broken_without_retest_is_broken(self) -> None:
        zone_map = build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: broken_zone()}, config=CONFIG)

        zones = zone_map.timeframes[Timeframe.H1].zones
        around_support = [zone for zone in zones if zone.contains(D("1.0800"))]
        assert around_support
        assert around_support[0].status is ZoneStatus.BROKEN
        assert around_support[0].broken_at is not None
        assert around_support[0].flipped_at is None

    def test_broken_zone_no_longer_blocks_a_target(self) -> None:
        zone_map = build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: broken_zone()}, config=CONFIG)
        broken = next(
            zone
            for zone in zone_map.timeframes[Timeframe.H1].zones
            if zone.status is ZoneStatus.BROKEN and zone.contains(D("1.0800"))
        )

        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0700")),
            Price(D("1.0900")),
            [broken],
            config=CONFIG,
        )

        assert report.obstacles == []


class TestNestedH1ZonesInsideDailyZone:
    """Scenario 4 — confluence sans fusion (PLAN section 41)."""

    def test_several_h1_zones_fall_inside_one_daily_zone(self) -> None:
        zone_map = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {
                Timeframe.D1: daily_range_containing_h1(),
                Timeframe.H1: nested_h1_zones(),
            },
            config=CONFIG,
        )

        daily_zones = zone_map.timeframes[Timeframe.D1].zones
        h1_zones = zone_map.timeframes[Timeframe.H1].zones

        containers = [
            daily
            for daily in daily_zones
            if sum(1 for h1 in h1_zones if daily.overlap_with(h1) > 0) >= 3
        ]
        assert containers, "aucune zone Daily n'englobe au moins trois zones H1"

    def test_zones_are_linked_not_merged(self) -> None:
        zone_map = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {
                Timeframe.D1: daily_range_containing_h1(),
                Timeframe.H1: nested_h1_zones(),
            },
            config=CONFIG,
        )

        h1_zones = zone_map.timeframes[Timeframe.H1].zones
        linked = [zone for zone in h1_zones if zone.confluence]
        assert len(linked) >= 3
        # Les zones H1 restent distinctes : aucune fusion physique.
        assert len({zone.zone_id for zone in h1_zones}) == len(h1_zones)
        for zone in linked:
            assert any(link.timeframe is Timeframe.D1 for link in zone.confluence)

    def test_confluence_is_bidirectional(self) -> None:
        zone_map = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {
                Timeframe.D1: daily_range_containing_h1(),
                Timeframe.H1: nested_h1_zones(),
            },
            config=CONFIG,
        )

        daily_with_links = [
            zone for zone in zone_map.timeframes[Timeframe.D1].zones if zone.confluence
        ]
        assert daily_with_links
        assert all(
            link.timeframe is Timeframe.H1 for zone in daily_with_links for link in zone.confluence
        )

    def test_confluence_raises_the_h1_score(self) -> None:
        with_daily = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {
                Timeframe.D1: daily_range_containing_h1(),
                Timeframe.H1: nested_h1_zones(),
            },
            config=CONFIG,
        )
        alone = build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=CONFIG)

        linked = {
            zone.zone_id: zone
            for zone in with_daily.timeframes[Timeframe.H1].zones
            if zone.confluence
        }
        isolated = {zone.zone_id: zone for zone in alone.timeframes[Timeframe.H1].zones}

        compared = [
            (linked[zone_id], isolated[zone_id]) for zone_id in linked if zone_id in isolated
        ]
        assert compared
        assert all(pair[0].score.total > pair[1].score.total for pair in compared)
