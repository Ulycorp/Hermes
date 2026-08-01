"""Contrats d'entree/sortie des Broker MCP (MASTER section 8.6)."""

from pydantic import BaseModel, ConfigDict, Field

from domain.models import BrokerOrder, BrokerOrderRequest, BrokerPosition, Price, UtcDatetime


class EmptyQuery(BaseModel):
    """Aucun argument : la verite du broker n'a pas de filtre."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class BrokerPositionList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    as_of: UtcDatetime
    positions: list[BrokerPosition] = Field(default_factory=list)


class BrokerOrderList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    as_of: UtcDatetime
    orders: list[BrokerOrder] = Field(default_factory=list)


class Fill(BaseModel):
    """Execution partielle ou totale d'un ordre chez le broker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    broker_order_id: str = Field(min_length=1)
    client_order_id: str = Field(min_length=1)
    filled_price: Price
    filled_quantity: float = Field(gt=0)
    filled_at: UtcDatetime


class FillList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker: str = Field(min_length=1)
    as_of: UtcDatetime
    fills: list[Fill] = Field(default_factory=list)


class PlaceOrderCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request: BrokerOrderRequest


class CancelOrderCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker_order_id: str = Field(min_length=1)


class ModifyStopCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker_position_id: str = Field(min_length=1)
    stop: Price


class ModifyTargetCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker_position_id: str = Field(min_length=1)
    target: Price


class ClosePositionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    broker_position_id: str = Field(min_length=1)
