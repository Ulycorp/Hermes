"""Broker simule et deterministe (PLAN section 60).

Capacites imposees par le document : place, fill, cancel, modify, close,
declenchement SL, declenchement TP, simulation de slippage, deconnexion.

Aucun aleatoire : le prix est pilote explicitement par `set_price` et
`advance_price`, le slippage est un parametre fixe. Le meme scenario produit
toujours le meme resultat — condition des tests de simulation (MASTER §33).

Conventions documentees :

- **stop avant target** : si un mouvement de prix franchit les deux dans la
  meme etape, le stop est retenu. Hypothese pessimiste standard, faute de
  connaitre le chemin intra-bougie.
- **slippage defavorable** : toujours applique contre la position (achat plus
  cher, vente moins chere), y compris sur les stops (gap, sheet section 31).
"""

from decimal import Decimal
from typing import Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.clock import utc_now
from domain.enums import (
    BrokerEnvironment,
    CloseReason,
    Direction,
    OrderSide,
    OrderStatus,
    OrderType,
)
from domain.models import (
    BrokerAccount,
    BrokerOrder,
    BrokerOrderRequest,
    BrokerPosition,
    Money,
    Pair,
    Price,
)
from infrastructure.broker.errors import (
    BrokerUnavailable,
    DuplicateClientOrderId,
    OrderRejected,
    UnknownOrder,
    UnknownPosition,
)


class MockBrokerConfig(BaseModel):
    """Parametres de simulation, tous deterministes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Slippage applique a chaque execution, en unites de cotation.
    slippage: Decimal = Field(default=Decimal(0), ge=0)
    #: Slippage supplementaire au declenchement d'un stop (gap).
    stop_slippage: Decimal = Field(default=Decimal(0), ge=0)
    #: Demi-spread ajoute/retire du prix mid.
    half_spread: Decimal = Field(default=Decimal(0), ge=0)

    @model_validator(mode="after")
    def _check(self) -> Self:
        return self


class MockBroker:
    """Implementation en memoire de `BrokerAdapter`.

    Usage : developpement, tests, simulation acceleree. Jamais une source de
    verite.
    """

    def __init__(
        self,
        *,
        balance: Money,
        account_id: str = "demo-account",
        config: MockBrokerConfig | None = None,
    ) -> None:
        self._account_id = account_id
        self._balance = balance
        self._config = config or MockBrokerConfig()
        self._orders: dict[str, BrokerOrder] = {}
        self._by_client_id: dict[str, str] = {}
        self._positions: dict[str, BrokerPosition] = {}
        self._prices: dict[str, Decimal] = {}
        self._connected = True
        self._reject_reason: str | None = None
        self._realized: Decimal = Decimal(0)

    # -- Identite --------------------------------------------------------

    @property
    def name(self) -> str:
        return "mock"

    @property
    def environment(self) -> BrokerEnvironment:
        """Toujours DEMO : ce broker ne peut pas etre confondu avec le reel."""
        return BrokerEnvironment.DEMO

    # -- Pilotage de la simulation ---------------------------------------

    def set_price(self, pair: Pair, price: Decimal) -> None:
        """Fixe le prix mid sans declencher de stop ni de target."""
        self._prices[str(pair)] = price

    def advance_price(self, pair: Pair, price: Decimal) -> list[BrokerPosition]:
        """Deplace le prix et declenche les stops/targets atteints.

        Returns:
            Les positions cloturees par ce mouvement, dans l'ordre
            d'identifiant pour un resultat stable.
        """
        self._prices[str(pair)] = price
        closed: list[BrokerPosition] = []
        for position_id in sorted(self._positions):
            position = self._positions[position_id]
            if not position.is_open or position.pair != pair:
                continue
            triggered = self._triggered_exit(position, price)
            if triggered is None:
                continue
            exit_price, reason = triggered
            closed.append(self._close(position, exit_price, reason))
        return closed

    def disconnect(self) -> None:
        """Simule une perte de connexion : toute operation leve."""
        self._connected = False

    def reconnect(self) -> None:
        self._connected = True

    def reject_next_orders(self, reason: str) -> None:
        """Force le refus explicite des prochains ordres."""
        self._reject_reason = reason

    def accept_orders(self) -> None:
        self._reject_reason = None

    def drop_position(self, broker_position_id: str) -> None:
        """Supprime une position cote broker sans prevenir : cree un ecart
        `MISSING_BROKER` pour tester la reconciliation (PLAN section 65)."""
        self._positions.pop(broker_position_id, None)

    def inject_position(self, position: BrokerPosition) -> None:
        """Ajoute une position inconnue du systeme (`MISSING_LOCAL`)."""
        self._positions[position.broker_position_id] = position

    # -- Lecture ---------------------------------------------------------

    async def get_account(self) -> BrokerAccount:
        self._require_connection()
        equity = self._balance.amount + self._realized
        return BrokerAccount(
            account_id=self._account_id,
            currency=self._balance.currency,
            balance=self._balance,
            equity=Money(amount=equity, currency=self._balance.currency),
            open_position_count=sum(1 for p in self._positions.values() if p.is_open),
        )

    async def get_positions(self) -> list[BrokerPosition]:
        self._require_connection()
        return [
            self._positions[key] for key in sorted(self._positions) if self._positions[key].is_open
        ]

    async def get_orders(self) -> list[BrokerOrder]:
        self._require_connection()
        return [
            self._orders[key]
            for key in sorted(self._orders)
            if not self._orders[key].status.is_terminal
        ]

    # -- Ecriture --------------------------------------------------------

    async def place_order(self, request: BrokerOrderRequest) -> BrokerOrder:
        self._require_connection()

        existing = self._by_client_id.get(request.client_order_id)
        if existing is not None:
            # Idempotence cote broker : le meme identifiant client ne cree
            # jamais un second ordre (PLAN section 64).
            msg = f"client_order_id deja connu : {request.client_order_id}"
            raise DuplicateClientOrderId(msg)

        if self._reject_reason is not None:
            raise OrderRejected(self._reject_reason)

        now = utc_now()
        broker_order_id = f"ord-{uuid4().hex[:12]}"
        order = BrokerOrder(
            broker_order_id=broker_order_id,
            client_order_id=request.client_order_id,
            pair=request.pair,
            side=request.side,
            order_type=request.order_type,
            quantity=request.quantity,
            requested_price=request.requested_price,
            status=OrderStatus.SUBMITTED,
            created_at=now,
        )
        self._orders[broker_order_id] = order
        self._by_client_id[request.client_order_id] = broker_order_id

        if request.order_type is OrderType.MARKET:
            order = self._fill(order, request, self._fill_price(request))
        return order

    async def cancel_order(self, broker_order_id: str) -> BrokerOrder:
        self._require_connection()
        order = self._orders.get(broker_order_id)
        if order is None:
            raise UnknownOrder(broker_order_id)
        if order.status.is_terminal:
            return order
        cancelled = order.model_copy(update={"status": OrderStatus.CANCELLED})
        self._orders[broker_order_id] = cancelled
        return cancelled

    async def modify_stop(self, broker_position_id: str, stop: Price) -> BrokerPosition:
        self._require_connection()
        position = self._open_position(broker_position_id)
        updated = position.model_copy(update={"stop": stop})
        self._positions[broker_position_id] = updated
        return updated

    async def modify_target(self, broker_position_id: str, target: Price) -> BrokerPosition:
        self._require_connection()
        position = self._open_position(broker_position_id)
        updated = position.model_copy(update={"target": target})
        self._positions[broker_position_id] = updated
        return updated

    async def close_position(self, broker_position_id: str) -> BrokerPosition:
        self._require_connection()
        position = self._open_position(broker_position_id)
        price = self._prices.get(str(position.pair), position.entry_price.value)
        return self._close(position, Price(price), CloseReason.STRATEGY_CLOSE)

    # -- Interne ---------------------------------------------------------

    def _require_connection(self) -> None:
        if not self._connected:
            msg = "broker injoignable (simulation de deconnexion)"
            raise BrokerUnavailable(msg)

    def _open_position(self, broker_position_id: str) -> BrokerPosition:
        position = self._positions.get(broker_position_id)
        if position is None or not position.is_open:
            raise UnknownPosition(broker_position_id)
        return position

    def _fill_price(self, request: BrokerOrderRequest) -> Price:
        """Prix d'execution : reference + demi-spread + slippage defavorable."""
        reference = self._prices.get(str(request.pair), request.requested_price.value)
        adverse = self._config.half_spread + self._config.slippage
        if request.side is OrderSide.BUY:
            return Price(reference + adverse)
        return Price(reference - adverse)

    def _fill(self, order: BrokerOrder, request: BrokerOrderRequest, price: Price) -> BrokerOrder:
        now = utc_now()
        direction = Direction.LONG if request.side is OrderSide.BUY else Direction.SHORT
        position_id = f"pos-{uuid4().hex[:12]}"
        self._positions[position_id] = BrokerPosition(
            broker_position_id=position_id,
            client_order_id=request.client_order_id,
            pair=request.pair,
            direction=direction,
            quantity=request.quantity,
            entry_price=price,
            stop=request.stop,
            target=request.target,
            opened_at=now,
        )
        filled = order.model_copy(
            update={
                "status": OrderStatus.FILLED,
                "filled_price": price,
                "filled_at": now,
                "broker_position_id": position_id,
            }
        )
        self._orders[order.broker_order_id] = filled
        return filled

    def _triggered_exit(
        self, position: BrokerPosition, price: Decimal
    ) -> tuple[Price, CloseReason] | None:
        """Stop ou target atteint ? Le stop prime en cas d'ambiguite."""
        if position.direction is Direction.LONG:
            if position.stop is not None and price <= position.stop.value:
                return Price(position.stop.value - self._config.stop_slippage), (
                    CloseReason.STOP_HIT
                )
            if position.target is not None and price >= position.target.value:
                return position.target, CloseReason.TARGET_HIT
            return None
        if position.stop is not None and price >= position.stop.value:
            return Price(position.stop.value + self._config.stop_slippage), (CloseReason.STOP_HIT)
        if position.target is not None and price <= position.target.value:
            return position.target, CloseReason.TARGET_HIT
        return None

    def _close(
        self, position: BrokerPosition, exit_price: Price, reason: CloseReason
    ) -> BrokerPosition:
        move = exit_price.value - position.entry_price.value
        if position.direction is Direction.SHORT:
            move = -move
        pnl = move * position.quantity
        self._realized += pnl
        closed = position.model_copy(
            update={
                "closed_at": utc_now(),
                "realized_pnl": Money(amount=pnl, currency=self._balance.currency),
                "close_reason": reason,
            }
        )
        self._positions[position.broker_position_id] = closed
        return closed
