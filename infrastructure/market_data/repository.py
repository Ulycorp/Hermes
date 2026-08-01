"""Depot PostgreSQL des bougies (PLAN sections 22-23).

L'idempotence de l'ingestion repose sur la contrainte d'unicite
`uq_market_candles_identity` : un INSERT en conflit est ignore par la base,
jamais arbitre par du code applicatif (MASTER section 30).
"""

from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import Timeframe
from domain.models import Candle, Pair, Price
from infrastructure.db.models import CandleRow


def _to_row_values(candle: Candle) -> dict[str, Any]:
    return {
        "pair": str(candle.pair),
        "timeframe": candle.timeframe.value,
        "open_time": candle.open_time,
        "close_time": candle.close_time,
        "open": candle.open.value,
        "high": candle.high.value,
        "low": candle.low.value,
        "close": candle.close.value,
        "volume": candle.volume,
        "source": candle.source,
    }


def _to_domain(row: CandleRow) -> Candle:
    return Candle(
        pair=Pair(row.pair),
        timeframe=Timeframe(row.timeframe),
        open_time=row.open_time,
        close_time=row.close_time,
        open=Price(row.open),
        high=Price(row.high),
        low=Price(row.low),
        close=Price(row.close),
        volume=row.volume,
        source=row.source,
        is_closed=True,  # seules des bougies cloturees sont persistees
    )


class PostgresCandleRepository:
    """Implementation PostgreSQL de `CandleRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_many(self, candles: list[Candle]) -> int:
        """Insere les bougies, ignore les doublons, retourne le nombre insere."""
        if not candles:
            return 0
        statement = pg_insert(CandleRow).values([_to_row_values(candle) for candle in candles])
        statement = statement.on_conflict_do_nothing(constraint="uq_market_candles_identity")
        result = await self._session.execute(statement)
        await self._session.commit()
        # Un INSERT retourne toujours un CursorResult portant rowcount
        # (= lignes reellement inserees, conflits exclus).
        rowcount = cast("CursorResult[Any]", result).rowcount
        return max(rowcount or 0, 0)

    async def fetch_latest(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        as_of: datetime,
        limit: int,
    ) -> list[Candle]:
        statement = (
            select(CandleRow)
            .where(
                CandleRow.pair == str(pair),
                CandleRow.timeframe == timeframe.value,
                CandleRow.close_time <= as_of,
            )
            .order_by(CandleRow.open_time.desc())
            .limit(limit)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_to_domain(row) for row in reversed(rows)]
