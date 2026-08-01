"""Market Data MCP et Macro Data MCP (MASTER sections 8.1 et 8.2)."""

from datetime import UTC, datetime, time

import pytest

from domain.enums import Timeframe
from infrastructure.macro_data import NullMacroDataProvider
from mcp.common import Role, ToolError, ToolErrorCode
from mcp.macro_data import build_macro_data_server
from mcp.market_data import LiquidityBand, MarketCalendarConfig, SessionName
from mcp.market_data.calendar import (
    DEFAULT_CALENDAR,
    active_sessions,
    is_open,
    liquidity_band,
    next_transition,
)
from tests.fixtures.mcp import NOW, build_harness

MONDAY_LONDON = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
MONDAY_OVERLAP = datetime(2026, 8, 3, 14, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
FRIDAY_LATE = datetime(2026, 7, 31, 22, 0, tzinfo=UTC)
SUNDAY_OPEN = datetime(2026, 8, 2, 21, 0, tzinfo=UTC)


class TestMarketCalendar:
    def test_the_market_is_closed_on_saturday(self) -> None:
        assert is_open(SATURDAY, config=DEFAULT_CALENDAR) is False

    def test_the_market_is_closed_after_friday_evening(self) -> None:
        assert is_open(FRIDAY_LATE, config=DEFAULT_CALENDAR) is False

    def test_the_week_opens_sunday_evening(self) -> None:
        assert is_open(SUNDAY_OPEN, config=DEFAULT_CALENDAR) is True

    def test_the_next_transition_from_saturday_is_the_sunday_open(self) -> None:
        assert next_transition(SATURDAY, config=DEFAULT_CALENDAR) == SUNDAY_OPEN

    def test_the_next_transition_while_open_is_the_friday_close(self) -> None:
        transition = next_transition(MONDAY_LONDON, config=DEFAULT_CALENDAR)

        assert transition == datetime(2026, 8, 7, 21, 0, tzinfo=UTC)

    def test_a_holiday_closes_the_market(self) -> None:
        config = MarketCalendarConfig(holidays=frozenset({MONDAY_LONDON.date()}))

        assert is_open(MONDAY_LONDON, config=config) is False
        assert liquidity_band(MONDAY_LONDON, config=config) is LiquidityBand.CLOSED

    def test_a_session_window_may_cross_midnight(self) -> None:
        """Sydney ouvre a 21:00 UTC et ferme a 06:00 le lendemain."""
        assert SessionName.SYDNEY in active_sessions(
            datetime(2026, 8, 3, 23, 0, tzinfo=UTC), config=DEFAULT_CALENDAR
        )
        assert SessionName.SYDNEY in active_sessions(
            datetime(2026, 8, 4, 3, 0, tzinfo=UTC), config=DEFAULT_CALENDAR
        )

    def test_liquidity_is_high_only_during_the_major_overlap(self) -> None:
        assert liquidity_band(MONDAY_OVERLAP, config=DEFAULT_CALENDAR) is LiquidityBand.HIGH
        assert liquidity_band(MONDAY_LONDON, config=DEFAULT_CALENDAR) is LiquidityBand.MEDIUM
        assert (
            liquidity_band(datetime(2026, 8, 4, 3, 0, tzinfo=UTC), config=DEFAULT_CALENDAR)
            is LiquidityBand.LOW
        )

    def test_the_dst_gap_is_declared_not_hidden(self) -> None:
        """Le decalage saisonnier n'est pas gere : la config refuse de mentir."""
        assert DEFAULT_CALENDAR.dst_aware is False
        with pytest.raises(ValueError, match="P6-002"):
            MarketCalendarConfig(dst_aware=True)

    def test_an_unknown_major_session_is_refused(self) -> None:
        with pytest.raises(ValueError, match="sessions majeures inconnues"):
            MarketCalendarConfig(
                sessions={
                    SessionName.LONDON: DEFAULT_CALENDAR.sessions[SessionName.LONDON],
                },
                major_sessions=frozenset({SessionName.TOKYO}),
            )

    def test_windows_are_configurable(self) -> None:
        """Aucun document metier ne fixe ces horaires : ils doivent bouger."""
        # Semaine du lundi 00:00 au dimanche 00:00 : le samedi devient ouvre.
        config = MarketCalendarConfig(
            week_open_weekday=0,
            week_open_time=time(0, 0),
            week_close_weekday=6,
            week_close_time=time(0, 0),
        )

        assert is_open(SATURDAY, config=config) is True
        assert is_open(SUNDAY_OPEN, config=config) is False


class TestMarketDataTools:
    async def test_the_quote_comes_from_the_last_closed_candle(self) -> None:
        harness = await build_harness()

        quote = await harness.server("market-data").call_tool(
            "get_quote", {"pair": "EUR_USD", "as_of": NOW.isoformat()}, role=Role.HERMES
        )

        assert quote.timeframe is Timeframe.H1
        assert quote.candle_close_time <= NOW
        assert quote.staleness_seconds >= 0
        # La provenance dit d'ou vient le prix : ce n'est pas un tick.
        assert quote.source.startswith("mock:")

    async def test_a_pair_without_data_fails_loudly(self) -> None:
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("market-data").call_tool(
                "get_quote", {"pair": "AUD_NZD"}, role=Role.HERMES
            )

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE

    async def test_ohlc_never_crosses_the_as_of_barrier(self) -> None:
        harness = await build_harness()
        barrier = datetime(2026, 7, 1, tzinfo=UTC)

        window = await harness.server("market-data").call_tool(
            "get_ohlc",
            {"pair": "EUR_USD", "timeframe": "H4", "count": 50, "as_of": barrier.isoformat()},
            role=Role.TECHNICAL_AGENT,
        )

        assert window.candles
        assert all(candle.close_time <= barrier for candle in window.candles)

    async def test_truncation_is_declared(self) -> None:
        harness = await build_harness()

        window = await harness.server("market-data").call_tool(
            "get_ohlc",
            {"pair": "EUR_USD", "timeframe": "H1", "count": 10, "as_of": NOW.isoformat()},
            role=Role.HERMES,
        )

        assert len(window.candles) == 10
        assert window.truncated is True

    async def test_historical_data_rejects_an_empty_interval(self) -> None:
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("market-data").call_tool(
                "get_historical_data",
                {
                    "pair": "EUR_USD",
                    "timeframe": "D1",
                    "start": NOW.isoformat(),
                    "end": NOW.isoformat(),
                },
                role=Role.HERMES,
            )

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE

    async def test_the_spread_is_unavailable_rather_than_invented(self) -> None:
        """Aucun flux bid/ask n'existe : une valeur plausible serait dangereuse."""
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("market-data").call_tool(
                "get_spread", {"pair": "EUR_USD"}, role=Role.HERMES
            )

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE
        assert error.value.details["capability"] == "spread EUR_USD"

    async def test_market_status_reports_the_next_open_when_closed(self) -> None:
        harness = await build_harness()

        status = await harness.server("market-data").call_tool(
            "get_market_status", {"at": SATURDAY.isoformat()}, role=Role.WATCHER
        )

        assert status.is_open is False
        assert status.next_open == SUNDAY_OPEN
        assert status.next_close is None
        assert status.reason == "MARKET_CLOSED"


class TestMacroDataTools:
    """Aucune source macro n'existe : les neuf outils doivent le dire."""

    @pytest.mark.parametrize(
        ("tool", "arguments"),
        [
            (
                "get_economic_calendar",
                {"start": "2026-08-01T00:00:00Z", "end": "2026-08-08T00:00:00Z"},
            ),
            ("get_release", {"release_id": "US_CPI"}),
            ("get_consensus", {"release_id": "US_CPI"}),
            ("get_previous", {"release_id": "US_CPI"}),
            ("get_actual", {"release_id": "US_CPI"}),
            ("get_revision", {"release_id": "US_CPI"}),
            ("get_rate_data", {"currency": "USD"}),
            ("get_central_bank_data", {"currency": "USD"}),
            ("get_macro_series", {"series_id": "US_CPI_YOY"}),
        ],
    )
    async def test_every_tool_fails_loudly_without_a_source(
        self, tool: str, arguments: dict[str, str]
    ) -> None:
        server = build_macro_data_server(NullMacroDataProvider())

        with pytest.raises(ToolError) as error:
            await server.call_tool(tool, arguments, role=Role.FUNDAMENTAL_AGENT)

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE
        assert "P6-005" in error.value.details["reason"]

    def test_every_macro_response_carries_the_point_in_time_envelope(self) -> None:
        """MASTER section 8.2 : source, published_at, effective_at, retrieved_at, revision."""
        from domain.models import (
            CentralBankData,
            EconomicRelease,
            MacroSeriesPoint,
            RateObservation,
        )

        required = {"source", "published_at", "effective_at", "retrieved_at", "revision"}
        from domain.models.macro import DataProvenance

        assert required <= set(DataProvenance.model_fields)
        for model in (EconomicRelease, MacroSeriesPoint, RateObservation, CentralBankData):
            assert "provenance" in model.model_fields, model.__name__

    def test_the_null_provider_is_the_default_posture(self) -> None:
        assert NullMacroDataProvider().name == "none"
