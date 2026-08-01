"""Interfaces de la couche market data (PLAN section 23).

`BrokerMarketDataProvider` n'existe **pas encore** : l'audit broker de la
phase 0 (`docs/architecture/broker-audit.md`) doit fixer l'API reelle avant
toute implementation — ne jamais coder contre une API broker supposee
(MASTER section 53, regle 1). Backlog P2-001.
"""

from datetime import datetime
from typing import Protocol

from domain.enums import Timeframe
from domain.models import Candle, Pair


class MarketDataProvider(Protocol):
    """Source de bougies OHLC.

    Contrat :
    - retourne des bougies triees par open_time croissant ;
    - ne retourne que des bougies dont open_time est dans [start, end) ;
    - sans `include_incomplete`, seules des bougies cloturees sont emises.
    """

    @property
    def name(self) -> str:
        """Identifiant de provenance, stocke dans `Candle.source`."""
        ...

    async def fetch_candles(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime,
        include_incomplete: bool = False,
    ) -> list[Candle]: ...


class CandleRepository(Protocol):
    """Persistance des bougies cloturees."""

    async def insert_many(self, candles: list[Candle]) -> int:
        """Insere en ignorant les doublons (identite d'ingestion). Retourne
        le nombre de lignes reellement inserees."""
        ...

    async def fetch_latest(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        as_of: datetime,
        limit: int,
    ) -> list[Candle]:
        """Les `limit` dernieres bougies cloturees a `as_of` (close_time <=
        as_of), en ordre chronologique croissant."""
        ...
