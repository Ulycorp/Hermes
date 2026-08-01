"""Persistance de la carte intraday et du protocole post-news (plan sections 9, 10).

Cinq depots. Les quatre premiers rangent la carte du jour : niveaux, ranges de
session, VWAP, plans post-news. Le cinquieme range les fenetres de silence, qui
sont le pendant *avant* publication de ce que le post-news traite *apres*.

Trois choses ne sont volontairement pas faites ici :

- **aucune valeur n'est completee.** Un VWAP dont le statut n'est pas `FRESH`
  s'ecrit sans valeur, et la base refuse l'inverse (plan section 9.6) ;
- **aucun verdict n'est stocke.** La carte dit ou sont les niveaux, jamais s'il
  faut les trader : l'arbitrage appartient a Hermes, le veto au Risk Engine ;
- **aucun niveau n'est reporte tout seul.** Recalculer une carte rafraichit la
  ligne du niveau ; c'est a l'appelant de transmettre le cycle de vie deja
  observe, faute de quoi il repart vierge — visiblement, pas silencieusement.
"""

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import IntradayLevelType, PostNewsState, TradingSession
from domain.models import (
    IntradayLevel,
    MarketReaction,
    Pair,
    PostNewsLevels,
    PostNewsPlan,
    SessionRange,
    SessionVwap,
)
from engines.calendar import BlackoutWindow, ScheduledEvent
from infrastructure.db.base import Base
from infrastructure.db.models import (
    EventBlackoutRow,
    IntradayLevelRow,
    MarketReactionRow,
    PostNewsLevelRow,
    PostNewsPlanRow,
    SessionRangeRow,
    SessionVwapRow,
)

# ---------------------------------------------------------------------------
# Outils communs
# ---------------------------------------------------------------------------


def _upsert(table: type[Base], values: dict[str, Any], *, constraint: str) -> Any:
    """Instruction d'ecriture idempotente sur une cle metier.

    `id` est exclu de la mise a jour : il reste le substitut stable de la
    ligne, l'identite metier etant celle que porte la contrainte d'unicite.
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

    Un niveau, un VWAP ou une fenetre de silence sont des **valeurs** : deux
    calculs identiques doivent produire la meme ligne, donc le meme
    identifiant.
    """
    return uuid5(NAMESPACE_URL, "hermes:" + ":".join((kind, *parts)))


# ---------------------------------------------------------------------------
# Niveaux de la carte du jour (plan sections 9.1 a 9.5)
# ---------------------------------------------------------------------------


class IntradayLevelRepository(Protocol):
    """Contrat de persistance des niveaux intraday."""

    async def save_levels(self, levels: Sequence[IntradayLevel]) -> int:
        """Upsert sur `(pair, valid_for, type)`. Retourne le nombre ecrit."""
        ...

    async def list_levels(self, pair: Pair, valid_for: date) -> list[IntradayLevel]:
        """Niveaux du jour, du plus bas au plus haut."""
        ...

    async def get_level(
        self, pair: Pair, valid_for: date, level_type: IntradayLevelType
    ) -> IntradayLevel | None:
        """Niveau d'un type donne, `None` s'il n'a pas pu etre calcule."""
        ...


def _level_values(level: IntradayLevel) -> dict[str, Any]:
    return {
        "id": _derived_id(
            "intraday-level", str(level.pair), level.valid_for.isoformat(), level.type.value
        ),
        "pair": str(level.pair),
        "type": level.type.value,
        "price": level.price.value,
        "valid_for": level.valid_for,
        "source_timeframe": (
            level.source_timeframe.value if level.source_timeframe is not None else None
        ),
        "score": level.score,
        "zone_id": level.zone_id,
        "computed_at": level.computed_at,
        "touched_at": level.touched_at,
        "broken_at": level.broken_at,
        "payload": level.model_dump(mode="json"),
    }


class PostgresIntradayLevelRepository:
    """Implementation PostgreSQL de `IntradayLevelRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_levels(self, levels: Sequence[IntradayLevel]) -> int:
        if not levels:
            return 0
        for level in levels:
            await self._session.execute(
                _upsert(
                    IntradayLevelRow,
                    _level_values(level),
                    constraint="uq_intraday_levels_pair_valid_for_type",
                )
            )
        await self._session.commit()
        return len(levels)

    async def list_levels(self, pair: Pair, valid_for: date) -> list[IntradayLevel]:
        statement = (
            select(IntradayLevelRow)
            .where(IntradayLevelRow.pair == str(pair), IntradayLevelRow.valid_for == valid_for)
            .order_by(IntradayLevelRow.price)
        )
        rows = (await self._session.scalars(statement)).all()
        return [IntradayLevel.model_validate(row.payload) for row in rows]

    async def get_level(
        self, pair: Pair, valid_for: date, level_type: IntradayLevelType
    ) -> IntradayLevel | None:
        statement = select(IntradayLevelRow).where(
            IntradayLevelRow.pair == str(pair),
            IntradayLevelRow.valid_for == valid_for,
            IntradayLevelRow.type == level_type.value,
        )
        row = (await self._session.scalars(statement)).first()
        return IntradayLevel.model_validate(row.payload) if row is not None else None


class InMemoryIntradayLevelRepository:
    """Implementation en memoire, meme cle d'identite."""

    def __init__(self) -> None:
        self._levels: dict[tuple[str, date, IntradayLevelType], IntradayLevel] = {}

    async def save_levels(self, levels: Sequence[IntradayLevel]) -> int:
        for level in levels:
            self._levels[(str(level.pair), level.valid_for, level.type)] = level
        return len(levels)

    async def list_levels(self, pair: Pair, valid_for: date) -> list[IntradayLevel]:
        selected = [
            level
            for (code, day, _), level in self._levels.items()
            if code == str(pair) and day == valid_for
        ]
        return sorted(selected, key=lambda level: level.price.value)

    async def get_level(
        self, pair: Pair, valid_for: date, level_type: IntradayLevelType
    ) -> IntradayLevel | None:
        return self._levels.get((str(pair), valid_for, level_type))

    def __len__(self) -> int:
        return len(self._levels)


# ---------------------------------------------------------------------------
# Ranges de session (plan section 9.3)
# ---------------------------------------------------------------------------


class SessionRangeRepository(Protocol):
    """Contrat de persistance des ranges de session."""

    async def save(self, session_range: SessionRange) -> None:
        """Upsert sur `(trading_day_id, pair, session)`."""
        ...

    async def get(
        self, trading_day_id: UUID, pair: Pair, session: TradingSession
    ) -> SessionRange | None: ...

    async def list_for_day(self, trading_day_id: UUID) -> list[SessionRange]: ...


def _range_values(session_range: SessionRange) -> dict[str, Any]:
    return {
        "id": session_range.id,
        "trading_day_id": session_range.trading_day_id,
        "trading_date": session_range.trading_date,
        "pair": str(session_range.pair),
        "session": session_range.session.value,
        "starts_at": session_range.starts_at,
        "ends_at": session_range.ends_at,
        "high": session_range.high.value,
        "low": session_range.low.value,
        "range_size": session_range.range_size,
        "range_size_atr": session_range.range_size_atr,
        "finalized_at": session_range.finalized_at,
        "payload": session_range.model_dump(mode="json"),
    }


class PostgresSessionRangeRepository:
    """Implementation PostgreSQL de `SessionRangeRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, session_range: SessionRange) -> None:
        await self._session.execute(
            _upsert(
                SessionRangeRow,
                _range_values(session_range),
                constraint="uq_session_ranges_trading_day_id_pair_session",
            )
        )
        await self._session.commit()

    async def get(
        self, trading_day_id: UUID, pair: Pair, session: TradingSession
    ) -> SessionRange | None:
        statement = select(SessionRangeRow).where(
            SessionRangeRow.trading_day_id == trading_day_id,
            SessionRangeRow.pair == str(pair),
            SessionRangeRow.session == session.value,
        )
        row = (await self._session.scalars(statement)).first()
        return SessionRange.model_validate(_identified(row.id, row.payload)) if row else None

    async def list_for_day(self, trading_day_id: UUID) -> list[SessionRange]:
        statement = (
            select(SessionRangeRow)
            .where(SessionRangeRow.trading_day_id == trading_day_id)
            .order_by(SessionRangeRow.pair, SessionRangeRow.starts_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [SessionRange.model_validate(_identified(row.id, row.payload)) for row in rows]


class InMemorySessionRangeRepository:
    """Implementation en memoire, meme cle d'idempotence."""

    def __init__(self) -> None:
        self._ranges: dict[tuple[UUID, str, TradingSession], SessionRange] = {}

    async def save(self, session_range: SessionRange) -> None:
        key = (session_range.trading_day_id, str(session_range.pair), session_range.session)
        self._ranges[key] = session_range

    async def get(
        self, trading_day_id: UUID, pair: Pair, session: TradingSession
    ) -> SessionRange | None:
        return self._ranges.get((trading_day_id, str(pair), session))

    async def list_for_day(self, trading_day_id: UUID) -> list[SessionRange]:
        selected = [
            session_range for key, session_range in self._ranges.items() if key[0] == trading_day_id
        ]
        return sorted(selected, key=lambda item: (str(item.pair), item.starts_at))

    def __len__(self) -> int:
        return len(self._ranges)


# ---------------------------------------------------------------------------
# VWAP de session (plan section 9.6)
# ---------------------------------------------------------------------------


class VwapRepository(Protocol):
    """Contrat de persistance du VWAP de session.

    Le VWAP est recalcule tout au long de la journee : chaque calcul est une
    ligne, identifiee par son instant. L'historique montre alors quand la
    donnee est devenue indisponible, ce qu'une seule ligne ecrasee cacherait.
    """

    async def save(self, vwap: SessionVwap) -> None: ...

    async def latest(self, pair: Pair, trading_date: date) -> SessionVwap | None: ...

    async def list_for_day(self, pair: Pair, trading_date: date) -> list[SessionVwap]: ...


def _vwap_values(vwap: SessionVwap) -> dict[str, Any]:
    return {
        "id": _derived_id(
            "session-vwap",
            str(vwap.pair),
            vwap.trading_date.isoformat(),
            vwap.computed_at.isoformat(),
        ),
        "pair": str(vwap.pair),
        "trading_date": vwap.trading_date,
        "value": vwap.value.value if vwap.value is not None else None,
        "status": vwap.status.value,
        "samples": vwap.samples,
        "computed_at": vwap.computed_at,
        "reason": vwap.reason,
        "payload": vwap.model_dump(mode="json"),
    }


class PostgresVwapRepository:
    """Implementation PostgreSQL de `VwapRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, vwap: SessionVwap) -> None:
        await self._session.execute(
            _upsert(
                SessionVwapRow,
                _vwap_values(vwap),
                constraint="uq_session_vwap_snapshots_pair_trading_date_computed_at",
            )
        )
        await self._session.commit()

    async def latest(self, pair: Pair, trading_date: date) -> SessionVwap | None:
        statement = (
            select(SessionVwapRow)
            .where(
                SessionVwapRow.pair == str(pair),
                SessionVwapRow.trading_date == trading_date,
            )
            .order_by(SessionVwapRow.computed_at.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return SessionVwap.model_validate(row.payload) if row is not None else None

    async def list_for_day(self, pair: Pair, trading_date: date) -> list[SessionVwap]:
        statement = (
            select(SessionVwapRow)
            .where(
                SessionVwapRow.pair == str(pair),
                SessionVwapRow.trading_date == trading_date,
            )
            .order_by(SessionVwapRow.computed_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [SessionVwap.model_validate(row.payload) for row in rows]


class InMemoryVwapRepository:
    """Implementation en memoire, meme historique par instant de calcul."""

    def __init__(self) -> None:
        self._snapshots: dict[tuple[str, date, datetime], SessionVwap] = {}

    async def save(self, vwap: SessionVwap) -> None:
        self._snapshots[(str(vwap.pair), vwap.trading_date, vwap.computed_at)] = vwap

    async def latest(self, pair: Pair, trading_date: date) -> SessionVwap | None:
        snapshots = await self.list_for_day(pair, trading_date)
        return snapshots[-1] if snapshots else None

    async def list_for_day(self, pair: Pair, trading_date: date) -> list[SessionVwap]:
        selected = [
            snapshot
            for (code, day, _), snapshot in self._snapshots.items()
            if code == str(pair) and day == trading_date
        ]
        return sorted(selected, key=lambda snapshot: snapshot.computed_at)

    def __len__(self) -> int:
        return len(self._snapshots)


# ---------------------------------------------------------------------------
# Protocole post-news (plan sections 10.4 a 10.7)
# ---------------------------------------------------------------------------


class PostNewsRepository(Protocol):
    """Contrat du plan post-news, de sa reaction et de ses niveaux.

    Reaction et niveaux voyagent aussi **dans** le plan ; ils ont en plus leur
    propre ligne parce qu'ils se relisent seuls, notamment pour repondre a
    « la reaction du taux a-t-elle deja contredit le prix sur cette paire ? ».
    """

    async def save_plan(self, plan: PostNewsPlan) -> None:
        """Upsert sur `(event_id, pair)` : le plan avance, il ne se double pas."""
        ...

    async def get_plan(self, event_id: str, pair: Pair) -> PostNewsPlan | None: ...

    async def list_plans_in_state(
        self, state: PostNewsState, *, at: datetime | None = None
    ) -> list[PostNewsPlan]:
        """Plans dans un etat donne, encore valides a l'instant fourni."""
        ...

    async def save_reaction(self, reaction: MarketReaction) -> None: ...

    async def get_reaction(self, event_id: str, pair: Pair) -> MarketReaction | None: ...

    async def save_levels(self, levels: PostNewsLevels) -> None: ...

    async def get_levels(self, event_id: str, pair: Pair) -> PostNewsLevels | None: ...


def _plan_values(plan: PostNewsPlan) -> dict[str, Any]:
    return {
        "id": plan.id,
        "event_id": plan.event_id,
        "pair": str(plan.pair),
        "event_at": plan.event_at,
        "state": plan.state.value,
        "updated_driver": plan.updated_driver.value if plan.updated_driver else None,
        "valid_until": plan.valid_until,
        "payload": plan.model_dump(mode="json"),
    }


def _reaction_values(reaction: MarketReaction) -> dict[str, Any]:
    return {
        "id": reaction.id,
        "event_id": reaction.event_id,
        "currency": reaction.currency,
        "pair": str(reaction.pair),
        "direction_currency": (
            reaction.direction_currency.value if reaction.direction_currency else None
        ),
        "direction_pair": reaction.direction_pair.value if reaction.direction_pair else None,
        "two_year_yield_move_bp": reaction.two_year_yield_move_bp,
        "amplitude": reaction.amplitude,
        "amplitude_atr": reaction.amplitude_atr,
        "held": reaction.held,
        "retracement_pct": reaction.retracement_pct,
        "contradiction": reaction.contradiction,
        "surprise_proxy": reaction.surprise_proxy,
        "observed_from": reaction.observed_from,
        "observed_to": reaction.observed_to,
        "quality": reaction.quality.value,
        "payload": reaction.model_dump(mode="json"),
    }


def _levels_values(levels: PostNewsLevels) -> dict[str, Any]:
    return {
        "id": levels.id,
        "event_id": levels.event_id,
        "pair": str(levels.pair),
        "post_news_high": levels.post_news_high.value,
        "post_news_low": levels.post_news_low.value,
        "impulse_origin": levels.impulse_origin.value,
        "first_retest_level": (
            levels.first_retest_level.value if levels.first_retest_level is not None else None
        ),
        "computed_at": levels.computed_at,
        "payload": levels.model_dump(mode="json"),
    }


class PostgresPostNewsRepository:
    """Implementation PostgreSQL de `PostNewsRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_plan(self, plan: PostNewsPlan) -> None:
        await self._session.execute(
            _upsert(
                PostNewsPlanRow, _plan_values(plan), constraint="uq_post_news_plans_event_id_pair"
            )
        )
        await self._session.commit()

    async def get_plan(self, event_id: str, pair: Pair) -> PostNewsPlan | None:
        statement = select(PostNewsPlanRow).where(
            PostNewsPlanRow.event_id == event_id, PostNewsPlanRow.pair == str(pair)
        )
        row = (await self._session.scalars(statement)).first()
        return PostNewsPlan.model_validate(_identified(row.id, row.payload)) if row else None

    async def list_plans_in_state(
        self, state: PostNewsState, *, at: datetime | None = None
    ) -> list[PostNewsPlan]:
        statement = select(PostNewsPlanRow).where(PostNewsPlanRow.state == state.value)
        if at is not None:
            statement = statement.where(PostNewsPlanRow.valid_until > at)
        statement = statement.order_by(PostNewsPlanRow.event_at)
        rows = (await self._session.scalars(statement)).all()
        return [PostNewsPlan.model_validate(_identified(row.id, row.payload)) for row in rows]

    async def save_reaction(self, reaction: MarketReaction) -> None:
        await self._session.execute(
            _upsert(
                MarketReactionRow,
                _reaction_values(reaction),
                constraint="uq_market_reactions_event_id_pair",
            )
        )
        await self._session.commit()

    async def get_reaction(self, event_id: str, pair: Pair) -> MarketReaction | None:
        statement = select(MarketReactionRow).where(
            MarketReactionRow.event_id == event_id, MarketReactionRow.pair == str(pair)
        )
        row = (await self._session.scalars(statement)).first()
        return MarketReaction.model_validate(_identified(row.id, row.payload)) if row else None

    async def save_levels(self, levels: PostNewsLevels) -> None:
        await self._session.execute(
            _upsert(
                PostNewsLevelRow,
                _levels_values(levels),
                constraint="uq_post_news_levels_event_id_pair",
            )
        )
        await self._session.commit()

    async def get_levels(self, event_id: str, pair: Pair) -> PostNewsLevels | None:
        statement = select(PostNewsLevelRow).where(
            PostNewsLevelRow.event_id == event_id, PostNewsLevelRow.pair == str(pair)
        )
        row = (await self._session.scalars(statement)).first()
        return PostNewsLevels.model_validate(_identified(row.id, row.payload)) if row else None


class InMemoryPostNewsRepository:
    """Implementation en memoire, memes cles `(event_id, pair)`."""

    def __init__(self) -> None:
        self._plans: dict[tuple[str, str], PostNewsPlan] = {}
        self._reactions: dict[tuple[str, str], MarketReaction] = {}
        self._levels: dict[tuple[str, str], PostNewsLevels] = {}

    async def save_plan(self, plan: PostNewsPlan) -> None:
        self._plans[(plan.event_id, str(plan.pair))] = plan

    async def get_plan(self, event_id: str, pair: Pair) -> PostNewsPlan | None:
        return self._plans.get((event_id, str(pair)))

    async def list_plans_in_state(
        self, state: PostNewsState, *, at: datetime | None = None
    ) -> list[PostNewsPlan]:
        selected = [
            plan
            for plan in self._plans.values()
            if plan.state is state and (at is None or plan.valid_until > at)
        ]
        return sorted(selected, key=lambda plan: plan.event_at)

    async def save_reaction(self, reaction: MarketReaction) -> None:
        self._reactions[(reaction.event_id, str(reaction.pair))] = reaction

    async def get_reaction(self, event_id: str, pair: Pair) -> MarketReaction | None:
        return self._reactions.get((event_id, str(pair)))

    async def save_levels(self, levels: PostNewsLevels) -> None:
        self._levels[(levels.event_id, str(levels.pair))] = levels

    async def get_levels(self, event_id: str, pair: Pair) -> PostNewsLevels | None:
        return self._levels.get((event_id, str(pair)))

    def __len__(self) -> int:
        return len(self._plans)


# ---------------------------------------------------------------------------
# Fenetres de silence (plan sections 3.6 et 5.3)
# ---------------------------------------------------------------------------


class BlackoutRepository(Protocol):
    """Contrat de persistance des fenetres de silence calculees.

    Les fenetres restent recalculables a tout moment ; les persister sert la
    tracabilite : savoir, des mois plus tard, quelle fenetre etait effective au
    moment ou une entree a ete refusee pour `BLACKOUT`.
    """

    async def save(self, event: ScheduledEvent, window: BlackoutWindow, *, version: str) -> None:
        """Upsert sur `(event_id, currency, category)`.

        Leve `ValueError` si la fenetre n'est pas celle de l'evenement : un
        silence rattache a la mauvaise publication serait indetectable ensuite.
        """
        ...

    async def list_active(self, at: datetime) -> list[BlackoutWindow]: ...

    async def list_between(self, start: datetime, end: datetime) -> list[BlackoutWindow]: ...


def _blackout_values(
    event: ScheduledEvent, window: BlackoutWindow, *, version: str
) -> dict[str, Any]:
    if window.event_id != event.event_id:
        msg = (
            f"fenetre de silence incoherente : {window.event_id} rattachee a "
            f"l'evenement {event.event_id}"
        )
        raise ValueError(msg)
    return {
        "id": _derived_id("event-blackout", window.event_id, window.currency, window.category),
        "event_id": window.event_id,
        "currency": window.currency,
        "category": window.category,
        "tier": event.tier,
        "scheduled_at_utc": event.scheduled_at_utc,
        "starts_at": window.starts_at,
        "ends_at": window.ends_at,
        "calendar_version": version,
    }


def _blackout_to_domain(row: EventBlackoutRow) -> BlackoutWindow:
    return BlackoutWindow(
        event_id=row.event_id,
        currency=row.currency,
        category=row.category,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
    )


class PostgresBlackoutRepository:
    """Implementation PostgreSQL de `BlackoutRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, event: ScheduledEvent, window: BlackoutWindow, *, version: str) -> None:
        await self._session.execute(
            _upsert(
                EventBlackoutRow,
                _blackout_values(event, window, version=version),
                constraint="uq_event_blackouts_event_id_currency_category",
            )
        )
        await self._session.commit()

    async def list_active(self, at: datetime) -> list[BlackoutWindow]:
        statement = (
            select(EventBlackoutRow)
            .where(EventBlackoutRow.starts_at <= at, EventBlackoutRow.ends_at > at)
            .order_by(EventBlackoutRow.ends_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_blackout_to_domain(row) for row in rows]

    async def list_between(self, start: datetime, end: datetime) -> list[BlackoutWindow]:
        statement = (
            select(EventBlackoutRow)
            .where(EventBlackoutRow.starts_at < end, EventBlackoutRow.ends_at > start)
            .order_by(EventBlackoutRow.starts_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_blackout_to_domain(row) for row in rows]


class InMemoryBlackoutRepository:
    """Implementation en memoire, meme cle et meme refus d'incoherence."""

    def __init__(self) -> None:
        self._windows: dict[tuple[str, str, str], BlackoutWindow] = {}

    async def save(self, event: ScheduledEvent, window: BlackoutWindow, *, version: str) -> None:
        _blackout_values(event, window, version=version)
        self._windows[(window.event_id, window.currency, window.category)] = window

    async def list_active(self, at: datetime) -> list[BlackoutWindow]:
        selected = [window for window in self._windows.values() if window.contains(at)]
        return sorted(selected, key=lambda window: window.ends_at)

    async def list_between(self, start: datetime, end: datetime) -> list[BlackoutWindow]:
        selected = [
            window
            for window in self._windows.values()
            if window.starts_at < end and window.ends_at > start
        ]
        return sorted(selected, key=lambda window: window.starts_at)

    def __len__(self) -> int:
        return len(self._windows)


__all__ = [
    "BlackoutRepository",
    "InMemoryBlackoutRepository",
    "InMemoryIntradayLevelRepository",
    "InMemoryPostNewsRepository",
    "InMemorySessionRangeRepository",
    "InMemoryVwapRepository",
    "IntradayLevelRepository",
    "PostNewsRepository",
    "PostgresBlackoutRepository",
    "PostgresIntradayLevelRepository",
    "PostgresPostNewsRepository",
    "PostgresSessionRangeRepository",
    "PostgresVwapRepository",
    "SessionRangeRepository",
    "VwapRepository",
]
