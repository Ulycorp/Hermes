"""Couche market data : providers, ingestion, persistance (PLAN section 23)."""

from infrastructure.market_data.ingestion import CandleIngestionService, IngestionReport
from infrastructure.market_data.memory import InMemoryCandleRepository
from infrastructure.market_data.mock import GENESIS, MockMarketDataProvider
from infrastructure.market_data.provider import CandleRepository, MarketDataProvider
from infrastructure.market_data.replay import HistoricalReplayProvider
from infrastructure.market_data.repository import PostgresCandleRepository

__all__ = [
    "GENESIS",
    "CandleIngestionService",
    "CandleRepository",
    "HistoricalReplayProvider",
    "InMemoryCandleRepository",
    "IngestionReport",
    "MarketDataProvider",
    "MockMarketDataProvider",
    "PostgresCandleRepository",
]
