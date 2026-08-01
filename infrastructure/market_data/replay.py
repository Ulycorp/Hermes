"""Rejeu de donnees historiques (PLAN section 23).

Sert une collection de bougies pre-chargees (fixtures, exports) en respectant
le contrat `MarketDataProvider`. C'est la brique du backtest point-in-time :
la fenetre demandee borne strictement ce qui est visible.
"""

from datetime import datetime

from domain.enums import Timeframe
from domain.models import Candle, Pair


class HistoricalReplayProvider:
    """Rejoue des bougies historiques fournies a la construction."""

    def __init__(self, candles: list[Candle], *, name: str = "replay") -> None:
        self._candles = sorted(candles, key=lambda c: (str(c.pair), c.timeframe.value, c.open_time))
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    async def fetch_candles(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime,
        include_incomplete: bool = False,
    ) -> list[Candle]:
        return [
            candle
            for candle in self._candles
            if candle.pair == pair
            and candle.timeframe is timeframe
            and start <= candle.open_time < end
            and (include_incomplete or candle.is_closed)
        ]
