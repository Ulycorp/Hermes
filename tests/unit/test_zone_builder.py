"""Bornes, interactions et cycle de vie d'une zone (PLAN sections 36 et 39)."""

from decimal import Decimal

import pytest

from domain.enums import LevelOrigin, Timeframe, ZoneStatus, ZoneType
from domain.models import CandidateLevel, Pair, Price
from engines.zones.builder import build_zone, resolve_status, scan_interactions, zone_identifier
from engines.zones.config import LifecycleConfig, ZoneEngineConfig
from tests.fixtures.candles import START
from tests.fixtures.zones import bars

D = Decimal
PAIR = Pair("EUR_USD")
CONFIG = ZoneEngineConfig()
ATR = D("0.0010")


def level(price: str, *, index: int = 0) -> CandidateLevel:
    at = START + Timeframe.H1.duration * index
    return CandidateLevel(
        price=Price(D(price)),
        origin=LevelOrigin.SWING_HIGH,
        at=at,
        confirmed_at=at + Timeframe.H1.duration,
    )


class TestBounds:
    def test_single_level_is_centre_plus_minus_buffer(self) -> None:
        """PLAN section 39 : `center +/- buffer`, buffer normalise par ATR."""
        candles = bars([("1.1000", "1.1005", "1.0995", "1.1000")])

        zone = build_zone(
            [level("1.1000")],
            candles,
            pair=PAIR,
            timeframe=Timeframe.H1,
            atr=ATR,
            reference_price=D("1.0900"),
            config=CONFIG,
        )

        buffer = ATR * CONFIG.bounds.atr_buffer_factor  # 0.00025
        assert zone.lower_bound.value == D("1.1000") - buffer
        assert zone.upper_bound.value == D("1.1000") + buffer
        assert zone.center == D("1.1000")

    def test_cluster_spans_its_levels_plus_buffer(self) -> None:
        candles = bars([("1.1000", "1.1030", "1.0995", "1.1020")])

        zone = build_zone(
            [level("1.1000"), level("1.1020", index=1)],
            candles,
            pair=PAIR,
            timeframe=Timeframe.H1,
            atr=ATR,
            reference_price=D("1.0900"),
            config=CONFIG,
        )

        buffer = ATR * CONFIG.bounds.atr_buffer_factor
        assert zone.lower_bound.value == D("1.1000") - buffer
        assert zone.upper_bound.value == D("1.1020") + buffer
        assert zone.level_count == 2

    def test_empty_cluster_refused(self) -> None:
        with pytest.raises(ValueError, match="cluster vide"):
            build_zone(
                [],
                bars([("1.1000", "1.1005", "1.0995", "1.1000")]),
                pair=PAIR,
                timeframe=Timeframe.H1,
                atr=ATR,
                reference_price=None,
                config=CONFIG,
            )


class TestZoneType:
    """Le type est relatif au prix de reference du moment."""

    @pytest.mark.parametrize(
        ("reference", "expected"),
        [
            ("1.0900", ZoneType.RESISTANCE),
            ("1.1100", ZoneType.SUPPORT),
            ("1.1000", ZoneType.PIVOT),
        ],
    )
    def test_type_follows_reference_price(self, reference: str, expected: ZoneType) -> None:
        zone = build_zone(
            [level("1.1000")],
            bars([("1.1000", "1.1005", "1.0995", "1.1000")]),
            pair=PAIR,
            timeframe=Timeframe.H1,
            atr=ATR,
            reference_price=D(reference),
            config=CONFIG,
        )

        assert zone.type is expected


class TestInteractions:
    LOW = D("1.0990")
    HIGH = D("1.1010")

    def _scan(self, specs: list[tuple[str, str, str, str]]) -> object:
        return scan_interactions(bars(specs), low=self.LOW, high=self.HIGH, atr=ATR, config=CONFIG)

    def test_touch_requires_intersection(self) -> None:
        result = self._scan(
            [
                ("1.0950", "1.0960", "1.0940", "1.0955"),  # loin sous la zone
                ("1.0955", "1.0995", "1.0950", "1.0960"),  # touche la zone
            ]
        )

        assert result.touch_count == 1  # type: ignore[attr-defined]

    def test_wick_through_the_zone_is_not_a_break(self) -> None:
        """Une meche qui traverse puis revient est une reaction, pas une rupture."""
        result = self._scan(
            [
                ("1.0950", "1.0960", "1.0940", "1.0955"),
                ("1.0955", "1.1030", "1.0950", "1.0960"),  # meche au-dessus, cloture dessous
                ("1.0960", "1.0965", "1.0900", "1.0905"),  # s'eloigne
            ]
        )

        assert result.broken_at is None  # type: ignore[attr-defined]
        assert result.reaction_count >= 1  # type: ignore[attr-defined]

    def test_close_beyond_the_zone_is_a_break(self) -> None:
        result = self._scan(
            [
                ("1.0950", "1.0960", "1.0940", "1.0955"),
                ("1.0955", "1.1060", "1.0950", "1.1050"),  # cloture franchement au-dessus
            ]
        )

        assert result.broken_at is not None  # type: ignore[attr-defined]

    def test_break_then_successful_retest_is_a_flip(self) -> None:
        result = self._scan(
            [
                ("1.0950", "1.0960", "1.0940", "1.0955"),
                ("1.0955", "1.1060", "1.0950", "1.1050"),  # cassure haussiere
                ("1.1050", "1.1055", "1.0995", "1.1030"),  # retest defendu par le haut
                ("1.1030", "1.1120", "1.1025", "1.1110"),  # eloignement
            ]
        )

        assert result.flipped_at is not None  # type: ignore[attr-defined]


class TestStatus:
    def _build(self, specs: list[tuple[str, str, str, str]], **overrides: object):  # type: ignore[no-untyped-def]
        config = CONFIG.model_copy(update=overrides) if overrides else CONFIG
        return build_zone(
            [level("1.1000")],
            bars(specs),
            pair=PAIR,
            timeframe=Timeframe.H1,
            atr=ATR,
            reference_price=D("1.0900"),
            config=config,
        )

    def test_single_touch_is_candidate(self) -> None:
        zone = self._build([("1.1000", "1.1005", "1.0995", "1.1000")])

        assert zone.status is ZoneStatus.CANDIDATE

    def test_repeated_touches_make_it_active(self) -> None:
        zone = self._build(
            [
                ("1.1000", "1.1005", "1.0995", "1.1000"),
                ("1.1000", "1.1004", "1.0996", "1.1001"),
            ]
        )

        assert zone.status is ZoneStatus.ACTIVE

    def test_stale_zone_expires_but_keeps_its_history(self) -> None:
        specs = [("1.1000", "1.1005", "1.0995", "1.1000")]
        specs += [("1.0500", "1.0505", "1.0495", "1.0500")] * 8

        zone = self._build(specs, lifecycle=LifecycleConfig(min_touches_active=1, expiry_candles=3))

        assert zone.status is ZoneStatus.EXPIRED
        assert zone.last_touch_at is not None


class TestResolveStatus:
    def test_expiry_takes_precedence(self) -> None:
        from engines.zones.builder import Interactions

        interactions = Interactions(
            touch_count=5,
            reaction_count=3,
            max_reaction_atr=D(2),
            last_touch_at=None,
            last_reaction_at=None,
            broken_at=None,
            flipped_at=None,
            candles_since_last_touch=10_000,
        )

        assert resolve_status(interactions, config=CONFIG) is ZoneStatus.EXPIRED


class TestZoneIdentity:
    def test_identifier_is_stable_across_runs(self) -> None:
        founder = level("1.1000")

        first = zone_identifier(PAIR, Timeframe.H1, founder)
        second = zone_identifier(PAIR, Timeframe.H1, founder)

        assert first == second

    def test_identifier_differs_per_timeframe(self) -> None:
        founder = level("1.1000")

        assert zone_identifier(PAIR, Timeframe.H1, founder) != zone_identifier(
            PAIR, Timeframe.D1, founder
        )

    def test_identifier_differs_per_pair(self) -> None:
        founder = level("1.1000")

        assert zone_identifier(PAIR, Timeframe.H1, founder) != zone_identifier(
            Pair("GBP_USD"), Timeframe.H1, founder
        )
