"""Providers et pipeline d'ingestion (PLAN sections 22-24)."""

import itertools
from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from domain.enums import Timeframe
from domain.models import Candle, Pair
from infrastructure.market_data import (
    GENESIS,
    CandleIngestionService,
    HistoricalReplayProvider,
    InMemoryCandleRepository,
    MockMarketDataProvider,
)
from infrastructure.market_data.ingestion import (
    REJECT_OUT_OF_WINDOW,
    REJECT_PAIR_MISMATCH,
)
from tests.fixtures.candles import candle, make_candles

PAIR = Pair("EUR_USD")
START = GENESIS
END = GENESIS + timedelta(days=10)


class TestCandleModel:
    def test_incoherent_ohlc_refused(self) -> None:
        with pytest.raises(ValidationError, match="OHLC incoherent"):
            candle("1.10", "1.09", "1.08", "1.11")  # high < close

    def test_reversed_times_refused(self) -> None:
        base = candle("1.10", "1.11", "1.09", "1.10")
        with pytest.raises(ValidationError, match="close_time"):
            Candle(
                **{
                    **base.model_dump(),
                    "open_time": base.close_time,
                    "close_time": base.open_time,
                }
            )

    def test_derived_properties(self) -> None:
        c = candle("1.1000", "1.1050", "1.0980", "1.1030")

        assert c.is_bullish
        assert c.body == Decimal("0.0030")
        assert c.upper_wick == Decimal("0.0020")
        assert c.lower_wick == Decimal("0.0020")
        assert c.candle_range == Decimal("0.0070")


class TestMockProvider:
    async def test_deterministic_across_calls(self) -> None:
        provider = MockMarketDataProvider(seed=7)

        first = await provider.fetch_candles(PAIR, Timeframe.H1, start=START, end=END)
        second = await provider.fetch_candles(PAIR, Timeframe.H1, start=START, end=END)

        assert first == second
        assert len(first) == 240  # 10 jours de H1

    async def test_windows_are_consistent(self) -> None:
        """La meme bougie est identique quelle que soit la fenetre demandee."""
        provider = MockMarketDataProvider(seed=7)
        wide = await provider.fetch_candles(PAIR, Timeframe.H1, start=START, end=END)
        narrow = await provider.fetch_candles(
            PAIR, Timeframe.H1, start=START + timedelta(days=2), end=END - timedelta(days=2)
        )

        assert narrow == wide[48:-48]

    async def test_different_seed_differs(self) -> None:
        base = await MockMarketDataProvider(seed=1).fetch_candles(
            PAIR, Timeframe.H1, start=START, end=END
        )
        other = await MockMarketDataProvider(seed=2).fetch_candles(
            PAIR, Timeframe.H1, start=START, end=END
        )

        assert base != other

    async def test_continuity_and_closure(self) -> None:
        provider = MockMarketDataProvider(seed=7)
        candles = await provider.fetch_candles(PAIR, Timeframe.H4, start=START, end=END)

        assert all(c.is_closed for c in candles)
        for previous, current in itertools.pairwise(candles):
            assert current.open.value == previous.close.value
            assert current.open_time == previous.close_time

    async def test_incomplete_candle_only_on_request(self) -> None:
        provider = MockMarketDataProvider(seed=7)
        end = START + timedelta(hours=1, minutes=30)

        without = await provider.fetch_candles(PAIR, Timeframe.H1, start=START, end=end)
        with_partial = await provider.fetch_candles(
            PAIR, Timeframe.H1, start=START, end=end, include_incomplete=True
        )

        assert len(without) == 1
        assert len(with_partial) == 2
        assert with_partial[-1].is_closed is False

    async def test_jpy_pairs_use_jpy_scale(self) -> None:
        provider = MockMarketDataProvider(seed=7)
        candles = await provider.fetch_candles(
            Pair("USD_JPY"), Timeframe.H1, start=START, end=START + timedelta(hours=4)
        )

        assert all(c.close.value > 100 for c in candles)


class TestReplayProvider:
    async def test_filters_window_pair_and_closure(self) -> None:
        closed = make_candles(["1.10", "1.11", "1.12"], start=GENESIS)
        live = candle("1.12", "1.13", "1.11", "1.12", index=3, start=GENESIS, is_closed=False)
        other_pair = candle(
            "1.27", "1.28", "1.26", "1.27", index=1, start=GENESIS, pair=Pair("GBP_USD")
        )
        provider = HistoricalReplayProvider([*closed, live, other_pair])

        result = await provider.fetch_candles(
            PAIR,
            Timeframe.H1,
            start=GENESIS + timedelta(hours=1),
            end=GENESIS + timedelta(hours=10),
        )

        assert result == closed[1:]


class TestIngestion:
    @pytest.fixture
    def repository(self) -> InMemoryCandleRepository:
        return InMemoryCandleRepository()

    async def test_full_pipeline_counts(self, repository: InMemoryCandleRepository) -> None:
        provider = MockMarketDataProvider(seed=7)
        service = CandleIngestionService(provider, repository)

        report = await service.ingest(PAIR, Timeframe.H1, start=START, end=END)

        assert report.fetched == 240
        assert report.submitted == 240
        assert report.inserted == 240
        assert report.conflicts == 0
        assert report.rejected == {}
        assert len(repository) == 240

    async def test_replay_is_idempotent(self, repository: InMemoryCandleRepository) -> None:
        """Rejouer la meme ingestion n'insere rien de plus (MASTER section 30)."""
        provider = MockMarketDataProvider(seed=7)
        service = CandleIngestionService(provider, repository)

        first = await service.ingest(PAIR, Timeframe.H1, start=START, end=END)
        second = await service.ingest(PAIR, Timeframe.H1, start=START, end=END)

        assert first.inserted == 240
        assert second.inserted == 0
        assert second.conflicts == 240
        assert len(repository) == 240

    async def test_incomplete_candles_are_dropped(
        self, repository: InMemoryCandleRepository
    ) -> None:
        provider = MockMarketDataProvider(seed=7)
        service = CandleIngestionService(provider, repository)
        end = START + timedelta(hours=1, minutes=30)

        report = await service.ingest(PAIR, Timeframe.H1, start=START, end=end)

        assert report.dropped_incomplete == 1
        assert report.inserted == 1

    async def test_undisciplined_provider_is_rejected_with_reasons(
        self, repository: InMemoryCandleRepository
    ) -> None:
        """L'ingestion ne fait pas confiance au provider : elle re-verifie."""
        stray_pair = candle(
            "1.27", "1.28", "1.26", "1.27", index=0, start=START, pair=Pair("GBP_USD")
        )
        out_of_window = candle(
            "1.10", "1.11", "1.09", "1.10", index=0, start=START - timedelta(days=2)
        )
        good = make_candles(["1.10", "1.11"], start=START)

        class UndisciplinedProvider:
            """Renvoie tout, sans respecter la fenetre ni la paire."""

            name = "undisciplined"

            async def fetch_candles(self, *args: object, **kwargs: object) -> list[Candle]:
                return [*good, stray_pair, out_of_window]

        service = CandleIngestionService(UndisciplinedProvider(), repository)

        report = await service.ingest(PAIR, Timeframe.H1, start=START, end=END)

        assert report.rejected == {REJECT_PAIR_MISMATCH: 1, REJECT_OUT_OF_WINDOW: 1}
        assert report.inserted == 2

    async def test_in_batch_duplicates_are_removed(
        self, repository: InMemoryCandleRepository
    ) -> None:
        duplicated = make_candles(["1.10", "1.11"], start=START)

        class NoisyProvider(HistoricalReplayProvider):
            async def fetch_candles(self, *args: object, **kwargs: object) -> list[Candle]:  # type: ignore[override]
                candles = await super().fetch_candles(*args, **kwargs)  # type: ignore[arg-type]
                return [*candles, *candles]

        service = CandleIngestionService(NoisyProvider(duplicated), repository)

        report = await service.ingest(PAIR, Timeframe.H1, start=START, end=END)

        assert report.fetched == 4
        assert report.deduplicated == 2
        assert report.inserted == 2

    async def test_invalid_window_refused(self, repository: InMemoryCandleRepository) -> None:
        service = CandleIngestionService(MockMarketDataProvider(), repository)

        with pytest.raises(ValueError, match="fenetre d'ingestion invalide"):
            await service.ingest(PAIR, Timeframe.H1, start=END, end=START)


class TestInMemoryRepository:
    async def test_fetch_latest_respects_as_of_and_limit(self) -> None:
        candles = make_candles(["1.10", "1.11", "1.12", "1.13"], start=START)
        repository = InMemoryCandleRepository(candles)

        result = await repository.fetch_latest(
            PAIR, Timeframe.H1, as_of=candles[2].close_time, limit=2
        )

        assert [c.close.value for c in result] == [Decimal("1.11"), Decimal("1.12")]
