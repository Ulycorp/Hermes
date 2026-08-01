"""Contrat d'evenement de l'Event Bus (MASTER section 14, PLAN sections 88-89)."""

from datetime import datetime
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from domain.clock import ensure_utc, utc_now
from domain.enums import EventSeverity, EventType
from domain.models.common import SCHEMA_VERSION, Pair, SemVer, UtcDatetime


class EventEnvelope(BaseModel):
    """Enveloppe standard de tout evenement du systeme.

    `deduplication_key` est la garantie d'idempotence de l'Event Bus
    (MASTER section 30) : deux emissions du meme fait produisent la meme cle
    et le second exemplaire est ignore.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: SemVer = SCHEMA_VERSION
    event_id: UUID = Field(default_factory=uuid4)
    type: EventType
    severity: EventSeverity = EventSeverity.INFO
    entity_id: str | None = None
    pair: Pair | None = None
    occurred_at: UtcDatetime
    received_at: UtcDatetime = Field(default_factory=utc_now)
    deduplication_key: str = Field(default="", max_length=255)
    correlation_id: UUID | None = None
    source: str = Field(min_length=1)
    payload: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _fill_deduplication_key(self) -> Self:
        if not self.deduplication_key:
            # Le modele est frozen : on passe par __dict__ pour completer la
            # valeur derivee sans exposer de setter public.
            object.__setattr__(
                self,
                "deduplication_key",
                build_deduplication_key(
                    event_type=self.type,
                    occurred_at=self.occurred_at,
                    pair=self.pair,
                    entity_id=self.entity_id,
                ),
            )
        return self


def build_deduplication_key(
    *,
    event_type: EventType,
    occurred_at: datetime,
    pair: Pair | None = None,
    entity_id: str | None = None,
) -> str:
    """Construit la cle de deduplication canonique.

    Format (PLAN section 89) :
        `CANDLE_H1_CLOSED:EUR_USD:2026-08-01T15:00:00Z`

    Le segment paire vaut `-` lorsque l'evenement n'est pas lie a une paire ;
    l'identifiant d'entite n'est ajoute que s'il est present.
    """
    stamp = ensure_utc(occurred_at).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [event_type.value, str(pair) if pair is not None else "-", stamp]
    if entity_id:
        parts.append(entity_id)
    return ":".join(parts)
