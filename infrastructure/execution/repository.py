"""Persistance de l'execution : ordres et positions (PLAN sections 61, 64).

Les trois garanties d'idempotence sont portees par la **base**, pas par du
code applicatif : `execution_request_id`, `client_order_id` et `approval_id`
sont uniques. Seule la base peut trancher une course entre deux requetes
concurrentes.

Le depot traduit les violations de contraintes en exceptions metier : le
Gateway ne connait ni SQLAlchemy ni PostgreSQL.
"""

from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import Direction, OrderSide, OrderStatus, OrderType, PositionState
from domain.models import Money, Order, Pair, Position, Price
from infrastructure.db.models import OrderRow, PositionRow

#: Statuts d'ordre non terminaux : l'issue peut encore changer. `UNKNOWN` en
#: fait partie — un ordre dont la reponse broker s'est perdue reste a
#: reconcilier, jamais a oublier (EXEC-012).
ACTIVE_ORDER_STATUSES: tuple[OrderStatus, ...] = (
    OrderStatus.PENDING,
    OrderStatus.SUBMITTED,
    OrderStatus.UNKNOWN,
)


class DuplicateExecutionRequest(Exception):
    """`execution_request_id` deja traite : rejeu (EXEC-007)."""


class ApprovalAlreadyUsed(Exception):
    """Ce jeton d'approbation a deja finance un ordre (EXEC-004)."""


class DuplicateClientOrder(Exception):
    """`client_order_id` deja utilise (EXEC-008)."""


class ExecutionRepository(Protocol):
    """Contrat de persistance de l'execution."""

    async def find_order_by_request(self, execution_request_id: UUID) -> Order | None: ...

    async def insert_order(self, order: Order) -> None:
        """Insere l'ordre en reservant ses trois cles d'unicite.

        Raises:
            DuplicateExecutionRequest / ApprovalAlreadyUsed /
            DuplicateClientOrder selon la contrainte violee.
        """
        ...

    async def update_order(self, order: Order) -> None: ...

    async def insert_position(self, position: Position) -> None: ...

    async def update_position(self, position: Position) -> None: ...

    async def get_position(self, position_id: UUID) -> Position | None: ...

    async def find_position_by_broker_id(self, broker_position_id: str) -> Position | None: ...

    async def list_open_positions(self) -> list[Position]:
        """Positions locales non cloturees, pour la reconciliation."""
        ...

    async def list_orders_needing_reconciliation(self) -> list[Order]:
        """Ordres dont l'issue broker est restee inconnue (EXEC-012)."""
        ...

    async def list_positions(self, *, include_closed: bool = False) -> list[Position]:
        """Positions locales, ordre chronologique d'ouverture.

        Lecture pure, ajoutee pour le Portfolio MCP (MASTER section 8.4).
        """
        ...

    async def list_orders(self, *, active_only: bool = False) -> list[Order]:
        """Ordres locaux ; `active_only` limite aux statuts non terminaux."""
        ...


# ---------------------------------------------------------------------------
# Conversions
# ---------------------------------------------------------------------------


def _order_values(order: Order) -> dict[str, Any]:
    return {
        "id": order.id,
        "execution_request_id": order.execution_request_id,
        "client_order_id": order.client_order_id,
        "approval_id": order.approval_id,
        "decision_id": order.decision_id,
        "correlation_id": order.correlation_id,
        "pair": str(order.pair),
        "direction": order.direction.value,
        "side": order.side.value,
        "order_type": order.order_type.value,
        "quantity": order.quantity,
        "filled_quantity": order.filled_quantity,
        "requested_price": order.requested_price.value,
        "filled_price": order.filled_price.value if order.filled_price else None,
        "stop": order.stop.value,
        "target": order.target.value,
        "status": order.status.value,
        "broker_order_id": order.broker_order_id,
        "broker_position_id": order.broker_position_id,
        "reject_reason": order.reject_reason,
        "slippage": order.slippage,
        "slippage_breach": order.slippage_breach,
        "needs_reconciliation": order.needs_reconciliation,
        "submitted_at": order.submitted_at,
        "filled_at": order.filled_at,
        "closed_at": order.closed_at,
    }


def _order_to_domain(row: OrderRow) -> Order:
    return Order(
        id=row.id,
        source="execution-gateway",
        created_at=row.created_at,
        updated_at=row.updated_at,
        correlation_id=row.correlation_id,
        execution_request_id=row.execution_request_id,
        client_order_id=row.client_order_id,
        approval_id=row.approval_id,
        decision_id=row.decision_id,
        pair=Pair(row.pair),
        direction=Direction(row.direction),
        side=OrderSide(row.side),
        order_type=OrderType(row.order_type),
        quantity=row.quantity,
        filled_quantity=row.filled_quantity,
        requested_price=Price(row.requested_price),
        filled_price=Price(row.filled_price) if row.filled_price is not None else None,
        stop=Price(row.stop),
        target=Price(row.target),
        status=OrderStatus(row.status),
        broker_order_id=row.broker_order_id,
        broker_position_id=row.broker_position_id,
        reject_reason=row.reject_reason,
        slippage=row.slippage,
        slippage_breach=row.slippage_breach,
        needs_reconciliation=row.needs_reconciliation,
        submitted_at=row.submitted_at,
        filled_at=row.filled_at,
        closed_at=row.closed_at,
    )


def _position_values(position: Position) -> dict[str, Any]:
    return {
        "id": position.id,
        "correlation_id": position.correlation_id,
        "decision_id": position.decision_id,
        "setup_id": position.setup_id,
        "pair": str(position.pair),
        "direction": position.direction.value,
        "state": position.state.value,
        "quantity": position.quantity,
        "requested_entry": (position.requested_entry.value if position.requested_entry else None),
        "filled_entry": position.filled_entry.value if position.filled_entry else None,
        "stop": position.stop.value if position.stop else None,
        "target": position.target.value if position.target else None,
        "broker_position_id": position.broker_position_id,
        "client_order_id": position.client_order_id,
        "opened_at": position.opened_at,
        "closed_at": position.closed_at,
        "realized_pnl": position.realized_pnl.amount if position.realized_pnl else None,
        "currency": position.realized_pnl.currency if position.realized_pnl else None,
        "slippage": position.slippage,
    }


def _position_to_domain(row: PositionRow) -> Position:
    realized = (
        Money(amount=row.realized_pnl, currency=row.currency)
        if row.realized_pnl is not None and row.currency is not None
        else None
    )
    return Position(
        id=row.id,
        source="execution-gateway",
        created_at=row.created_at,
        updated_at=row.updated_at,
        correlation_id=row.correlation_id,
        decision_id=row.decision_id,
        setup_id=row.setup_id,
        pair=Pair(row.pair),
        direction=Direction(row.direction),
        state=PositionState(row.state),
        quantity=row.quantity,
        requested_entry=Price(row.requested_entry) if row.requested_entry else None,
        filled_entry=Price(row.filled_entry) if row.filled_entry else None,
        stop=Price(row.stop) if row.stop else None,
        target=Price(row.target) if row.target else None,
        broker_position_id=row.broker_position_id,
        client_order_id=row.client_order_id,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        realized_pnl=realized,
        slippage=row.slippage,
    )


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------


_CONSTRAINT_ERRORS = {
    "uq_orders_execution_request_id": DuplicateExecutionRequest,
    "uq_orders_client_order_id": DuplicateClientOrder,
    "uq_orders_approval_id": ApprovalAlreadyUsed,
}


class PostgresExecutionRepository:
    """Implementation PostgreSQL de `ExecutionRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_order_by_request(self, execution_request_id: UUID) -> Order | None:
        statement = select(OrderRow).where(OrderRow.execution_request_id == execution_request_id)
        row = (await self._session.scalars(statement)).first()
        return _order_to_domain(row) if row is not None else None

    async def insert_order(self, order: Order) -> None:
        self._session.add(OrderRow(**_order_values(order)))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise self._translate(exc) from exc

    async def update_order(self, order: Order) -> None:
        row = await self._session.get(OrderRow, order.id)
        if row is None:  # pragma: no cover - garde-fou
            msg = f"ordre introuvable : {order.id}"
            raise LookupError(msg)
        for key, value in _order_values(order).items():
            setattr(row, key, value)
        await self._session.commit()

    async def insert_position(self, position: Position) -> None:
        self._session.add(PositionRow(**_position_values(position)))
        await self._session.commit()

    async def update_position(self, position: Position) -> None:
        row = await self._session.get(PositionRow, position.id)
        if row is None:  # pragma: no cover - garde-fou
            msg = f"position introuvable : {position.id}"
            raise LookupError(msg)
        for key, value in _position_values(position).items():
            setattr(row, key, value)
        await self._session.commit()

    async def get_position(self, position_id: UUID) -> Position | None:
        row = await self._session.get(PositionRow, position_id)
        return _position_to_domain(row) if row is not None else None

    async def find_position_by_broker_id(self, broker_position_id: str) -> Position | None:
        statement = select(PositionRow).where(PositionRow.broker_position_id == broker_position_id)
        row = (await self._session.scalars(statement)).first()
        return _position_to_domain(row) if row is not None else None

    async def list_open_positions(self) -> list[Position]:
        statement = (
            select(PositionRow)
            .where(PositionRow.closed_at.is_(None))
            .order_by(PositionRow.opened_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_position_to_domain(row) for row in rows]

    async def list_orders_needing_reconciliation(self) -> list[Order]:
        statement = (
            select(OrderRow)
            .where(OrderRow.needs_reconciliation.is_(True))
            .order_by(OrderRow.created_at)
        )
        rows = (await self._session.scalars(statement)).all()
        return [_order_to_domain(row) for row in rows]

    async def list_positions(self, *, include_closed: bool = False) -> list[Position]:
        statement = select(PositionRow).order_by(PositionRow.created_at)
        if not include_closed:
            statement = statement.where(PositionRow.closed_at.is_(None))
        rows = (await self._session.scalars(statement)).all()
        return [_position_to_domain(row) for row in rows]

    async def list_orders(self, *, active_only: bool = False) -> list[Order]:
        statement = select(OrderRow).order_by(OrderRow.created_at)
        if active_only:
            statement = statement.where(
                OrderRow.status.in_([status.value for status in ACTIVE_ORDER_STATUSES])
            )
        rows = (await self._session.scalars(statement)).all()
        return [_order_to_domain(row) for row in rows]

    @staticmethod
    def _translate(exc: IntegrityError) -> Exception:
        """Traduit une violation de contrainte en exception metier."""
        message = str(exc.orig) if exc.orig is not None else str(exc)
        for constraint, error in _CONSTRAINT_ERRORS.items():
            if constraint in message:
                return error(constraint)
        return exc


# ---------------------------------------------------------------------------
# Memoire
# ---------------------------------------------------------------------------


class InMemoryExecutionRepository:
    """Implementation en memoire, memes garanties d'unicite."""

    def __init__(self) -> None:
        self._orders: dict[UUID, Order] = {}
        self._by_request: dict[UUID, UUID] = {}
        self._by_client_id: dict[str, UUID] = {}
        self._by_approval: dict[UUID, UUID] = {}
        self._positions: dict[UUID, Position] = {}

    async def find_order_by_request(self, execution_request_id: UUID) -> Order | None:
        order_id = self._by_request.get(execution_request_id)
        return self._orders.get(order_id) if order_id is not None else None

    async def insert_order(self, order: Order) -> None:
        if order.execution_request_id in self._by_request:
            raise DuplicateExecutionRequest(str(order.execution_request_id))
        if order.client_order_id in self._by_client_id:
            raise DuplicateClientOrder(order.client_order_id)
        if order.approval_id in self._by_approval:
            raise ApprovalAlreadyUsed(str(order.approval_id))
        self._orders[order.id] = order
        self._by_request[order.execution_request_id] = order.id
        self._by_client_id[order.client_order_id] = order.id
        self._by_approval[order.approval_id] = order.id

    async def update_order(self, order: Order) -> None:
        self._orders[order.id] = order

    async def insert_position(self, position: Position) -> None:
        self._positions[position.id] = position

    async def update_position(self, position: Position) -> None:
        self._positions[position.id] = position

    async def get_position(self, position_id: UUID) -> Position | None:
        return self._positions.get(position_id)

    async def find_position_by_broker_id(self, broker_position_id: str) -> Position | None:
        for position in self._positions.values():
            if position.broker_position_id == broker_position_id:
                return position
        return None

    async def list_open_positions(self) -> list[Position]:
        return sorted(
            (p for p in self._positions.values() if p.closed_at is None),
            key=lambda p: p.opened_at or _EPOCH,
        )

    async def list_orders_needing_reconciliation(self) -> list[Order]:
        return [order for order in self._orders.values() if order.needs_reconciliation]

    async def list_positions(self, *, include_closed: bool = False) -> list[Position]:
        positions = [
            position
            for position in self._positions.values()
            if include_closed or position.closed_at is None
        ]
        return sorted(positions, key=lambda position: position.created_at)

    async def list_orders(self, *, active_only: bool = False) -> list[Order]:
        orders = [
            order
            for order in self._orders.values()
            if not active_only or order.status in ACTIVE_ORDER_STATUSES
        ]
        return sorted(orders, key=lambda order: order.created_at)

    def __len__(self) -> int:
        return len(self._orders)


#: Sentinelle de tri pour les positions sans `opened_at` (jamais remplies).
_EPOCH = datetime.min.replace(tzinfo=UTC)


__all__ = [
    "ACTIVE_ORDER_STATUSES",
    "ApprovalAlreadyUsed",
    "DuplicateClientOrder",
    "DuplicateExecutionRequest",
    "ExecutionRepository",
    "InMemoryExecutionRepository",
    "PostgresExecutionRepository",
]
