"""Depot de bougies en memoire.

Meme contrat que le depot PostgreSQL, y compris l'idempotence sur l'identite
`(pair, timeframe, open_time, source)`. Utilise par les tests, les scripts de
demonstration et tout scenario sans base de donnees.
"""

from datetime import datetime

from domain.enums import Timeframe
from domain.models import Candle, Pair

_Key = tuple[str, str, datetime, str]


def _identity(candle: Candle) -> _Key:
    return (str(candle.pair), candle.timeframe.value, candle.open_time, candle.source)


class InMemoryCandleRepository:
    """Implementation en memoire de `CandleRepository`."""

    def __init__(self, candles: list[Candle] | None = None) -> None:
        self._store: dict[_Key, Candle] = {}
        if candles:
            for candle in candles:
                if candle.is_closed:
                    self._store.setdefault(_identity(candle), candle)

    async def insert_many(self, candles: list[Candle]) -> int:
        inserted = 0
        for candle in candles:
            key = _identity(candle)
            if key not in self._store:
                self._store[key] = candle
                inserted += 1
        return inserted

    async def fetch_latest(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        as_of: datetime,
        limit: int,
    ) -> list[Candle]:
        matching = sorted(
            (
                candle
                for candle in self._store.values()
                if candle.pair == pair
                and candle.timeframe is timeframe
                and candle.close_time <= as_of
            ),
            key=lambda c: c.open_time,
        )
        return matching[-limit:] if limit > 0 else []

    def __len__(self) -> int:
        return len(self._store)
