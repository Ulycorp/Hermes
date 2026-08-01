"""Persistance des instantanes de position (PLAN section 94).

Table append-only : un instantane n'est jamais corrige, un nouveau est pris.
C'est ce qui rend la reconstruction du chemin de prix fiable en post-trade
(PLAN sections 100-101) — une ligne modifiable ne serait plus une preuve.
"""

from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import Direction
from domain.models import Pair, PositionSnapshot, Price
from infrastructure.db.models import PositionSnapshotRow


class SnapshotRepository(Protocol):
    """Contrat de persistance des instantanes."""

    async def insert(self, snapshot: PositionSnapshot) -> None: ...

    async def list_for_position(
        self, position_id: str, *, limit: int = 1000
    ) -> list[PositionSnapshot]:
        """Instantanes d'une position, en ordre chronologique croissant."""
        ...

    async def latest_for_position(self, position_id: str) -> PositionSnapshot | None: ...


def _values(snapshot: PositionSnapshot) -> dict[str, Any]:
    return {
        "id": snapshot.id,
        "position_id": snapshot.position_id,
        "correlation_id": snapshot.correlation_id,
        "pair": str(snapshot.pair),
        "direction": snapshot.direction.value,
        "at": snapshot.at,
        "mark": snapshot.mark.value,
        "mark_time": snapshot.mark_time,
        "entry": snapshot.entry.value,
        "stop": snapshot.stop.value if snapshot.stop else None,
        "target": snapshot.target.value if snapshot.target else None,
        "quantity": snapshot.quantity,
        "unrealized_pnl": snapshot.unrealized_pnl,
        "pnl_currency": snapshot.pnl_currency,
        "stop_distance": snapshot.stop_distance,
        "target_distance": snapshot.target_distance,
        "r_multiple": snapshot.r_multiple,
    }


def _to_domain(row: PositionSnapshotRow) -> PositionSnapshot:
    return PositionSnapshot(
        id=row.id,
        source="position-monitor",
        created_at=row.created_at,
        updated_at=row.updated_at,
        correlation_id=row.correlation_id,
        position_id=row.position_id,
        pair=Pair(row.pair),
        direction=Direction(row.direction),
        at=row.at,
        mark=Price(row.mark),
        mark_time=row.mark_time,
        entry=Price(row.entry),
        stop=Price(row.stop) if row.stop is not None else None,
        target=Price(row.target) if row.target is not None else None,
        quantity=row.quantity,
        unrealized_pnl=row.unrealized_pnl,
        pnl_currency=row.pnl_currency,
        stop_distance=row.stop_distance,
        target_distance=row.target_distance,
        r_multiple=row.r_multiple,
    )


class PostgresSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert(self, snapshot: PositionSnapshot) -> None:
        self._session.add(PositionSnapshotRow(**_values(snapshot)))
        await self._session.commit()

    async def list_for_position(
        self, position_id: str, *, limit: int = 1000
    ) -> list[PositionSnapshot]:
        statement = (
            select(PositionSnapshotRow)
            .where(PositionSnapshotRow.position_id == position_id)
            .order_by(PositionSnapshotRow.at)
            .limit(limit)
        )
        return [_to_domain(row) for row in (await self._session.scalars(statement)).all()]

    async def latest_for_position(self, position_id: str) -> PositionSnapshot | None:
        statement = (
            select(PositionSnapshotRow)
            .where(PositionSnapshotRow.position_id == position_id)
            .order_by(PositionSnapshotRow.at.desc())
            .limit(1)
        )
        row = (await self._session.scalars(statement)).first()
        return _to_domain(row) if row is not None else None


class InMemorySnapshotRepository:
    def __init__(self) -> None:
        self._snapshots: list[PositionSnapshot] = []

    async def insert(self, snapshot: PositionSnapshot) -> None:
        self._snapshots.append(snapshot)

    async def list_for_position(
        self, position_id: str, *, limit: int = 1000
    ) -> list[PositionSnapshot]:
        matching = [s for s in self._snapshots if s.position_id == position_id]
        return sorted(matching, key=lambda s: s.at)[:limit]

    async def latest_for_position(self, position_id: str) -> PositionSnapshot | None:
        matching = await self.list_for_position(position_id)
        return matching[-1] if matching else None

    def __len__(self) -> int:
        return len(self._snapshots)


def time_in_trade(opened_at: datetime, closed_at: datetime) -> int:
    """Duree du trade en secondes (PLAN section 101)."""
    return max(0, int((closed_at - opened_at).total_seconds()))


__all__ = [
    "InMemorySnapshotRepository",
    "PostgresSnapshotRepository",
    "SnapshotRepository",
    "time_in_trade",
]
