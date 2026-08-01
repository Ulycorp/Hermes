"""Persistance de la journee de trading et de sa routine (plan section 4).

Sept depots, une regle commune : **l'identite metier est portee par la base**,
pas par le code appelant. La journee est identifiee par sa date, le brief et
la watchlist par leur journee, le driver par son debut de validite. Rejouer
une construction ne cree donc jamais un second objet — c'est la meme garantie
que `deduplication_key` donne a l'Event Bus.

Chaque ligne porte, a cote de ses colonnes indexees, le contrat complet
serialise (`payload`). La relecture repasse par ce contrat plutot que par une
reconstruction champ par champ : une journee reste lisible des mois plus tard
meme si un modele gagne un champ entre-temps (plan section 4.11).

Une seule exception a la relecture litterale : l'identifiant. Il est repris de
la **ligne**, jamais du payload, pour qu'une entite reconstruite au reset de
23h00 conserve l'identifiant auquel les autres tables se referent deja.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models import (
    AsiaSessionSummary,
    BackgroundBias,
    ConditionalPlan,
    CurrencyIntradayScore,
    DailyPlanReview,
    DailyRoutineState,
    DailyWatchlist,
    DriverOfDay,
    MorningBrief,
    NoTradeDecision,
    Pair,
    TradingDay,
    WatchlistEntry,
)
from infrastructure.db.base import Base
from infrastructure.db.models import (
    AsiaSessionSummaryRow,
    BackgroundBiasRow,
    ConditionalPlanRow,
    CurrencyIntradayScoreRow,
    DailyPlanReviewRow,
    DailyRoutineRow,
    DailyWatchlistRow,
    DriverOfDayRow,
    MorningBriefRow,
    NoTradeDecisionRow,
    TradingDayRow,
    WatchlistEntryRow,
)

# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def _upsert(table: type[Base], values: dict[str, Any], *, constraint: str) -> Any:
    """Instruction d'ecriture idempotente sur une cle metier.

    `id` est exclu de la mise a jour : il reste le substitut stable auquel les
    autres tables se referent, tandis que l'identite metier est celle que
    porte la contrainte d'unicite.
    """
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
    """Identifiant deterministe d'un objet sans identite propre.

    Les contrats sans `id` (entree de watchlist, score de devise, biais de
    fond) sont des valeurs : deux calculs identiques doivent produire la meme
    ligne, donc le meme identifiant.
    """
    return uuid5(NAMESPACE_URL, "hermes:" + ":".join((kind, *parts)))


# ---------------------------------------------------------------------------
# Journee de trading (plan section 4.3)
# ---------------------------------------------------------------------------


class TradingDayRepository(Protocol):
    """Contrat de persistance de la journee logique."""

    async def save(self, day: TradingDay) -> None:
        """Upsert sur `trading_date`."""
        ...

    async def get(self, trading_date: date) -> TradingDay | None: ...

    async def latest_before(self, trading_date: date) -> TradingDay | None:
        """Journee ouverte la plus recente avant la date donnee."""
        ...

    async def list_between(self, start: date, end: date) -> list[TradingDay]: ...


def _trading_day_values(day: TradingDay) -> dict[str, Any]:
    return {
        "id": day.id,
        "trading_date": day.trading_date,
        "starts_at_utc": day.starts_at_utc,
        "ends_at_utc": day.ends_at_utc,
        "status": day.status.value,
        "routine_version": day.routine_version,
        "risk_state_id": day.risk_state_id,
        "brief_id": day.brief_id,
        "blocked_reason": day.blocked_reason,
        "closed_at": day.closed_at,
        "payload": day.model_dump(mode="json"),
    }


def _trading_day_to_domain(row: TradingDayRow) -> TradingDay:
    return TradingDay.model_validate(_identified(row.id, row.payload))


class PostgresTradingDayRepository:
    """Implementation PostgreSQL de `TradingDayRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, day: TradingDay) -> None:
        await self._session.execute(
            _upsert(
                TradingDayRow,
                _trading_day_values(day),
                constraint="uq_trading_days_trading_date",
            )
        )
        await self._session.commit()

    async def get(self, trading_date: date) -> TradingDay | None:
        statement = select(TradingDayRow).where(TradingDayRow.trading_date == trading_date)
        row = (await self._session.scalars(statement)).first()
        return _trading_day_to_domain(row) if row is not None else None

    async def latest_before(self, trading_date: date) -> TradingDay | None:
        statement = (
            select(TradingDayRow)
            .where(TradingDayRow.trading_date < trading_date)
            .order_by(TradingDayRow.trading_date.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return _trading_day_to_domain(row) if row is not None else None

    async def list_between(self, start: date, end: date) -> list[TradingDay]:
        statement = (
            select(TradingDayRow)
            .where(TradingDayRow.trading_date >= start, TradingDayRow.trading_date <= end)
            .order_by(TradingDayRow.trading_date)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_trading_day_to_domain(row) for row in rows]


class InMemoryTradingDayRepository:
    """Implementation en memoire, meme contrat (tests, scripts)."""

    def __init__(self) -> None:
        self._days: dict[date, TradingDay] = {}

    async def save(self, day: TradingDay) -> None:
        self._days[day.trading_date] = day

    async def get(self, trading_date: date) -> TradingDay | None:
        return self._days.get(trading_date)

    async def latest_before(self, trading_date: date) -> TradingDay | None:
        earlier = [day for day in self._days if day < trading_date]
        return self._days[max(earlier)] if earlier else None

    async def list_between(self, start: date, end: date) -> list[TradingDay]:
        selected = [day for key, day in self._days.items() if start <= key <= end]
        return sorted(selected, key=lambda day: day.trading_date)

    def __len__(self) -> int:
        return len(self._days)


# ---------------------------------------------------------------------------
# Machine de routine (plan section 12.2)
# ---------------------------------------------------------------------------


class RoutineStateRepository(Protocol):
    """Contrat de persistance de l'avancement de la journee."""

    async def save(self, state: DailyRoutineState) -> None:
        """Upsert sur `trading_day_id` : la journee n'a qu'une machine."""
        ...

    async def get(self, trading_day_id: UUID) -> DailyRoutineState | None: ...

    async def get_for_date(self, trading_date: date) -> DailyRoutineState | None: ...


def _routine_values(state: DailyRoutineState) -> dict[str, Any]:
    return {
        "id": state.id,
        "trading_day_id": state.trading_day_id,
        "trading_date": state.trading_date,
        "state": state.state.value,
        "phase": state.phase.value,
        "entered_at": state.entered_at,
        "failure_reason": state.failure_reason,
        "payload": state.model_dump(mode="json"),
    }


def _routine_to_domain(row: DailyRoutineRow) -> DailyRoutineState:
    return DailyRoutineState.model_validate(_identified(row.id, row.payload))


class PostgresRoutineStateRepository:
    """Implementation PostgreSQL de `RoutineStateRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, state: DailyRoutineState) -> None:
        await self._session.execute(
            _upsert(
                DailyRoutineRow,
                _routine_values(state),
                constraint="uq_daily_routines_trading_day_id",
            )
        )
        await self._session.commit()

    async def get(self, trading_day_id: UUID) -> DailyRoutineState | None:
        statement = select(DailyRoutineRow).where(DailyRoutineRow.trading_day_id == trading_day_id)
        row = (await self._session.scalars(statement)).first()
        return _routine_to_domain(row) if row is not None else None

    async def get_for_date(self, trading_date: date) -> DailyRoutineState | None:
        statement = select(DailyRoutineRow).where(DailyRoutineRow.trading_date == trading_date)
        row = (await self._session.scalars(statement)).first()
        return _routine_to_domain(row) if row is not None else None


class InMemoryRoutineStateRepository:
    """Implementation en memoire, meme contrat."""

    def __init__(self) -> None:
        self._states: dict[UUID, DailyRoutineState] = {}

    async def save(self, state: DailyRoutineState) -> None:
        self._states[state.trading_day_id] = state

    async def get(self, trading_day_id: UUID) -> DailyRoutineState | None:
        return self._states.get(trading_day_id)

    async def get_for_date(self, trading_date: date) -> DailyRoutineState | None:
        return next(
            (state for state in self._states.values() if state.trading_date == trading_date), None
        )

    def __len__(self) -> int:
        return len(self._states)


# ---------------------------------------------------------------------------
# Morning Brief et ses entrees (plan sections 4.4, 4.5, 6.3 a 6.5)
# ---------------------------------------------------------------------------


class MorningBriefRepository(Protocol):
    """Contrat du brief **et de la matiere dont il est fait**.

    Recap asiatique, driver, scores par devise et biais de fond ne sont pas
    des sujets independants : ce sont les entrees du rituel de 07h00, ecrites
    et relues ensemble (plan section 7). Les separer en quatre depots ferait
    payer une coordination sans rien garantir de plus.
    """

    async def save_brief(self, brief: MorningBrief) -> None: ...

    async def get_brief(self, trading_day_id: UUID) -> MorningBrief | None: ...

    async def get_brief_for_date(self, trading_date: date) -> MorningBrief | None: ...

    async def save_asia_summary(self, summary: AsiaSessionSummary) -> None: ...

    async def get_asia_summary(self, trading_day_id: UUID) -> AsiaSessionSummary | None: ...

    async def save_driver(self, driver: DriverOfDay) -> None: ...

    async def list_drivers(self, trading_day_id: UUID) -> list[DriverOfDay]: ...

    async def driver_at(self, trading_day_id: UUID, at: datetime) -> DriverOfDay | None:
        """Driver en vigueur a un instant donne, `None` si aucun ne l'etait."""
        ...

    async def save_scores(self, scores: Sequence[CurrencyIntradayScore]) -> int: ...

    async def list_scores(
        self,
        currency: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[CurrencyIntradayScore]: ...

    async def save_background_bias(self, bias: BackgroundBias) -> None: ...

    async def background_bias_at(self, currency: str, at: datetime) -> BackgroundBias | None:
        """Biais valide a l'instant donne, `None` s'il n'y en a pas.

        `None` se lit « biais inconnu », jamais « biais neutre » : l'absence de
        veto ne vaut pas feu vert (plan section 6.3).
        """
        ...

    async def list_background_biases(self, at: datetime) -> list[BackgroundBias]: ...


def _brief_values(brief: MorningBrief) -> dict[str, Any]:
    return {
        "id": brief.id,
        "trading_day_id": brief.trading_day_id,
        "trading_date": brief.trading_date,
        "asia_summary_id": brief.asia_summary_id,
        "driver_of_day_id": brief.driver_of_day_id,
        "watchlist_id": brief.watchlist_id,
        "generated_at": brief.generated_at,
        "validated_by_hermes_at": brief.validated_by_hermes_at,
        "payload": brief.model_dump(mode="json"),
    }


def _asia_values(summary: AsiaSessionSummary) -> dict[str, Any]:
    return {
        "id": summary.id,
        "trading_day_id": summary.trading_day_id,
        "trading_date": summary.trading_date,
        "observed_from": summary.observed_from,
        "observed_to": summary.observed_to,
        "payload": summary.model_dump(mode="json"),
    }


def _driver_values(driver: DriverOfDay) -> dict[str, Any]:
    return {
        "id": driver.id,
        "trading_day_id": driver.trading_day_id,
        "trading_date": driver.trading_date,
        "driver_type": driver.driver_type.value,
        "summary": driver.summary,
        # La confiance est un flottant dans le contrat ; elle est convertie par
        # sa representation textuelle pour ne pas propager en base l'erreur
        # binaire du flottant.
        "confidence": Decimal(str(driver.confidence)),
        "valid_from": driver.valid_from,
        "expires_at": driver.expires_at,
        "payload": driver.model_dump(mode="json"),
    }


def _score_values(score: CurrencyIntradayScore) -> dict[str, Any]:
    return {
        "id": _derived_id("currency-score", score.currency, score.computed_at.isoformat()),
        "currency": score.currency,
        "computed_at": score.computed_at,
        "event_score": score.event_score,
        "tactical_score": score.tactical_score,
        "event_score_delta": score.event_score_delta,
        "tactical_score_delta": score.tactical_score_delta,
        "decayed_at": score.decayed_at,
        "event_score_decayed": score.event_score_decayed,
        "tactical_score_decayed": score.tactical_score_decayed,
        "data_quality": score.data_quality.value,
        "payload": score.model_dump(mode="json"),
    }


def _bias_values(bias: BackgroundBias) -> dict[str, Any]:
    return {
        "id": _derived_id("background-bias", bias.currency, bias.updated_at.isoformat()),
        "currency": bias.currency,
        "direction": bias.direction.value,
        "veto": bias.veto.value,
        "updated_at_utc": bias.updated_at,
        "valid_until": bias.valid_until,
        "rationale": bias.rationale,
        "payload": bias.model_dump(mode="json"),
    }


class PostgresMorningBriefRepository:
    """Implementation PostgreSQL de `MorningBriefRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_brief(self, brief: MorningBrief) -> None:
        await self._session.execute(
            _upsert(
                MorningBriefRow,
                _brief_values(brief),
                constraint="uq_morning_briefs_trading_day_id",
            )
        )
        await self._session.commit()

    async def get_brief(self, trading_day_id: UUID) -> MorningBrief | None:
        statement = select(MorningBriefRow).where(MorningBriefRow.trading_day_id == trading_day_id)
        row = (await self._session.scalars(statement)).first()
        return MorningBrief.model_validate(_identified(row.id, row.payload)) if row else None

    async def get_brief_for_date(self, trading_date: date) -> MorningBrief | None:
        statement = select(MorningBriefRow).where(MorningBriefRow.trading_date == trading_date)
        row = (await self._session.scalars(statement)).first()
        return MorningBrief.model_validate(_identified(row.id, row.payload)) if row else None

    async def save_asia_summary(self, summary: AsiaSessionSummary) -> None:
        await self._session.execute(
            _upsert(
                AsiaSessionSummaryRow,
                _asia_values(summary),
                constraint="uq_asia_session_summaries_trading_day_id",
            )
        )
        await self._session.commit()

    async def get_asia_summary(self, trading_day_id: UUID) -> AsiaSessionSummary | None:
        statement = select(AsiaSessionSummaryRow).where(
            AsiaSessionSummaryRow.trading_day_id == trading_day_id
        )
        row = (await self._session.scalars(statement)).first()
        return AsiaSessionSummary.model_validate(_identified(row.id, row.payload)) if row else None

    async def save_driver(self, driver: DriverOfDay) -> None:
        await self._session.execute(
            _upsert(
                DriverOfDayRow,
                _driver_values(driver),
                constraint="uq_drivers_of_day_trading_day_id_valid_from",
            )
        )
        await self._session.commit()

    async def list_drivers(self, trading_day_id: UUID) -> list[DriverOfDay]:
        statement = (
            select(DriverOfDayRow)
            .where(DriverOfDayRow.trading_day_id == trading_day_id)
            .order_by(DriverOfDayRow.valid_from)
        )
        rows = (await self._session.scalars(statement)).all()
        return [DriverOfDay.model_validate(_identified(row.id, row.payload)) for row in rows]

    async def driver_at(self, trading_day_id: UUID, at: datetime) -> DriverOfDay | None:
        statement = (
            select(DriverOfDayRow)
            .where(
                DriverOfDayRow.trading_day_id == trading_day_id,
                DriverOfDayRow.valid_from <= at,
            )
            .order_by(DriverOfDayRow.valid_from.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        if row is None:
            return None
        driver = DriverOfDay.model_validate(_identified(row.id, row.payload))
        return driver if driver.expires_at is None or driver.expires_at > at else None

    async def save_scores(self, scores: Sequence[CurrencyIntradayScore]) -> int:
        if not scores:
            return 0
        for score in scores:
            await self._session.execute(
                _upsert(
                    CurrencyIntradayScoreRow,
                    _score_values(score),
                    constraint="uq_currency_intraday_scores_currency_computed_at",
                )
            )
        await self._session.commit()
        return len(scores)

    async def list_scores(
        self,
        currency: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[CurrencyIntradayScore]:
        statement = select(CurrencyIntradayScoreRow).where(
            CurrencyIntradayScoreRow.currency == currency
        )
        if since is not None:
            statement = statement.where(CurrencyIntradayScoreRow.computed_at >= since)
        if until is not None:
            statement = statement.where(CurrencyIntradayScoreRow.computed_at <= until)
        statement = statement.order_by(CurrencyIntradayScoreRow.computed_at)
        rows = (await self._session.scalars(statement)).all()
        return [CurrencyIntradayScore.model_validate(row.payload) for row in rows]

    async def save_background_bias(self, bias: BackgroundBias) -> None:
        await self._session.execute(
            _upsert(
                BackgroundBiasRow,
                _bias_values(bias),
                constraint="uq_background_biases_currency_updated_at_utc",
            )
        )
        await self._session.commit()

    async def background_bias_at(self, currency: str, at: datetime) -> BackgroundBias | None:
        statement = (
            select(BackgroundBiasRow)
            .where(
                BackgroundBiasRow.currency == currency,
                BackgroundBiasRow.updated_at_utc <= at,
                BackgroundBiasRow.valid_until > at,
            )
            .order_by(BackgroundBiasRow.updated_at_utc.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return BackgroundBias.model_validate(row.payload) if row is not None else None

    async def list_background_biases(self, at: datetime) -> list[BackgroundBias]:
        statement = (
            select(BackgroundBiasRow)
            .where(BackgroundBiasRow.updated_at_utc <= at, BackgroundBiasRow.valid_until > at)
            .order_by(BackgroundBiasRow.currency, BackgroundBiasRow.updated_at_utc.desc())
        )
        rows = (await self._session.scalars(statement)).all()
        seen: set[str] = set()
        biases: list[BackgroundBias] = []
        for row in rows:
            if row.currency in seen:
                continue
            seen.add(row.currency)
            biases.append(BackgroundBias.model_validate(row.payload))
        return biases


class InMemoryMorningBriefRepository:
    """Implementation en memoire, memes cles d'idempotence."""

    def __init__(self) -> None:
        self._briefs: dict[UUID, MorningBrief] = {}
        self._summaries: dict[UUID, AsiaSessionSummary] = {}
        self._drivers: dict[tuple[UUID, datetime], DriverOfDay] = {}
        self._scores: dict[tuple[str, datetime], CurrencyIntradayScore] = {}
        self._biases: dict[tuple[str, datetime], BackgroundBias] = {}

    async def save_brief(self, brief: MorningBrief) -> None:
        self._briefs[brief.trading_day_id] = brief

    async def get_brief(self, trading_day_id: UUID) -> MorningBrief | None:
        return self._briefs.get(trading_day_id)

    async def get_brief_for_date(self, trading_date: date) -> MorningBrief | None:
        return next(
            (brief for brief in self._briefs.values() if brief.trading_date == trading_date), None
        )

    async def save_asia_summary(self, summary: AsiaSessionSummary) -> None:
        self._summaries[summary.trading_day_id] = summary

    async def get_asia_summary(self, trading_day_id: UUID) -> AsiaSessionSummary | None:
        return self._summaries.get(trading_day_id)

    async def save_driver(self, driver: DriverOfDay) -> None:
        self._drivers[(driver.trading_day_id, driver.valid_from)] = driver

    async def list_drivers(self, trading_day_id: UUID) -> list[DriverOfDay]:
        selected = [driver for (day, _), driver in self._drivers.items() if day == trading_day_id]
        return sorted(selected, key=lambda driver: driver.valid_from)

    async def driver_at(self, trading_day_id: UUID, at: datetime) -> DriverOfDay | None:
        candidates = [
            driver for driver in await self.list_drivers(trading_day_id) if driver.valid_from <= at
        ]
        if not candidates:
            return None
        driver = candidates[-1]
        return driver if driver.expires_at is None or driver.expires_at > at else None

    async def save_scores(self, scores: Sequence[CurrencyIntradayScore]) -> int:
        for score in scores:
            self._scores[(score.currency, score.computed_at)] = score
        return len(scores)

    async def list_scores(
        self,
        currency: str,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[CurrencyIntradayScore]:
        selected = [
            score
            for (code, computed_at), score in self._scores.items()
            if code == currency
            and (since is None or computed_at >= since)
            and (until is None or computed_at <= until)
        ]
        return sorted(selected, key=lambda score: score.computed_at)

    async def save_background_bias(self, bias: BackgroundBias) -> None:
        self._biases[(bias.currency, bias.updated_at)] = bias

    async def background_bias_at(self, currency: str, at: datetime) -> BackgroundBias | None:
        valid = [
            bias
            for (code, _), bias in self._biases.items()
            if code == currency and bias.is_valid_at(at)
        ]
        return max(valid, key=lambda bias: bias.updated_at) if valid else None

    async def list_background_biases(self, at: datetime) -> list[BackgroundBias]:
        currencies = sorted({code for code, _ in self._biases})
        biases = [await self.background_bias_at(code, at) for code in currencies]
        return [bias for bias in biases if bias is not None]

    def __len__(self) -> int:
        return len(self._briefs)


# ---------------------------------------------------------------------------
# Watchlist verrouillee (plan sections 4.6 et 7.6)
# ---------------------------------------------------------------------------


class WatchlistRepository(Protocol):
    """Contrat de la watchlist du jour et de ses entrees.

    La watchlist s'ecrit **entiere** : il n'existe volontairement pas de
    methode qui modifie une entree seule. Un statut qui change est une nouvelle
    version de la liste, ce qui garde la table fille et la liste d'accord par
    construction — et rend visible toute modification apres verrouillage.
    """

    async def save(self, watchlist: DailyWatchlist) -> None: ...

    async def get(self, trading_day_id: UUID) -> DailyWatchlist | None: ...

    async def get_for_date(self, trading_date: date) -> DailyWatchlist | None: ...

    async def get_entry(self, trading_day_id: UUID, pair: Pair) -> WatchlistEntry | None:
        """Entree d'une paire, `None` si la paire n'etait pas surveillee."""
        ...

    async def list_entries(self, trading_day_id: UUID) -> list[WatchlistEntry]: ...


def _watchlist_values(watchlist: DailyWatchlist) -> dict[str, Any]:
    return {
        "id": watchlist.id,
        "trading_day_id": watchlist.trading_day_id,
        "trading_date": watchlist.trading_date,
        "entry_count": len(watchlist.entries),
        "locked_at": watchlist.locked_at,
        "change_reason": watchlist.change_reason,
        "changed_at": watchlist.changed_at,
        "payload": watchlist.model_dump(mode="json"),
    }


def _entry_values(entry: WatchlistEntry, *, watchlist: DailyWatchlist) -> dict[str, Any]:
    pair = str(entry.pair)
    return {
        "id": _derived_id("watchlist-entry", str(watchlist.trading_day_id), pair),
        "watchlist_id": watchlist.id,
        "trading_day_id": watchlist.trading_day_id,
        "trading_date": watchlist.trading_date,
        "pair": pair,
        "rank": entry.rank,
        "liquidity_tier": entry.liquidity_tier,
        "driver_alignment": entry.driver_alignment,
        "reason": entry.reason,
        "conditional_plan_id": entry.conditional_plan_id,
        "status": entry.status.value,
        "allowed_sessions": {"values": [s.value for s in entry.allowed_sessions]},
        "payload": entry.model_dump(mode="json"),
    }


class PostgresWatchlistRepository:
    """Implementation PostgreSQL de `WatchlistRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, watchlist: DailyWatchlist) -> None:
        await self._session.execute(
            _upsert(
                DailyWatchlistRow,
                _watchlist_values(watchlist),
                constraint="uq_daily_watchlists_trading_day_id",
            )
        )
        pairs = [str(entry.pair) for entry in watchlist.entries]
        for entry in watchlist.entries:
            await self._session.execute(
                _upsert(
                    WatchlistEntryRow,
                    _entry_values(entry, watchlist=watchlist),
                    constraint="uq_watchlist_entries_trading_day_id_pair",
                )
            )
        # Une paire retiree de la liste disparait de la table fille : laisser
        # trainer une entree orpheline ferait croire qu'elle etait surveillee.
        await self._session.execute(
            delete(WatchlistEntryRow).where(
                WatchlistEntryRow.trading_day_id == watchlist.trading_day_id,
                WatchlistEntryRow.pair.notin_(pairs),
            )
        )
        await self._session.commit()

    async def get(self, trading_day_id: UUID) -> DailyWatchlist | None:
        statement = select(DailyWatchlistRow).where(
            DailyWatchlistRow.trading_day_id == trading_day_id
        )
        row = (await self._session.scalars(statement)).first()
        return DailyWatchlist.model_validate(_identified(row.id, row.payload)) if row else None

    async def get_for_date(self, trading_date: date) -> DailyWatchlist | None:
        statement = select(DailyWatchlistRow).where(DailyWatchlistRow.trading_date == trading_date)
        row = (await self._session.scalars(statement)).first()
        return DailyWatchlist.model_validate(_identified(row.id, row.payload)) if row else None

    async def get_entry(self, trading_day_id: UUID, pair: Pair) -> WatchlistEntry | None:
        statement = select(WatchlistEntryRow).where(
            WatchlistEntryRow.trading_day_id == trading_day_id,
            WatchlistEntryRow.pair == str(pair),
        )
        row = (await self._session.scalars(statement)).first()
        return WatchlistEntry.model_validate(row.payload) if row is not None else None

    async def list_entries(self, trading_day_id: UUID) -> list[WatchlistEntry]:
        statement = (
            select(WatchlistEntryRow)
            .where(WatchlistEntryRow.trading_day_id == trading_day_id)
            .order_by(WatchlistEntryRow.rank)
        )
        rows = (await self._session.scalars(statement)).all()
        return [WatchlistEntry.model_validate(row.payload) for row in rows]


class InMemoryWatchlistRepository:
    """Implementation en memoire, meme regle d'ecriture entiere."""

    def __init__(self) -> None:
        self._watchlists: dict[UUID, DailyWatchlist] = {}

    async def save(self, watchlist: DailyWatchlist) -> None:
        self._watchlists[watchlist.trading_day_id] = watchlist

    async def get(self, trading_day_id: UUID) -> DailyWatchlist | None:
        return self._watchlists.get(trading_day_id)

    async def get_for_date(self, trading_date: date) -> DailyWatchlist | None:
        return next(
            (
                watchlist
                for watchlist in self._watchlists.values()
                if watchlist.trading_date == trading_date
            ),
            None,
        )

    async def get_entry(self, trading_day_id: UUID, pair: Pair) -> WatchlistEntry | None:
        watchlist = self._watchlists.get(trading_day_id)
        return watchlist.entry_for(pair) if watchlist is not None else None

    async def list_entries(self, trading_day_id: UUID) -> list[WatchlistEntry]:
        watchlist = self._watchlists.get(trading_day_id)
        if watchlist is None:
            return []
        return sorted(watchlist.entries, key=lambda entry: entry.rank)

    def __len__(self) -> int:
        return len(self._watchlists)


# ---------------------------------------------------------------------------
# Plans conditionnels (plan section 4.7)
# ---------------------------------------------------------------------------


class ConditionalPlanRepository(Protocol):
    """Contrat de persistance des plans « si X alors Y »."""

    async def save(self, plan: ConditionalPlan) -> None: ...

    async def list_for_day(self, trading_day_id: UUID) -> list[ConditionalPlan]: ...

    async def plan_at(
        self, trading_day_id: UUID, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        """Plan en vigueur pour une paire a un instant donne."""
        ...


def _plan_values(plan: ConditionalPlan) -> dict[str, Any]:
    return {
        "id": plan.id,
        "trading_day_id": plan.trading_day_id,
        "pair": str(plan.pair),
        "valid_from": plan.valid_from,
        "expires_at": plan.expires_at,
        "payload": plan.model_dump(mode="json"),
    }


class PostgresConditionalPlanRepository:
    """Implementation PostgreSQL de `ConditionalPlanRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, plan: ConditionalPlan) -> None:
        await self._session.execute(
            _upsert(
                ConditionalPlanRow,
                _plan_values(plan),
                constraint="uq_conditional_plans_trading_day_id_pair_valid_from",
            )
        )
        await self._session.commit()

    async def list_for_day(self, trading_day_id: UUID) -> list[ConditionalPlan]:
        statement = (
            select(ConditionalPlanRow)
            .where(ConditionalPlanRow.trading_day_id == trading_day_id)
            .order_by(ConditionalPlanRow.pair, ConditionalPlanRow.valid_from)
        )
        rows = (await self._session.scalars(statement)).all()
        return [ConditionalPlan.model_validate(_identified(row.id, row.payload)) for row in rows]

    async def plan_at(
        self, trading_day_id: UUID, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        statement = (
            select(ConditionalPlanRow)
            .where(
                ConditionalPlanRow.trading_day_id == trading_day_id,
                ConditionalPlanRow.pair == str(pair),
                ConditionalPlanRow.valid_from <= at,
                ConditionalPlanRow.expires_at > at,
            )
            .order_by(ConditionalPlanRow.valid_from.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return ConditionalPlan.model_validate(_identified(row.id, row.payload)) if row else None


class InMemoryConditionalPlanRepository:
    """Implementation en memoire, meme contrat."""

    def __init__(self) -> None:
        self._plans: dict[tuple[UUID, str, datetime], ConditionalPlan] = {}

    async def save(self, plan: ConditionalPlan) -> None:
        self._plans[(plan.trading_day_id, str(plan.pair), plan.valid_from)] = plan

    async def list_for_day(self, trading_day_id: UUID) -> list[ConditionalPlan]:
        selected = [plan for key, plan in self._plans.items() if key[0] == trading_day_id]
        return sorted(selected, key=lambda plan: (str(plan.pair), plan.valid_from))

    async def plan_at(
        self, trading_day_id: UUID, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        candidates = [
            plan
            for plan in await self.list_for_day(trading_day_id)
            if plan.pair == pair and plan.valid_from <= at < plan.expires_at
        ]
        return max(candidates, key=lambda plan: plan.valid_from) if candidates else None

    def __len__(self) -> int:
        return len(self._plans)


# ---------------------------------------------------------------------------
# Refus journalises (plan section 4.9)
# ---------------------------------------------------------------------------


class NoTradeRepository(Protocol):
    """Contrat du journal des refus.

    « Un bon refus est une victoire a journaliser. » L'enregistrement est
    idempotent sur l'identifiant du refus et **jamais reecrit** : un refus est
    une piece, pas un brouillon.
    """

    async def record(self, decision: NoTradeDecision) -> None: ...

    async def list_for_day(self, trading_day_id: UUID) -> list[NoTradeDecision]: ...

    async def count_by_reason(self, start: date, end: date) -> dict[str, int]:
        """Repartition des motifs de refus sur une periode."""
        ...


def _no_trade_values(decision: NoTradeDecision) -> dict[str, Any]:
    return {
        "id": decision.id,
        "trading_day_id": decision.trading_day_id,
        "trading_date": decision.trading_date,
        "pair": str(decision.pair),
        "reason_code": decision.reason_code.value,
        "trading_phase": decision.trading_phase.value,
        "decision_id": decision.decision_id,
        "market_snapshot_id": decision.market_snapshot_id,
        "detail": decision.detail,
        "counterfactual_tracking_enabled": decision.counterfactual_tracking_enabled,
        "payload": decision.model_dump(mode="json"),
    }


class PostgresNoTradeRepository:
    """Implementation PostgreSQL de `NoTradeRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, decision: NoTradeDecision) -> None:
        statement = pg_insert(NoTradeDecisionRow).values(_no_trade_values(decision))
        await self._session.execute(
            statement.on_conflict_do_nothing(index_elements=[NoTradeDecisionRow.id])
        )
        await self._session.commit()

    async def list_for_day(self, trading_day_id: UUID) -> list[NoTradeDecision]:
        statement = (
            select(NoTradeDecisionRow)
            .where(NoTradeDecisionRow.trading_day_id == trading_day_id)
            .order_by(NoTradeDecisionRow.created_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [NoTradeDecision.model_validate(_identified(row.id, row.payload)) for row in rows]

    async def count_by_reason(self, start: date, end: date) -> dict[str, int]:
        statement = (
            select(NoTradeDecisionRow.reason_code, func.count())
            .where(
                NoTradeDecisionRow.trading_date >= start,
                NoTradeDecisionRow.trading_date <= end,
            )
            .group_by(NoTradeDecisionRow.reason_code)
        )
        rows = (await self._session.execute(statement)).all()
        return dict(rows)  # type: ignore[arg-type]


class InMemoryNoTradeRepository:
    """Implementation en memoire, meme idempotence par identifiant."""

    def __init__(self) -> None:
        self._decisions: dict[UUID, NoTradeDecision] = {}

    async def record(self, decision: NoTradeDecision) -> None:
        self._decisions.setdefault(decision.id, decision)

    async def list_for_day(self, trading_day_id: UUID) -> list[NoTradeDecision]:
        selected = [
            decision
            for decision in self._decisions.values()
            if decision.trading_day_id == trading_day_id
        ]
        return sorted(selected, key=lambda decision: decision.created_at)

    async def count_by_reason(self, start: date, end: date) -> dict[str, int]:
        counts: dict[str, int] = {}
        for decision in self._decisions.values():
            if not start <= decision.trading_date <= end:
                continue
            key = decision.reason_code.value
            counts[key] = counts.get(key, 0) + 1
        return counts

    def __len__(self) -> int:
        return len(self._decisions)


# ---------------------------------------------------------------------------
# Revue du plan du jour (plan section 16.3)
# ---------------------------------------------------------------------------


class PlanReviewRepository(Protocol):
    """Contrat de la revue du soir : « le brief etait-il bon ? »."""

    async def save(self, review: DailyPlanReview) -> None: ...

    async def get(self, trading_day_id: UUID) -> DailyPlanReview | None: ...

    async def list_between(self, start: date, end: date) -> list[DailyPlanReview]: ...


def _review_values(review: DailyPlanReview) -> dict[str, Any]:
    return {
        "id": review.id,
        "trading_day_id": review.trading_day_id,
        "trading_date": review.trading_date,
        "planned_driver": review.planned_driver.value,
        "observed_driver": review.observed_driver.value,
        "brief_accuracy": review.brief_accuracy,
        "payload": review.model_dump(mode="json"),
    }


class PostgresPlanReviewRepository:
    """Implementation PostgreSQL de `PlanReviewRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, review: DailyPlanReview) -> None:
        await self._session.execute(
            _upsert(
                DailyPlanReviewRow,
                _review_values(review),
                constraint="uq_daily_plan_reviews_trading_day_id",
            )
        )
        await self._session.commit()

    async def get(self, trading_day_id: UUID) -> DailyPlanReview | None:
        statement = select(DailyPlanReviewRow).where(
            DailyPlanReviewRow.trading_day_id == trading_day_id
        )
        row = (await self._session.scalars(statement)).first()
        return DailyPlanReview.model_validate(_identified(row.id, row.payload)) if row else None

    async def list_between(self, start: date, end: date) -> list[DailyPlanReview]:
        statement = (
            select(DailyPlanReviewRow)
            .where(
                DailyPlanReviewRow.trading_date >= start,
                DailyPlanReviewRow.trading_date <= end,
            )
            .order_by(DailyPlanReviewRow.trading_date)
        )
        rows = (await self._session.scalars(statement)).all()
        return [DailyPlanReview.model_validate(_identified(row.id, row.payload)) for row in rows]


class InMemoryPlanReviewRepository:
    """Implementation en memoire, meme contrat."""

    def __init__(self) -> None:
        self._reviews: dict[UUID, DailyPlanReview] = {}

    async def save(self, review: DailyPlanReview) -> None:
        self._reviews[review.trading_day_id] = review

    async def get(self, trading_day_id: UUID) -> DailyPlanReview | None:
        return self._reviews.get(trading_day_id)

    async def list_between(self, start: date, end: date) -> list[DailyPlanReview]:
        selected = [
            review for review in self._reviews.values() if start <= review.trading_date <= end
        ]
        return sorted(selected, key=lambda review: review.trading_date)

    def __len__(self) -> int:
        return len(self._reviews)


__all__ = [
    "ConditionalPlanRepository",
    "InMemoryConditionalPlanRepository",
    "InMemoryMorningBriefRepository",
    "InMemoryNoTradeRepository",
    "InMemoryPlanReviewRepository",
    "InMemoryRoutineStateRepository",
    "InMemoryTradingDayRepository",
    "InMemoryWatchlistRepository",
    "MorningBriefRepository",
    "NoTradeRepository",
    "PlanReviewRepository",
    "PostgresConditionalPlanRepository",
    "PostgresMorningBriefRepository",
    "PostgresNoTradeRepository",
    "PostgresPlanReviewRepository",
    "PostgresRoutineStateRepository",
    "PostgresTradingDayRepository",
    "PostgresWatchlistRepository",
    "RoutineStateRepository",
    "TradingDayRepository",
    "WatchlistRepository",
]
