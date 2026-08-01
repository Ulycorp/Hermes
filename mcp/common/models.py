"""Contrats d'entree partages par plusieurs serveurs MCP.

Un modele n'atterrit ici que s'il est demande par **deux** domaines au moins :
un contrat partage par un seul serveur appartient a ce serveur. Meme principe
que `apps/common/app_factory.py` — la mecanique commune vit a un seul endroit,
et n'est jamais reecrite par serveur.
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import EventTier
from domain.models import CurrencyCode, UtcDatetime
from engines.calendar import ScheduledEvent


class ScheduledEventInput(BaseModel):
    """Publication datee transmise a un outil, image de `ScheduledEvent`.

    `engines.calendar.ScheduledEvent` est une dataclass : elle n'expose aucun
    schema JSON et ne peut donc pas etre un argument d'outil. Ce modele en est
    l'image validee, et `to_event` la seule traduction du systeme — deux
    conversions ecrites separement finiraient par diverger sur la casse d'une
    categorie ou le nom d'un tier, c'est-a-dire sur la duree d'un silence.

    Aucun champ n'a de valeur par defaut : un evenement dont la categorie ou le
    tier serait devine ici recevrait une fenetre de silence choisie par ce
    module plutot que par le calendrier. C'est au calendrier de decider qu'un
    tier inconnu retombe sur le tier 1 — couvrir de trop coute une fenetre
    d'inaction, couvrir de moins coute un spike.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
    currency: CurrencyCode
    #: Cle de politique de blackout (`US_TIER_1`, `ECB`, `FOMC`...).
    category: str = Field(min_length=1)
    tier: EventTier
    #: Horaire **reel** de la publication, jamais un horaire typique.
    scheduled_at_utc: UtcDatetime

    def to_event(self) -> ScheduledEvent:
        return ScheduledEvent(
            event_id=self.event_id,
            currency=self.currency,
            category=self.category,
            tier=self.tier.value,
            scheduled_at_utc=self.scheduled_at_utc,
        )


__all__ = ["ScheduledEventInput"]
