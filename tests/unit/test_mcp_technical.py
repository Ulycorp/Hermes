"""Technical Analysis MCP (MASTER section 8.3).

    « Les fonctions doivent etre deterministes. »

Le serveur ne recalcule rien : il appelle les moteurs des phases 2 et 3. Les
tests verifient donc surtout deux choses — que les outils rendent bien ce que
les moteurs produisent, et qu'ils n'ajoutent aucun jugement.
"""

from datetime import UTC, datetime

import pytest

from domain.enums import STRUCTURAL_TIMEFRAMES, DowRegime, Timeframe
from engines.technical import TechnicalEngineConfig, build_timeframe_technicals
from engines.zones import ZoneEngineConfig, build_zone_map
from mcp.common import Role, ToolError, ToolErrorCode
from mcp.technical_analysis import SetupMetrics
from tests.fixtures.mcp import NOW, PAIR, build_harness

SETUP = {
    "pair": "EUR_USD",
    "direction": "LONG",
    "entry": "1.0820",
    "stop": "1.0770",
    "target": "1.0920",
    "as_of": NOW.isoformat(),
}


class TestDeterminism:
    async def test_two_identical_calls_give_the_same_bytes(self) -> None:
        harness = await build_harness()
        server = harness.server("technical-analysis")
        arguments = {"pair": "EUR_USD", "timeframe": "H4", "as_of": NOW.isoformat()}

        first = await server.call_tool("get_indicators", arguments, role=Role.TECHNICAL_AGENT)
        second = await server.call_tool("get_indicators", arguments, role=Role.TECHNICAL_AGENT)

        assert first.model_dump_json() == second.model_dump_json()

    async def test_the_tool_matches_the_engine_exactly(self) -> None:
        """Un outil et l'endpoint HTTP ne peuvent pas diverger : meme code."""
        harness = await build_harness()
        candles = await harness.candles.fetch_latest(PAIR, Timeframe.D1, as_of=NOW, limit=300)
        expected = build_timeframe_technicals(
            candles,
            pair=PAIR,
            timeframe=Timeframe.D1,
            as_of=NOW,
            config=TechnicalEngineConfig(),
        )

        report = await harness.server("technical-analysis").call_tool(
            "get_dow_structure",
            {"pair": "EUR_USD", "timeframe": "D1", "as_of": NOW.isoformat()},
            role=Role.HERMES,
        )

        assert report.dow == expected.dow
        assert report.candle_count == expected.candle_count

    async def test_zones_match_the_zone_engine(self) -> None:
        harness = await build_harness()
        series = {
            timeframe: await harness.candles.fetch_latest(PAIR, timeframe, as_of=NOW, limit=300)
            for timeframe in ZoneEngineConfig().zone_timeframes
        }
        expected = build_zone_map(PAIR, NOW, series, config=ZoneEngineConfig())
        assert Timeframe.D1 in expected.timeframes

        zone_map = await harness.server("technical-analysis").call_tool(
            "get_zones", {"pair": "EUR_USD", "as_of": NOW.isoformat()}, role=Role.HERMES
        )

        assert zone_map.model_dump_json() == expected.model_dump_json()


class TestBarrier:
    async def test_the_anti_look_ahead_barrier_applies(self) -> None:
        harness = await build_harness()
        barrier = datetime(2026, 6, 1, tzinfo=UTC)

        report = await harness.server("technical-analysis").call_tool(
            "get_swings",
            {"pair": "EUR_USD", "timeframe": "D1", "as_of": barrier.isoformat()},
            role=Role.TECHNICAL_AGENT,
        )

        assert report.swings
        # Un swing ne peut pas etre utilise avant son `confirmed_at`.
        assert all(swing.confirmed_at <= barrier for swing in report.swings)

    async def test_a_pair_without_data_reports_it(self) -> None:
        """Ne jamais deviner : l'absence de donnee est un avertissement explicite."""
        harness = await build_harness()

        report = await harness.server("technical-analysis").call_tool(
            "get_indicators",
            {"pair": "AUD_NZD", "timeframe": "H1", "as_of": NOW.isoformat()},
            role=Role.HERMES,
        )

        assert report.candle_count == 0
        assert report.warnings == ["NO_DATA"]
        assert report.ema is None


class TestSetupMetrics:
    async def test_metrics_are_geometry_never_a_verdict(self) -> None:
        """`find_obstacles` rend une geometrie ; l'arbitrage appartient a Hermes."""
        harness = await build_harness()

        metrics = await harness.server("technical-analysis").call_tool(
            "evaluate_setup_metrics", SETUP, role=Role.HERMES
        )

        assert metrics.reward_risk == 2
        assert metrics.stop_distance > 0
        assert metrics.target_distance > 0
        # Aucun champ de decision n'existe dans le contrat.
        assert "verdict" not in SetupMetrics.model_fields
        assert "decision" not in SetupMetrics.model_fields

    @pytest.mark.parametrize(
        ("direction", "entry", "stop", "target"),
        [
            ("LONG", "1.0820", "1.0900", "1.0920"),  # stop au-dessus de l'entree
            ("LONG", "1.0820", "1.0770", "1.0700"),  # target du mauvais cote
            ("SHORT", "1.0820", "1.0770", "1.0920"),  # miroir incoherent
        ],
    )
    async def test_incoherent_geometry_is_an_argument_error(
        self, direction: str, entry: str, stop: str, target: str
    ) -> None:
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("technical-analysis").call_tool(
                "evaluate_setup_metrics",
                {**SETUP, "direction": direction, "entry": entry, "stop": stop, "target": target},
                role=Role.HERMES,
            )

        assert error.value.code is ToolErrorCode.INVALID_ARGUMENTS


class TestSnapshot:
    async def test_the_snapshot_covers_the_structural_timeframes(self) -> None:
        harness = await build_harness()

        snapshot = await harness.server("technical-analysis").call_tool(
            "get_technical_snapshot",
            {"pair": "EUR_USD", "as_of": NOW.isoformat()},
            role=Role.HERMES,
        )

        assert tuple(snapshot.timeframes) == STRUCTURAL_TIMEFRAMES
        assert snapshot.config_fingerprint

    async def test_the_dow_regime_belongs_to_the_documented_vocabulary(self) -> None:
        harness = await build_harness()

        report = await harness.server("technical-analysis").call_tool(
            "get_dow_structure",
            {"pair": "EUR_USD", "timeframe": "D1", "as_of": NOW.isoformat()},
            role=Role.HERMES,
        )

        assert report.dow is not None
        assert report.dow.regime in set(DowRegime)
