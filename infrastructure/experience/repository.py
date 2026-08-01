"""Index des trades pour la recherche d'experiences (PLAN sections 105-108).

Table `trade_features` : un vecteur structure par trade clos,
`unique(position_id)`. La recherche est faite par **filtres SQL exacts**
(PLAN section 106) — pas de similarite semantique, conformement a
MASTER section 47 : « ne jamais remplacer les statistiques structurees par
une simple similarite semantique ».
"""

from enum import StrEnum
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import (
    Direction,
    DowRegime,
    DriverType,
    PostNewsState,
    TimeStopVerdict,
    TradeOutcome,
    TradingPhase,
    VolatilityState,
)
from domain.models import Pair, SimilarTradesQuery, TradeFeatures
from engines.experience.statistics import matches
from infrastructure.db.models import TradeFeaturesRow


class FeatureRepository(Protocol):
    async def index(self, features: TradeFeatures) -> bool:
        """Indexe un trade. Retourne False s'il l'etait deja."""
        ...

    async def search(self, query: SimilarTradesQuery) -> list[TradeFeatures]: ...

    async def count(self) -> int: ...


def _value(member: StrEnum | None) -> str | None:
    """Valeur d'un enum, ou `None`. Les colonnes stockent des chaines."""
    return member.value if member is not None else None


def _values(features: TradeFeatures) -> dict[str, Any]:
    return {
        "id": features.id,
        "position_id": features.position_id,
        "correlation_id": features.correlation_id,
        "pair": str(features.pair),
        "direction": features.direction.value,
        "closed_at": features.closed_at,
        "trading_day_id": features.trading_day_id,
        "trading_phase": _value(features.trading_phase),
        "day_of_week": features.day_of_week,
        "driver_of_day": _value(features.driver_of_day),
        "watchlist_rank": features.watchlist_rank,
        "entry_window": features.entry_window,
        "time_to_flat": features.time_to_flat,
        "blackout_distance": features.blackout_distance,
        "vwap_context": features.vwap_context,
        "pdh_pdl_context": features.pdh_pdl_context,
        "asia_range_context": features.asia_range_context,
        "post_news_context": _value(features.post_news_context),
        "time_stop_result": _value(features.time_stop_result),
        "fundamental_regime": features.fundamental_regime,
        "fundamental_score": features.fundamental_score,
        "technical_regime": (
            features.technical_regime.value if features.technical_regime else None
        ),
        "setup_type": features.setup_type,
        "atr_percentile": features.atr_percentile,
        "volatility_state": (
            features.volatility_state.value if features.volatility_state else None
        ),
        "planned_rr": features.planned_rr,
        "nearest_obstacle_atr": features.nearest_obstacle_atr,
        "session": features.session,
        "macro_proximity_minutes": features.macro_proximity_minutes,
        "outcome": features.outcome.value,
        "realized_r": features.realized_r,
        "decision_quality": features.decision_quality,
        "timeframes": {"items": list(features.timeframes)},
    }


def _enum[T: StrEnum](kind: type[T], raw: str | None) -> T | None:
    """Reconstruit un enum depuis la colonne, `None` si vide."""
    return kind(raw) if raw else None


def _to_domain(row: TradeFeaturesRow) -> TradeFeatures:
    return TradeFeatures(
        id=row.id,
        source="experience",
        created_at=row.created_at,
        updated_at=row.updated_at,
        correlation_id=row.correlation_id,
        position_id=row.position_id,
        pair=Pair(row.pair),
        direction=Direction(row.direction),
        closed_at=row.closed_at,
        trading_day_id=row.trading_day_id,
        trading_phase=_enum(TradingPhase, row.trading_phase),
        day_of_week=row.day_of_week,
        driver_of_day=_enum(DriverType, row.driver_of_day),
        watchlist_rank=row.watchlist_rank,
        entry_window=row.entry_window,
        time_to_flat=row.time_to_flat,
        blackout_distance=row.blackout_distance,
        vwap_context=row.vwap_context,
        pdh_pdl_context=row.pdh_pdl_context,
        asia_range_context=row.asia_range_context,
        post_news_context=_enum(PostNewsState, row.post_news_context),
        time_stop_result=_enum(TimeStopVerdict, row.time_stop_result),
        fundamental_regime=row.fundamental_regime,
        fundamental_score=row.fundamental_score,
        technical_regime=DowRegime(row.technical_regime) if row.technical_regime else None,
        setup_type=row.setup_type,
        timeframes=list(row.timeframes.get("items", [])),
        atr_percentile=row.atr_percentile,
        volatility_state=(VolatilityState(row.volatility_state) if row.volatility_state else None),
        planned_rr=row.planned_rr,
        nearest_obstacle_atr=row.nearest_obstacle_atr,
        session=row.session,
        macro_proximity_minutes=row.macro_proximity_minutes,
        outcome=TradeOutcome(row.outcome),
        realized_r=row.realized_r,
        decision_quality=row.decision_quality,
    )


class PostgresFeatureRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def index(self, features: TradeFeatures) -> bool:
        self._session.add(TradeFeaturesRow(**_values(features)))
        try:
            await self._session.commit()
        except IntegrityError:
            await self._session.rollback()
            return False
        return True

    async def search(self, query: SimilarTradesQuery) -> list[TradeFeatures]:
        statement = select(TradeFeaturesRow)
        if query.pair is not None:
            statement = statement.where(TradeFeaturesRow.pair == str(query.pair))
        if query.direction is not None:
            statement = statement.where(TradeFeaturesRow.direction == query.direction.value)
        if query.setup_type is not None:
            statement = statement.where(TradeFeaturesRow.setup_type == query.setup_type)
        if query.technical_regime is not None:
            statement = statement.where(
                TradeFeaturesRow.technical_regime == query.technical_regime.value
            )
        if query.volatility_state is not None:
            statement = statement.where(
                TradeFeaturesRow.volatility_state == query.volatility_state.value
            )
        if query.fundamental_regime is not None:
            statement = statement.where(
                TradeFeaturesRow.fundamental_regime == query.fundamental_regime
            )
        if query.fundamental_score is not None:
            low = query.fundamental_score - query.fundamental_score_tolerance
            high = query.fundamental_score + query.fundamental_score_tolerance
            statement = statement.where(TradeFeaturesRow.fundamental_score.between(low, high))
        statement = statement.order_by(TradeFeaturesRow.closed_at).limit(query.limit)
        return [_to_domain(row) for row in (await self._session.scalars(statement)).all()]

    async def count(self) -> int:
        return len((await self._session.scalars(select(TradeFeaturesRow.id))).all())


class InMemoryFeatureRepository:
    """Memes filtres, appliques en memoire via `matches`."""

    def __init__(self) -> None:
        self._features: dict[str, TradeFeatures] = {}

    async def index(self, features: TradeFeatures) -> bool:
        if features.position_id in self._features:
            return False
        self._features[features.position_id] = features
        return True

    async def search(self, query: SimilarTradesQuery) -> list[TradeFeatures]:
        found = [trade for trade in self._features.values() if matches(trade, query)]
        return sorted(found, key=lambda trade: trade.closed_at)[: query.limit]

    async def count(self) -> int:
        return len(self._features)

    def __len__(self) -> int:
        return len(self._features)


__all__ = [
    "FeatureRepository",
    "InMemoryFeatureRepository",
    "PostgresFeatureRepository",
]
