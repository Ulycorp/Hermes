"""Configuration de la strategie active (plan etape 2).

    « La configuration active devient directement :
        strategy: name: hermes_forex_daytrading, version: 2 »

**Il n'existe qu'une seule strategie.** Le plan l'exige au mot pres : aucun
drapeau d'activation, aucun profil concurrent, aucun mode de repli. Ce module
ne contient donc ni `enabled`, ni `active_profile`, ni `use_new_strategy`, ni
`fallback_to_v1` — et un test structurel le verifie, parce qu'un tel champ
reapparait toujours par commodite, un jour ou personne ne regarde.

L'ancienne version survit sous trois formes seulement : un tag Git
(`pre-enrichissement-daytrading`), l'historique des migrations, et les
versions de strategie attachees aux anciens trades. Elle n'est pas
executable.

Ecart assume au plan : le document donne cette configuration en YAML. Le
depot n'a aucun mecanisme YAML — toute sa configuration est en
`pydantic-settings` (variables `HERMES_*`) et en modeles figes avec
empreinte. Introduire un second format aurait cree deux sources de verite
pour la meme chose. Les valeurs et les noms de champs du document sont
repris a l'identique ; seul le porteur change.
"""

import hashlib
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.models import StrategyVersionSet
from engines.calendar import ROUTINE_VERSION, TradingCalendarConfig

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Nom de la strategie active (plan section 2.2).
STRATEGY_NAME: Final[Literal["hermes_forex_daytrading"]] = "hermes_forex_daytrading"

#: Version majeure. L'enrichissement day trading est la version 2 : elle
#: modifie des regles figees par la version 1 (journee logique, flat
#: quotidien, paliers de risque), donc les trades des deux versions ne sont
#: pas comparables statistiquement.
STRATEGY_VERSION = 2

#: Versions des trois domaines metier, attachees a chaque analyse, decision,
#: evaluation, ordre, position et rapport post-trade (plan section 2.3).
FUNDAMENTAL_STRATEGY_VERSION = "2.0.0"
TECHNICAL_STRATEGY_VERSION = "2.0.0"
RISK_STRATEGY_VERSION = "2.0.0"

#: Comportements retires du chemin de decision actif (plan section 2.4).
#: Ils restent lisibles dans l'historique, jamais executables.
RETIRED_BEHAVIOURS: tuple[str, ...] = (
    "VALUE_REER_AS_INTRADAY_SIGNAL",
    "CARRY_SWAP_AS_ENTRY_DRIVER",
    "MULTIWEEK_STRUCTURAL_SCORE_AS_MAIN_ENGINE",
    "NORMAL_OVERNIGHT_HOLDING",
    "WEEKLY_AS_SETUP_TIMEFRAME",
    "DISTANT_DAILY_TARGET",
    "INHERITED_POSITION_WORKFLOW",
)


class StrategyConfig(BaseModel):
    """Strategie enrichie : la seule configuration metier executable."""

    model_config = _FROZEN

    name: Literal["hermes_forex_daytrading"] = STRATEGY_NAME
    version: int = Field(default=STRATEGY_VERSION, ge=2)
    versions: StrategyVersionSet = StrategyVersionSet(
        fundamental=FUNDAMENTAL_STRATEGY_VERSION,
        technical=TECHNICAL_STRATEGY_VERSION,
        risk=RISK_STRATEGY_VERSION,
        routine=ROUTINE_VERSION,
    )
    #: Source de verite temporelle : journee logique, phases, fenetres,
    #: blackouts. Portee ici pour qu'un seul objet decrive « la strategie ».
    calendar: TradingCalendarConfig = TradingCalendarConfig()

    @model_validator(mode="after")
    def _refuse_downgrade(self) -> Self:
        """La version 1 n'est pas une configuration executable.

        Le plan l'interdit explicitement : « ne pas maintenir deux moteurs de
        decision en parallele ». Le champ existe pour tracer les versions
        futures, pas pour revenir en arriere — un retour arriere est une
        operation Git, pas un reglage.
        """
        if self.version < STRATEGY_VERSION:
            msg = (
                f"version de strategie {self.version} refusee : "
                f"la version {STRATEGY_VERSION} est la seule active "
                "(rollback = tag pre-enrichissement-daytrading)"
            )
            raise ValueError(msg)
        return self

    @property
    def label(self) -> str:
        """Identifiant lisible, journalise a chaque decision."""
        return f"{self.name}@v{self.version}"

    def fingerprint(self) -> str:
        """SHA256 de la configuration complete, calendrier compris."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_STRATEGY = StrategyConfig()


__all__ = [
    "DEFAULT_STRATEGY",
    "FUNDAMENTAL_STRATEGY_VERSION",
    "RETIRED_BEHAVIOURS",
    "RISK_STRATEGY_VERSION",
    "STRATEGY_NAME",
    "STRATEGY_VERSION",
    "TECHNICAL_STRATEGY_VERSION",
    "StrategyConfig",
]
