"""Obstacle Engine (PLAN section 42, strategie technique sections 6, 18, 24).

Fonction critique : elle alimente le Technical Agent et le Risk Engine.
Elle ne decide rien — aucun TRADE / WAIT / NO_TRADE n'en sort.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from domain.enums import Direction, Timeframe, ZoneStatus, ZoneType
from domain.models import Pair, Price, Zone, ZoneScore
from engines.zones import ZoneEngineConfig, find_obstacles

D = Decimal
PAIR = Pair("EUR_USD")
CONFIG = ZoneEngineConfig()
AT = datetime(2026, 1, 1, tzinfo=UTC)


def zone(
    low: str,
    high: str,
    *,
    score: int = 50,
    status: ZoneStatus = ZoneStatus.ACTIVE,
    timeframe: Timeframe = Timeframe.H4,
) -> Zone:
    return Zone(
        zone_id=uuid4(),
        pair=PAIR,
        timeframe=timeframe,
        type=ZoneType.RESISTANCE,
        lower_bound=Price(D(low)),
        upper_bound=Price(D(high)),
        status=status,
        score=ZoneScore(
            total=score,
            timeframe_weight=D(0),
            touch_count=D(0),
            reaction_amplitude=D(0),
            recency=D(0),
            confluence=D(0),
            role_flip=D(0),
        ),
        touch_count=2,
        reaction_count=1,
        level_count=1,
        first_seen_at=AT,
        confirmed_at=AT,
        algorithm_version="1.0.0",
    )


class TestDocumentedExample:
    """Strategie technique section 24, reproduite a l'identique.

    Entree 1.0800 / Stop 1.0750 / TP initial 1.0900
    Resistance Weekly 1.0845-1.0860
    -> le TP realiste avant la resistance fait tomber le ratio sous 1,5
    """

    def test_weekly_resistance_collapses_the_reward_risk(self) -> None:
        weekly = zone("1.0845", "1.0860", score=90, timeframe=Timeframe.W1)

        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [weekly],
            stop=Price(D("1.0750")),
            atr=D("0.0010"),
            config=CONFIG,
        )

        assert len(report.obstacles) == 1
        assert report.nearest is not None
        assert report.nearest.zone.zone_id == weekly.zone_id
        assert report.original_rr == D(2)
        assert report.suggested_target is not None
        # TP ramene juste sous la zone : 1.0845 - 0.1 x ATR = 1.08440
        assert report.suggested_target.value == D("1.08440")
        assert report.suggested_rr is not None
        assert report.suggested_rr < D("1.5")

    def test_report_contains_no_decision(self) -> None:
        """Le module ne produit ni TRADE, ni WAIT, ni NO_TRADE."""
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0845", "1.0860")],
            config=CONFIG,
        )

        dumped = report.model_dump_json()
        for verdict in ("TRADE", "WAIT", "NO_TRADE"):
            assert verdict not in dumped


class TestSelection:
    def test_zones_outside_the_path_are_ignored(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0700", "1.0750"), zone("1.0950", "1.0980")],
            config=CONFIG,
        )

        assert report.obstacles == []
        assert report.nearest is None
        assert report.suggested_target is None

    def test_broken_and_expired_zones_do_not_block(self) -> None:
        """Une zone cassee ou expiree ne bloque plus un objectif."""
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [
                zone("1.0840", "1.0850", status=ZoneStatus.BROKEN),
                zone("1.0860", "1.0870", status=ZoneStatus.EXPIRED),
                zone("1.0880", "1.0890", status=ZoneStatus.CANDIDATE),
            ],
            config=CONFIG,
        )

        assert report.obstacles == []

    def test_flipped_zones_still_block(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0840", "1.0850", status=ZoneStatus.FLIPPED)],
            config=CONFIG,
        )

        assert len(report.obstacles) == 1

    def test_zone_touching_the_boundary_does_not_block(self) -> None:
        """Bornes exclues : une zone qui affleure l'entree ne gene pas."""
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0850")),
            Price(D("1.0900")),
            [zone("1.0800", "1.0850")],
            config=CONFIG,
        )

        assert report.obstacles == []


class TestOrdering:
    def test_nearest_and_strongest_can_differ(self) -> None:
        near_weak = zone("1.0820", "1.0830", score=40)
        far_strong = zone("1.0870", "1.0880", score=95)

        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [far_strong, near_weak],
            atr=D("0.0010"),
            config=CONFIG,
        )

        assert report.nearest is not None
        assert report.strongest is not None
        assert report.nearest.zone.zone_id == near_weak.zone_id
        assert report.strongest.zone.zone_id == far_strong.zone_id
        assert [item.zone.zone_id for item in report.obstacles] == [
            near_weak.zone_id,
            far_strong.zone_id,
        ]

    def test_distance_is_measured_to_the_near_edge(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0820", "1.0830")],
            atr=D("0.0010"),
            config=CONFIG,
        )

        assert report.obstacles[0].distance == D("0.0020")
        assert report.obstacles[0].distance_atr == D(2)

    def test_distance_atr_is_none_without_atr(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0820", "1.0830")],
            config=CONFIG,
        )

        assert report.obstacles[0].distance_atr is None


class TestShortDirection:
    def test_near_edge_is_the_upper_bound(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.SHORT,
            Price(D("1.0900")),
            Price(D("1.0800")),
            [zone("1.0850", "1.0870")],
            stop=Price(D("1.0950")),
            atr=D("0.0010"),
            config=CONFIG,
        )

        assert report.obstacles[0].distance == D("0.0030")
        assert report.suggested_target is not None
        assert report.suggested_target.value == D("1.08710")
        assert report.original_rr == D(2)

    def test_suggested_target_is_above_entry_for_a_short(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.SHORT,
            Price(D("1.0900")),
            Price(D("1.0800")),
            [zone("1.0850", "1.0870")],
            config=CONFIG,
        )

        assert report.suggested_target is not None
        assert report.suggested_target.value < D("1.0900")


class TestNoRoomCases:
    def test_obstacle_flush_against_entry_yields_no_target(self) -> None:
        """L'obstacle colle a l'entree : aucun objectif realiste avant lui."""
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.08001", "1.0850")],
            stop=Price(D("1.0750")),
            atr=D("0.0010"),
            config=CONFIG,
        )

        assert report.nearest is not None
        assert report.suggested_target is None
        assert report.suggested_rr is None

    def test_reward_risk_absent_without_stop(self) -> None:
        report = find_obstacles(
            PAIR,
            Direction.LONG,
            Price(D("1.0800")),
            Price(D("1.0900")),
            [zone("1.0850", "1.0860")],
            config=CONFIG,
        )

        assert report.original_rr is None
        assert report.suggested_rr is None


class TestIncoherentScenarios:
    @pytest.mark.parametrize(
        ("direction", "entry", "target"),
        [
            (Direction.LONG, "1.0900", "1.0800"),
            (Direction.LONG, "1.0900", "1.0900"),
            (Direction.SHORT, "1.0800", "1.0900"),
            (Direction.SHORT, "1.0800", "1.0800"),
        ],
    )
    def test_target_on_the_wrong_side_is_refused(
        self, direction: Direction, entry: str, target: str
    ) -> None:
        with pytest.raises(ValueError, match="incoherent"):
            find_obstacles(PAIR, direction, Price(D(entry)), Price(D(target)), [], config=CONFIG)
