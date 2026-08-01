"""Event Bus : outbox PostgreSQL + consommateurs (ADR 002, PLAN section 88).

Cycle de vie d'un evenement :

    PENDING -> PROCESSING -> PROCESSED
                          -> FAILED -> (retry) PENDING
                                    -> DEAD_LETTER (plus de tentative)

Deux garanties portees par la **base**, jamais par du code applicatif :

- **deduplication** : `deduplication_key` est `UNIQUE`. Publier deux fois le
  meme fait ne cree qu'une ligne, et `publish()` renvoie False la seconde
  fois (MASTER section 30, PLAN section 89) ;
- **exclusion mutuelle** : `claim_batch()` passe les lignes en `PROCESSING`
  avec `SELECT ... FOR UPDATE SKIP LOCKED`, donc deux workers concurrents ne
  traitent jamais le meme evenement.

La livraison est *at-least-once* : un worker qui meurt apres traitement mais
avant `mark_processed` verra l'evenement revenir. Tout consommateur doit donc
etre idempotent — ce que sont les transitions du Risk Engine et le pipeline
de decision.
"""

from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domain.clock import utc_now
from domain.enums import EventSeverity, EventStatus, EventType
from domain.models import EventEnvelope, Pair
from infrastructure.db.models import EventRow

#: Au-dela, l'evenement part en `DEAD_LETTER` : rejouer indefiniment un
#: evenement qui echoue masquerait un defaut au lieu de le rendre visible.
DEFAULT_MAX_ATTEMPTS = 5


class StoredEvent:
    """Evenement persiste : l'enveloppe metier + son etat de traitement."""

    __slots__ = ("attempts", "envelope", "last_error", "status")

    def __init__(
        self,
        envelope: EventEnvelope,
        *,
        status: EventStatus,
        attempts: int,
        last_error: str | None = None,
    ) -> None:
        self.envelope = envelope
        self.status = status
        self.attempts = attempts
        self.last_error = last_error

    @property
    def event_id(self) -> UUID:
        return self.envelope.event_id

    @property
    def type(self) -> EventType:
        return self.envelope.type

    def __repr__(self) -> str:  # pragma: no cover - confort de debogage
        return f"StoredEvent({self.type.value}, {self.status.value}, attempts={self.attempts})"


class EventRepository(Protocol):
    """Contrat de l'outbox."""

    async def publish(self, envelope: EventEnvelope) -> bool:
        """Persiste un evenement. Retourne False si c'est un doublon."""
        ...

    async def claim_batch(self, limit: int, *, now: datetime | None = None) -> list[StoredEvent]:
        """Reserve jusqu'a `limit` evenements en attente (statut PROCESSING)."""
        ...

    async def mark_processed(self, event_id: UUID, *, now: datetime | None = None) -> None: ...

    async def mark_failed(
        self,
        event_id: UUID,
        error: str,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        now: datetime | None = None,
    ) -> EventStatus:
        """Enregistre l'echec ; rend le nouveau statut (PENDING ou DEAD_LETTER)."""
        ...

    async def count_by_status(self) -> dict[EventStatus, int]: ...

    async def list_recent(self, limit: int = 50) -> list[StoredEvent]: ...


# ---------------------------------------------------------------------------
# Conversions
# ---------------------------------------------------------------------------


def _to_row(envelope: EventEnvelope) -> dict[str, Any]:
    return {
        "id": envelope.event_id,
        "type": envelope.type.value,
        "severity": envelope.severity.value,
        "status": EventStatus.PENDING.value,
        "entity_id": envelope.entity_id,
        "pair": str(envelope.pair) if envelope.pair else None,
        "occurred_at": envelope.occurred_at,
        "received_at": envelope.received_at,
        "deduplication_key": envelope.deduplication_key,
        "correlation_id": envelope.correlation_id,
        "source": envelope.source,
        "schema_version": envelope.schema_version,
        "attempts": 0,
        "payload": dict(envelope.payload),
    }


def _to_stored(row: EventRow) -> StoredEvent:
    envelope = EventEnvelope(
        schema_version=row.schema_version,
        event_id=row.id,
        type=EventType(row.type),
        severity=EventSeverity(row.severity),
        entity_id=row.entity_id,
        pair=Pair(row.pair) if row.pair else None,
        occurred_at=row.occurred_at,
        received_at=row.received_at,
        deduplication_key=row.deduplication_key,
        correlation_id=row.correlation_id,
        source=row.source,
        payload=dict(row.payload),
    )
    return StoredEvent(
        envelope,
        status=EventStatus(row.status),
        attempts=row.attempts,
        last_error=row.last_error,
    )


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------


class PostgresEventRepository:
    """Outbox PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def publish(self, envelope: EventEnvelope) -> bool:
        self._session.add(EventRow(**_to_row(envelope)))
        try:
            await self._session.commit()
        except IntegrityError:
            # `uq_events_deduplication_key` : le fait est deja connu.
            await self._session.rollback()
            return False
        return True

    async def claim_batch(self, limit: int, *, now: datetime | None = None) -> list[StoredEvent]:
        at = now or utc_now()
        statement = (
            select(EventRow)
            .where(EventRow.status == EventStatus.PENDING.value)
            .order_by(EventRow.occurred_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = list((await self._session.scalars(statement)).all())
        for row in rows:
            row.status = EventStatus.PROCESSING.value
            row.updated_at = at
        await self._session.commit()
        return [_to_stored(row) for row in rows]

    async def mark_processed(self, event_id: UUID, *, now: datetime | None = None) -> None:
        at = now or utc_now()
        row = await self._session.get(EventRow, event_id)
        if row is None:  # pragma: no cover - garde-fou
            return
        row.status = EventStatus.PROCESSED.value
        row.processed_at = at
        row.updated_at = at
        await self._session.commit()

    async def mark_failed(
        self,
        event_id: UUID,
        error: str,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        now: datetime | None = None,
    ) -> EventStatus:
        at = now or utc_now()
        row = await self._session.get(EventRow, event_id)
        if row is None:  # pragma: no cover - garde-fou
            return EventStatus.DEAD_LETTER
        row.attempts += 1
        row.last_error = error[:2000]
        row.updated_at = at
        status = EventStatus.DEAD_LETTER if row.attempts >= max_attempts else EventStatus.PENDING
        row.status = status.value
        await self._session.commit()
        return status

    async def count_by_status(self) -> dict[EventStatus, int]:
        rows = (await self._session.scalars(select(EventRow))).all()
        counts: dict[EventStatus, int] = {}
        for row in rows:
            status = EventStatus(row.status)
            counts[status] = counts.get(status, 0) + 1
        return counts

    async def list_recent(self, limit: int = 50) -> list[StoredEvent]:
        statement = select(EventRow).order_by(EventRow.occurred_at.desc()).limit(limit)
        return [_to_stored(row) for row in (await self._session.scalars(statement)).all()]


# ---------------------------------------------------------------------------
# Memoire
# ---------------------------------------------------------------------------


class InMemoryEventRepository:
    """Memes garanties de deduplication et d'exclusion, en memoire."""

    def __init__(self) -> None:
        self._events: dict[UUID, StoredEvent] = {}
        self._keys: set[str] = set()

    async def publish(self, envelope: EventEnvelope) -> bool:
        if envelope.deduplication_key in self._keys:
            return False
        self._keys.add(envelope.deduplication_key)
        self._events[envelope.event_id] = StoredEvent(
            envelope, status=EventStatus.PENDING, attempts=0
        )
        return True

    async def claim_batch(self, limit: int, *, now: datetime | None = None) -> list[StoredEvent]:
        pending = sorted(
            (event for event in self._events.values() if event.status is EventStatus.PENDING),
            key=lambda event: event.envelope.occurred_at,
        )[:limit]
        for event in pending:
            event.status = EventStatus.PROCESSING
        return pending

    async def mark_processed(self, event_id: UUID, *, now: datetime | None = None) -> None:
        event = self._events.get(event_id)
        if event is not None:
            event.status = EventStatus.PROCESSED

    async def mark_failed(
        self,
        event_id: UUID,
        error: str,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        now: datetime | None = None,
    ) -> EventStatus:
        event = self._events.get(event_id)
        if event is None:  # pragma: no cover - garde-fou
            return EventStatus.DEAD_LETTER
        event.attempts += 1
        event.last_error = error
        event.status = (
            EventStatus.DEAD_LETTER if event.attempts >= max_attempts else EventStatus.PENDING
        )
        return event.status

    async def count_by_status(self) -> dict[EventStatus, int]:
        counts: dict[EventStatus, int] = {}
        for event in self._events.values():
            counts[event.status] = counts.get(event.status, 0) + 1
        return counts

    async def list_recent(self, limit: int = 50) -> list[StoredEvent]:
        return sorted(
            self._events.values(), key=lambda event: event.envelope.occurred_at, reverse=True
        )[:limit]

    def __len__(self) -> int:
        return len(self._events)

    def of_type(self, event_type: EventType) -> list[StoredEvent]:
        return [event for event in self._events.values() if event.type is event_type]


def stale_threshold(now: datetime, *, minutes: int) -> datetime:
    """Instant au-dela duquel une donnee est consideree perimee (PLAN section 157)."""
    return now - timedelta(minutes=minutes)


__all__ = [
    "DEFAULT_MAX_ATTEMPTS",
    "EventRepository",
    "InMemoryEventRepository",
    "PostgresEventRepository",
    "StoredEvent",
    "stale_threshold",
]
