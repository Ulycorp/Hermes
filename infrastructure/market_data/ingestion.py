"""Pipeline d'ingestion OHLC (PLAN section 23) :

    fetch -> validate -> normalize -> deduplicate -> persist

Chaque etape est comptabilisee dans un `IngestionReport` : une ingestion qui
ecarte des donnees le dit explicitement, elle ne tronque jamais en silence.
Rejouer la meme ingestion ne cree aucun doublon (idempotence portee par la
contrainte d'unicite de la base).
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Timeframe
from domain.models import Candle, Pair
from infrastructure.logging import get_logger
from infrastructure.market_data.provider import CandleRepository, MarketDataProvider

_logger = get_logger("market-data.ingestion")

#: Codes de rejet possibles (valeurs du champ `rejected`).
REJECT_PAIR_MISMATCH = "PAIR_MISMATCH"
REJECT_TIMEFRAME_MISMATCH = "TIMEFRAME_MISMATCH"
REJECT_OUT_OF_WINDOW = "OUT_OF_WINDOW"


class IngestionReport(BaseModel):
    """Bilan chiffre d'une ingestion.

    Invariant : fetched = dropped_incomplete + sum(rejected) + deduplicated
    + submitted, et inserted + conflicts = submitted.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str
    pair: Pair
    timeframe: Timeframe
    window_start: datetime
    window_end: datetime
    fetched: int = Field(ge=0)
    dropped_incomplete: int = Field(ge=0)
    rejected: dict[str, int] = Field(default_factory=dict)
    deduplicated: int = Field(ge=0)
    submitted: int = Field(ge=0)
    inserted: int = Field(ge=0)
    #: Doublons deja presents en base (INSERT ignore par la contrainte).
    conflicts: int = Field(ge=0)


class CandleIngestionService:
    """Orchestration du pipeline d'ingestion pour une serie (pair, timeframe)."""

    def __init__(self, provider: MarketDataProvider, repository: CandleRepository) -> None:
        self._provider = provider
        self._repository = repository

    async def ingest(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime,
    ) -> IngestionReport:
        if end <= start:
            msg = f"fenetre d'ingestion invalide : {start} >= {end}"
            raise ValueError(msg)

        fetched = await self._provider.fetch_candles(
            pair, timeframe, start=start, end=end, include_incomplete=True
        )

        rejected: dict[str, int] = {}
        dropped_incomplete = 0
        valid: list[Candle] = []
        for candle in fetched:
            # La coherence OHLC est deja garantie par le modele `Candle` ;
            # restent les controles inter-champs propres a la requete.
            if not candle.is_closed:
                dropped_incomplete += 1
                continue
            if candle.pair != pair:
                rejected[REJECT_PAIR_MISMATCH] = rejected.get(REJECT_PAIR_MISMATCH, 0) + 1
                continue
            if candle.timeframe is not timeframe:
                rejected[REJECT_TIMEFRAME_MISMATCH] = rejected.get(REJECT_TIMEFRAME_MISMATCH, 0) + 1
                continue
            if not start <= candle.open_time < end:
                rejected[REJECT_OUT_OF_WINDOW] = rejected.get(REJECT_OUT_OF_WINDOW, 0) + 1
                continue
            valid.append(candle)

        # Normalisation : tri chronologique, puis deduplication intra-lot sur
        # l'identite (open_time, source) — premiere occurrence conservee.
        valid.sort(key=lambda c: (c.open_time, c.source))
        seen: set[tuple[datetime, str]] = set()
        deduplicated = 0
        submitted: list[Candle] = []
        for candle in valid:
            key = (candle.open_time, candle.source)
            if key in seen:
                deduplicated += 1
                continue
            seen.add(key)
            submitted.append(candle)

        inserted = await self._repository.insert_many(submitted)

        report = IngestionReport(
            provider=self._provider.name,
            pair=pair,
            timeframe=timeframe,
            window_start=start,
            window_end=end,
            fetched=len(fetched),
            dropped_incomplete=dropped_incomplete,
            rejected=rejected,
            deduplicated=deduplicated,
            submitted=len(submitted),
            inserted=inserted,
            conflicts=len(submitted) - inserted,
        )
        _logger.info(
            "ingestion terminee",
            pair=str(pair),
            timeframe=timeframe.value,
            provider=self._provider.name,
            fetched=report.fetched,
            inserted=report.inserted,
            conflicts=report.conflicts,
            rejected=report.rejected,
        )
        return report
