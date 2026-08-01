"""Persistance des statistiques segmentees et des revues (plan section 17).

Quatre segmentations (session, paire, setup, jour de semaine), quatre tables,
un seul depot : `StatisticsDimension` dit ou ranger la mesure, et ranger une
session dans les statistiques de paires devient impossible plutot que
silencieux.

`SegmentStatistics` ne porte pas de date — c'est une mesure, pas un evenement.
La journee de reference (`computed_for`) est donc **fournie par l'appelant** et
forme, avec le segment, la cle d'idempotence : recalculer les statistiques du
meme jour met a jour la meme ligne.

`CalibrationRecord` est defini ici faute de contrat de domaine equivalent. Il
porte la seule regle que la calibration ne doit jamais enfreindre : un score de
Brier n'existe que s'il y a un echantillon. Zero est le score **parfait** ;
l'ecrire faute de donnees dirait exactement l'inverse de la realite.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models import RiskRegulatorState, SegmentStatistics, WeeklyReview
from infrastructure.db.base import Base
from infrastructure.db.models import (
    CalibrationSnapshotRow,
    PairStatisticsRow,
    RiskRegulatorStateRow,
    SessionStatisticsRow,
    SetupStatisticsRow,
    WeekdayStatisticsRow,
    WeeklyReviewRow,
)

# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def _upsert(table: type[Base], values: dict[str, Any], *, constraint: str) -> Any:
    """Instruction d'ecriture idempotente sur une cle metier."""
    statement = pg_insert(table).values(values)
    updatable: dict[str, Any] = {
        column: statement.excluded[column] for column in values if column != "id"
    }
    updatable["updated_at"] = func.now()
    return statement.on_conflict_do_update(constraint=constraint, set_=updatable)


def _identified(row_id: UUID, payload: dict[str, Any]) -> dict[str, Any]:
    """Charge utile relue dont l'identifiant est celui de la ligne."""
    return {**payload, "id": str(row_id)}


def _derived_id(kind: str, *parts: str) -> UUID:
    """Identifiant deterministe d'une mesure sans identite propre."""
    return uuid5(NAMESPACE_URL, "hermes:" + ":".join((kind, *parts)))


# ---------------------------------------------------------------------------
# Statistiques segmentees (plan section 17.4)
# ---------------------------------------------------------------------------


class StatisticsDimension(StrEnum):
    """Les quatre segmentations du document, et rien d'autre.

    Ce n'est pas un vocabulaire metier de plus : c'est le choix de la table ou
    la mesure est rangee. Le document nomme quatre axes, il y a quatre valeurs.
    """

    SESSION = "SESSION"
    PAIR = "PAIR"
    SETUP = "SETUP"
    WEEKDAY = "WEEKDAY"


#: Les quatre tables partagent leurs colonnes ; l'union les rend
#: interchangeables pour le typage sans perdre la table reelle a l'execution.
_StatisticsRow = (
    SessionStatisticsRow | PairStatisticsRow | SetupStatisticsRow | WeekdayStatisticsRow
)

_DIMENSION_TABLES: dict[StatisticsDimension, type[_StatisticsRow]] = {
    StatisticsDimension.SESSION: SessionStatisticsRow,
    StatisticsDimension.PAIR: PairStatisticsRow,
    StatisticsDimension.SETUP: SetupStatisticsRow,
    StatisticsDimension.WEEKDAY: WeekdayStatisticsRow,
}

_DIMENSION_TABLE_NAMES: dict[StatisticsDimension, str] = {
    StatisticsDimension.SESSION: "session_statistics",
    StatisticsDimension.PAIR: "pair_statistics",
    StatisticsDimension.SETUP: "setup_statistics",
    StatisticsDimension.WEEKDAY: "weekday_statistics",
}


class SegmentStatisticsRepository(Protocol):
    """Contrat de persistance des esperances par segment."""

    async def save(
        self,
        dimension: StatisticsDimension,
        statistics: SegmentStatistics,
        *,
        computed_for: date,
    ) -> None:
        """Upsert sur `(segment, computed_for)` dans la table de la dimension."""
        ...

    async def save_many(
        self,
        dimension: StatisticsDimension,
        statistics: Sequence[SegmentStatistics],
        *,
        computed_for: date,
    ) -> int: ...

    async def get(
        self, dimension: StatisticsDimension, segment: str, computed_for: date
    ) -> SegmentStatistics | None: ...

    async def list_for(
        self, dimension: StatisticsDimension, computed_for: date
    ) -> list[SegmentStatistics]:
        """Tous les segments d'une dimension pour une journee de reference."""
        ...

    async def list_history(
        self, dimension: StatisticsDimension, segment: str, *, start: date, end: date
    ) -> list[SegmentStatistics]: ...


def _statistics_values(
    dimension: StatisticsDimension, statistics: SegmentStatistics, *, computed_for: date
) -> dict[str, Any]:
    return {
        "id": _derived_id(
            "segment-statistics",
            dimension.value,
            statistics.segment,
            computed_for.isoformat(),
        ),
        "segment": statistics.segment,
        "computed_for": computed_for,
        "sample_size": statistics.sample_size,
        "expectancy_r": statistics.expectancy_r,
        "win_rate": statistics.win_rate,
        "total_r": statistics.total_r,
        "max_drawdown_r": statistics.max_drawdown_r,
        "confidence_low": statistics.confidence_low,
        "confidence_high": statistics.confidence_high,
        "payload": statistics.model_dump(mode="json"),
    }


class PostgresSegmentStatisticsRepository:
    """Implementation PostgreSQL de `SegmentStatisticsRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(
        self,
        dimension: StatisticsDimension,
        statistics: SegmentStatistics,
        *,
        computed_for: date,
    ) -> None:
        await self._session.execute(self._statement(dimension, statistics, computed_for))
        await self._session.commit()

    async def save_many(
        self,
        dimension: StatisticsDimension,
        statistics: Sequence[SegmentStatistics],
        *,
        computed_for: date,
    ) -> int:
        if not statistics:
            return 0
        for item in statistics:
            await self._session.execute(self._statement(dimension, item, computed_for))
        await self._session.commit()
        return len(statistics)

    async def get(
        self, dimension: StatisticsDimension, segment: str, computed_for: date
    ) -> SegmentStatistics | None:
        # Seule la charge utile est lue : la mesure se relit par son contrat,
        # les colonnes n'existent que pour chercher et contraindre.
        table = _DIMENSION_TABLES[dimension]
        statement = select(table.payload).where(
            table.segment == segment, table.computed_for == computed_for
        )
        payload = (await self._session.scalars(statement)).first()
        return SegmentStatistics.model_validate(payload) if payload is not None else None

    async def list_for(
        self, dimension: StatisticsDimension, computed_for: date
    ) -> list[SegmentStatistics]:
        table = _DIMENSION_TABLES[dimension]
        statement = (
            select(table.payload).where(table.computed_for == computed_for).order_by(table.segment)
        )
        payloads = (await self._session.scalars(statement)).all()
        return [SegmentStatistics.model_validate(payload) for payload in payloads]

    async def list_history(
        self, dimension: StatisticsDimension, segment: str, *, start: date, end: date
    ) -> list[SegmentStatistics]:
        table = _DIMENSION_TABLES[dimension]
        statement = (
            select(table.payload)
            .where(
                table.segment == segment,
                table.computed_for >= start,
                table.computed_for <= end,
            )
            .order_by(table.computed_for)
        )
        payloads = (await self._session.scalars(statement)).all()
        return [SegmentStatistics.model_validate(payload) for payload in payloads]

    def _statement(
        self, dimension: StatisticsDimension, statistics: SegmentStatistics, computed_for: date
    ) -> Any:
        table_name = _DIMENSION_TABLE_NAMES[dimension]
        return _upsert(
            _DIMENSION_TABLES[dimension],
            _statistics_values(dimension, statistics, computed_for=computed_for),
            constraint=f"uq_{table_name}_segment_computed_for",
        )


class InMemorySegmentStatisticsRepository:
    """Implementation en memoire, meme cle `(dimension, segment, journee)`."""

    def __init__(self) -> None:
        self._statistics: dict[tuple[StatisticsDimension, str, date], SegmentStatistics] = {}

    async def save(
        self,
        dimension: StatisticsDimension,
        statistics: SegmentStatistics,
        *,
        computed_for: date,
    ) -> None:
        self._statistics[(dimension, statistics.segment, computed_for)] = statistics

    async def save_many(
        self,
        dimension: StatisticsDimension,
        statistics: Sequence[SegmentStatistics],
        *,
        computed_for: date,
    ) -> int:
        for item in statistics:
            await self.save(dimension, item, computed_for=computed_for)
        return len(statistics)

    async def get(
        self, dimension: StatisticsDimension, segment: str, computed_for: date
    ) -> SegmentStatistics | None:
        return self._statistics.get((dimension, segment, computed_for))

    async def list_for(
        self, dimension: StatisticsDimension, computed_for: date
    ) -> list[SegmentStatistics]:
        selected = [
            statistics
            for (axis, _, day), statistics in self._statistics.items()
            if axis is dimension and day == computed_for
        ]
        return sorted(selected, key=lambda statistics: statistics.segment)

    async def list_history(
        self, dimension: StatisticsDimension, segment: str, *, start: date, end: date
    ) -> list[SegmentStatistics]:
        selected = [
            (day, statistics)
            for (axis, name, day), statistics in self._statistics.items()
            if axis is dimension and name == segment and start <= day <= end
        ]
        return [statistics for _, statistics in sorted(selected, key=lambda item: item[0])]

    def __len__(self) -> int:
        return len(self._statistics)


# ---------------------------------------------------------------------------
# Regulateur statistique de risque (plan sections 11.6 et 17.3)
# ---------------------------------------------------------------------------


class RegulatorRepository(Protocol):
    """Contrat de persistance du regulateur.

    Une ligne par journee, comme le Risk Engine : `unique(trading_date)`. Le
    regulateur ne touche qu'au multiplicateur de risque, jamais a la strategie.
    """

    async def save(self, state: RiskRegulatorState) -> None: ...

    async def get(self, trading_date: date) -> RiskRegulatorState | None: ...

    async def latest_before(self, trading_date: date) -> RiskRegulatorState | None: ...


def _regulator_values(state: RiskRegulatorState) -> dict[str, Any]:
    return {
        "id": state.id,
        "trading_date": state.trading_date,
        "state": state.state.value,
        "multiplier": state.multiplier,
        "reason": state.reason,
        "evaluated_at": state.evaluated_at,
        "payload": state.model_dump(mode="json"),
    }


class PostgresRegulatorRepository:
    """Implementation PostgreSQL de `RegulatorRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, state: RiskRegulatorState) -> None:
        await self._session.execute(
            _upsert(
                RiskRegulatorStateRow,
                _regulator_values(state),
                constraint="uq_risk_regulator_states_trading_date",
            )
        )
        await self._session.commit()

    async def get(self, trading_date: date) -> RiskRegulatorState | None:
        statement = select(RiskRegulatorStateRow).where(
            RiskRegulatorStateRow.trading_date == trading_date
        )
        row = (await self._session.scalars(statement)).first()
        return RiskRegulatorState.model_validate(_identified(row.id, row.payload)) if row else None

    async def latest_before(self, trading_date: date) -> RiskRegulatorState | None:
        statement = (
            select(RiskRegulatorStateRow)
            .where(RiskRegulatorStateRow.trading_date < trading_date)
            .order_by(RiskRegulatorStateRow.trading_date.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return RiskRegulatorState.model_validate(_identified(row.id, row.payload)) if row else None


class InMemoryRegulatorRepository:
    """Implementation en memoire, meme unicite par journee."""

    def __init__(self) -> None:
        self._states: dict[date, RiskRegulatorState] = {}

    async def save(self, state: RiskRegulatorState) -> None:
        self._states[state.trading_date] = state

    async def get(self, trading_date: date) -> RiskRegulatorState | None:
        return self._states.get(trading_date)

    async def latest_before(self, trading_date: date) -> RiskRegulatorState | None:
        earlier = [day for day in self._states if day < trading_date]
        return self._states[max(earlier)] if earlier else None

    def __len__(self) -> int:
        return len(self._states)


# ---------------------------------------------------------------------------
# Revue hebdomadaire (plan section 17.5)
# ---------------------------------------------------------------------------


class WeeklyReviewRepository(Protocol):
    """Contrat de persistance de la revue du vendredi.

    `unique(week_start)` : une semaine n'a qu'une revue, sinon le biais de fond
    de la semaine suivante aurait deux sources.
    """

    async def save(self, review: WeeklyReview) -> None: ...

    async def get(self, week_start: date) -> WeeklyReview | None: ...

    async def list_recent(self, limit: int = 12) -> list[WeeklyReview]: ...


def _weekly_values(review: WeeklyReview) -> dict[str, Any]:
    return {
        "id": review.id,
        "week_start": review.week_start,
        "week_end": review.week_end,
        "brier_score": review.brier_score,
        "quality_score_drift": review.quality_score_drift,
        "approved_by": review.approved_by,
        "generated_at": review.generated_at,
        "payload": review.model_dump(mode="json"),
    }


class PostgresWeeklyReviewRepository:
    """Implementation PostgreSQL de `WeeklyReviewRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, review: WeeklyReview) -> None:
        await self._session.execute(
            _upsert(
                WeeklyReviewRow,
                _weekly_values(review),
                constraint="uq_weekly_reviews_week_start",
            )
        )
        await self._session.commit()

    async def get(self, week_start: date) -> WeeklyReview | None:
        statement = select(WeeklyReviewRow).where(WeeklyReviewRow.week_start == week_start)
        row = (await self._session.scalars(statement)).first()
        return WeeklyReview.model_validate(_identified(row.id, row.payload)) if row else None

    async def list_recent(self, limit: int = 12) -> list[WeeklyReview]:
        statement = select(WeeklyReviewRow).order_by(WeeklyReviewRow.week_start.desc()).limit(limit)
        rows = (await self._session.scalars(statement)).all()
        return [WeeklyReview.model_validate(_identified(row.id, row.payload)) for row in rows]


class InMemoryWeeklyReviewRepository:
    """Implementation en memoire, meme unicite par semaine."""

    def __init__(self) -> None:
        self._reviews: dict[date, WeeklyReview] = {}

    async def save(self, review: WeeklyReview) -> None:
        self._reviews[review.week_start] = review

    async def get(self, week_start: date) -> WeeklyReview | None:
        return self._reviews.get(week_start)

    async def list_recent(self, limit: int = 12) -> list[WeeklyReview]:
        ordered = sorted(self._reviews.values(), key=lambda review: review.week_start, reverse=True)
        return ordered[:limit]

    def __len__(self) -> int:
        return len(self._reviews)


# ---------------------------------------------------------------------------
# Calibration des confiances (plan section 6.13)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CalibrationRecord:
    """Mesure de calibration d'un perimetre, a un instant donne.

    `brier_score` vaut `None` **si et seulement si** l'echantillon est vide :
    la construction le refuse autrement, et la base porte la meme contrainte.

    `mean_predicted` et `mean_observed` disent, cote a cote, la confiance
    annoncee et la frequence reelle — c'est l'ecart entre les deux qui motive
    la compression de confiance du document.
    """

    scope: str
    computed_at: datetime
    sample_size: int
    brier_score: Decimal | None
    engine_version: str
    mean_predicted: Decimal | None = None
    mean_observed: Decimal | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if self.sample_size < 0:
            msg = f"echantillon negatif : {self.sample_size}"
            raise ValueError(msg)
        if (self.sample_size == 0) is not (self.brier_score is None):
            msg = (
                "calibration incoherente : un score de Brier n'existe qu'avec un "
                "echantillon, et zero est le score parfait — jamais un defaut"
            )
            raise ValueError(msg)
        for label, value in (
            ("mean_predicted", self.mean_predicted),
            ("mean_observed", self.mean_observed),
        ):
            if value is not None and not Decimal(0) <= value <= Decimal(1):
                msg = f"{label} hors [0, 1] : {value}"
                raise ValueError(msg)


class CalibrationRepository(Protocol):
    """Contrat de persistance des mesures de calibration."""

    async def save(self, record: CalibrationRecord) -> None:
        """Upsert sur `(scope, computed_at)`."""
        ...

    async def latest(self, scope: str) -> CalibrationRecord | None: ...

    async def list_recent(self, scope: str, limit: int = 50) -> list[CalibrationRecord]: ...


def _calibration_values(record: CalibrationRecord) -> dict[str, Any]:
    return {
        "id": _derived_id("calibration", record.scope, record.computed_at.isoformat()),
        "scope": record.scope,
        "computed_at": record.computed_at,
        "sample_size": record.sample_size,
        "brier_score": record.brier_score,
        "mean_predicted": record.mean_predicted,
        "mean_observed": record.mean_observed,
        "engine_version": record.engine_version,
        "notes": record.notes,
    }


def _calibration_to_domain(row: CalibrationSnapshotRow) -> CalibrationRecord:
    return CalibrationRecord(
        scope=row.scope,
        computed_at=row.computed_at,
        sample_size=row.sample_size,
        brier_score=row.brier_score,
        engine_version=row.engine_version,
        mean_predicted=row.mean_predicted,
        mean_observed=row.mean_observed,
        notes=row.notes,
    )


class PostgresCalibrationRepository:
    """Implementation PostgreSQL de `CalibrationRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, record: CalibrationRecord) -> None:
        await self._session.execute(
            _upsert(
                CalibrationSnapshotRow,
                _calibration_values(record),
                constraint="uq_calibration_snapshots_scope_computed_at",
            )
        )
        await self._session.commit()

    async def latest(self, scope: str) -> CalibrationRecord | None:
        statement = (
            select(CalibrationSnapshotRow)
            .where(CalibrationSnapshotRow.scope == scope)
            .order_by(CalibrationSnapshotRow.computed_at.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return _calibration_to_domain(row) if row is not None else None

    async def list_recent(self, scope: str, limit: int = 50) -> list[CalibrationRecord]:
        statement = (
            select(CalibrationSnapshotRow)
            .where(CalibrationSnapshotRow.scope == scope)
            .order_by(CalibrationSnapshotRow.computed_at.desc())
            .limit(limit)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_calibration_to_domain(row) for row in rows]


class InMemoryCalibrationRepository:
    """Implementation en memoire, meme cle `(scope, instant)`."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, datetime], CalibrationRecord] = {}

    async def save(self, record: CalibrationRecord) -> None:
        self._records[(record.scope, record.computed_at)] = record

    async def latest(self, scope: str) -> CalibrationRecord | None:
        records = await self.list_recent(scope, limit=1)
        return records[0] if records else None

    async def list_recent(self, scope: str, limit: int = 50) -> list[CalibrationRecord]:
        selected = [record for (name, _), record in self._records.items() if name == scope]
        ordered = sorted(selected, key=lambda record: record.computed_at, reverse=True)
        return ordered[:limit]

    def __len__(self) -> int:
        return len(self._records)


__all__ = [
    "CalibrationRecord",
    "CalibrationRepository",
    "InMemoryCalibrationRepository",
    "InMemoryRegulatorRepository",
    "InMemorySegmentStatisticsRepository",
    "InMemoryWeeklyReviewRepository",
    "PostgresCalibrationRepository",
    "PostgresRegulatorRepository",
    "PostgresSegmentStatisticsRepository",
    "PostgresWeeklyReviewRepository",
    "RegulatorRepository",
    "SegmentStatisticsRepository",
    "StatisticsDimension",
    "WeeklyReviewRepository",
]
