"""Configuration du calendrier de trading (plan sections 3.6, 3.7 et 10.2).

Toutes les heures sont ecrites en **heure locale de la place de trading**
(`Europe/Paris` par defaut) et jamais en decalage UTC fixe : entre fin mars et
fin octobre, 23h00 Paris vaut 21:00 UTC, le reste de l'annee 22:00 UTC. Un
offset code en dur casserait la journee de trading deux fois par an, et
silencieusement.

Les valeurs par defaut viennent litteralement de
`docs/strategie/routine_quotidienne_daytrading.md`. Elles sont configurables
parce que les documents les presentent comme des reglages d'exploitation, pas
comme des principes — a la difference des plafonds de `sheet.md` section 58,
qui restent geles dans `RiskEngineConfig`.
"""

import hashlib
from datetime import time
from itertools import pairwise
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import CurrencyGroup, EventTier

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Fuseau interne : tout est date en UTC, sans exception (convention du depot).
INTERNAL_TIMEZONE = "UTC"

#: Fuseau metier : la journee de trading, les fenetres et la routine se
#: calculent en heure de Paris (plan section 2.2).
BUSINESS_TIMEZONE = "Europe/Paris"


class SessionWindow(BaseModel):
    """Fenetre horaire locale, bornes en heure de la place.

    Convention retenue : **debut inclus, fin exclue**. A 17h30 pile, la
    fenetre europeenne `09:00-17:30` est fermee. Sans cette convention, deux
    fenetres adjacentes se chevaucheraient d'une seconde et un setup pourrait
    passer par la fenetre qui l'arrange.
    """

    model_config = _FROZEN

    start: time
    end: time

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if self.start >= self.end:
            msg = f"fenetre invalide : {self.start} doit preceder {self.end}"
            raise ValueError(msg)
        return self

    def contains(self, moment: time) -> bool:
        return self.start <= moment < self.end


class BlackoutPolicy(BaseModel):
    """Duree de silence autour d'une publication (plan section 10.2).

    Le blackout se calcule toujours depuis le `scheduled_at_utc` reel du
    calendrier, jamais depuis l'horaire « typique » d'un tableau : une
    publication decalee de trente minutes rendrait le tableau faux et le
    blackout inoperant au pire moment.
    """

    model_config = _FROZEN

    pre_minutes: int = Field(ge=0, le=600)
    post_minutes: int = Field(ge=0, le=600)


#: Politiques initiales de la section 10.2. Le post-BCE est plus long que les
#: autres parce que la conference de presse suit la decision de trente
#: minutes : la digestion ne commence qu'apres elle.
DEFAULT_BLACKOUTS: dict[str, BlackoutPolicy] = {
    "US_TIER_1": BlackoutPolicy(pre_minutes=30, post_minutes=45),
    "ECB": BlackoutPolicy(pre_minutes=30, post_minutes=75),
    "BOE": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "BOC": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "SNB": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "BOJ": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "RBA": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "RBNZ": BlackoutPolicy(pre_minutes=45, post_minutes=45),
    "FOMC": BlackoutPolicy(pre_minutes=45, post_minutes=90),
}

#: Politique appliquee a un evenement de tier 1 sans categorie reconnue.
#: Refuser de couvrir un evenement inconnu serait le pire des deux mondes :
#: on prefere un blackout par defaut a une exposition au spike.
FALLBACK_BLACKOUT: dict[EventTier, BlackoutPolicy | None] = {
    EventTier.TIER_1: BlackoutPolicy(pre_minutes=30, post_minutes=45),
    EventTier.TIER_2: BlackoutPolicy(pre_minutes=15, post_minutes=15),
    EventTier.TIER_3: None,
}

#: Appartenance des devises aux groupes horaires (plan section 3.7).
#: Toute devise absente est traitee comme non tradable par les fenetres :
#: c'est deja le cas des exotiques, exclues par le tier 3.
CURRENCY_GROUPS: dict[str, CurrencyGroup] = {
    "EUR": CurrencyGroup.EUROPE,
    "GBP": CurrencyGroup.EUROPE,
    "CHF": CurrencyGroup.EUROPE,
    "USD": CurrencyGroup.AMERICAS,
    "CAD": CurrencyGroup.AMERICAS,
    "JPY": CurrencyGroup.ASIA_PACIFIC,
    "AUD": CurrencyGroup.ASIA_PACIFIC,
    "NZD": CurrencyGroup.ASIA_PACIFIC,
}


class TradingCalendarConfig(BaseModel):
    """Reglages temporels partages par tout le systeme.

    Un seul composant calcule des horaires de Paris, et c'est celui qui porte
    cette configuration (critere de fin de la section 3.10).
    """

    model_config = _FROZEN

    internal_timezone: str = INTERNAL_TIMEZONE
    business_timezone: str = BUSINESS_TIMEZONE

    # --- Bornes de la journee logique (routine, 23h00 -> 22h59:59) --------
    trading_day_reset: time = time(23, 0)
    global_entry_lock: time = time(21, 30)
    time_stop_review: time = time(21, 30)
    pre_flat_reconciliation: time = time(22, 30)
    mandatory_flat: time = time(22, 45)
    flat_verification: time = time(22, 50)
    journal_start: time = time(22, 45)

    # --- Regime du vendredi (routine, « Variation hebdo ») ----------------
    friday_entry_lock: time = time(17, 0)
    friday_pre_flat_reconciliation: time = time(20, 45)
    friday_flat: time = time(21, 0)

    # --- Phases de la journee (plan section 3.6) --------------------------
    asia_sentinel: SessionWindow = SessionWindow(start=time(1, 0), end=time(7, 0))
    morning_brief: SessionWindow = SessionWindow(start=time(7, 0), end=time(8, 0))
    london_preopen: SessionWindow = SessionWindow(start=time(8, 0), end=time(9, 0))
    london_prime: SessionWindow = SessionWindow(start=time(9, 0), end=time(11, 30))
    midday: SessionWindow = SessionWindow(start=time(11, 30), end=time(14, 0))
    us_news: SessionWindow = SessionWindow(start=time(14, 0), end=time(15, 15))
    london_ny_overlap: SessionWindow = SessionWindow(start=time(15, 15), end=time(17, 30))
    ny_afternoon: SessionWindow = SessionWindow(start=time(17, 30), end=time(20, 0))
    fomc_observation: SessionWindow = SessionWindow(start=time(20, 0), end=time(21, 30))

    # --- Fenetres d'entree par groupe de devises (plan section 3.7) -------
    europe_window: SessionWindow = SessionWindow(start=time(9, 0), end=time(17, 30))
    americas_window: SessionWindow = SessionWindow(start=time(14, 0), end=time(21, 30))
    #: Les devises Asie-Pacifique ont deux fenetres : leur propre session,
    #: puis le suivi europeen (« 01h -> 09h ET 09h -> 17h »).
    asia_pacific_windows: tuple[SessionWindow, ...] = (
        SessionWindow(start=time(1, 0), end=time(9, 0)),
        SessionWindow(start=time(9, 0), end=time(17, 0)),
    )
    #: Recouvrement Londres/New York : liquidite maximale, tous groupes.
    liquidity_overlap: SessionWindow = SessionWindow(start=time(14, 30), end=time(17, 30))
    #: Comment combiner les fenetres des deux devises d'une paire. `UNION`
    #: suit la lettre du document ; `INTERSECTION` est plus severe mais rend
    #: EUR/USD intradable a l'open de Londres. Voir `windows.py`.
    pair_window_mode: Literal["UNION", "INTERSECTION"] = "UNION"

    # --- Range asiatique (plan section 9.3) -------------------------------
    asia_range: SessionWindow = SessionWindow(start=time(1, 0), end=time(8, 0))

    # --- Interdictions FOMC (plan section 10.7) ---------------------------
    #: Apres cette heure, aucune nouvelle entree USD un jour de FOMC.
    fomc_usd_entry_lock: time = time(19, 0)
    #: Version initiale : la decision FOMC n'est jamais executee le soir meme,
    #: elle nourrit le brief du lendemain.
    fomc_same_day_execution: bool = False

    # --- Time stop (plan section 14.1) ------------------------------------
    max_holding_hours: int = Field(default=7, ge=1, le=24)

    # --- Calendrier ------------------------------------------------------
    #: Jours feries de place, au format ISO. Vide par defaut : un calendrier
    #: invente serait pire que pas de calendrier (meme choix qu'en phase 6).
    holidays: tuple[str, ...] = ()
    blackouts: dict[str, BlackoutPolicy] = Field(default_factory=lambda: dict(DEFAULT_BLACKOUTS))

    @model_validator(mode="after")
    def _check_day_ordering(self) -> Self:
        """L'ordre des jalons de fin de journee n'est pas negociable.

        entry lock < pre-reconciliation < flat < verification : inverser deux
        de ces bornes produirait un flat demande avant la reconciliation, donc
        une fermeture sur un inventaire non verifie.
        """
        ordered = (
            ("global_entry_lock", self.global_entry_lock),
            ("pre_flat_reconciliation", self.pre_flat_reconciliation),
            ("mandatory_flat", self.mandatory_flat),
            ("flat_verification", self.flat_verification),
        )
        for (left_name, left), (right_name, right) in pairwise(ordered):
            if left >= right:
                msg = f"jalons de fin de journee incoherents : {left_name} >= {right_name}"
                raise ValueError(msg)
        if not self.flat_verification < self.trading_day_reset:
            msg = "la verification du flat doit preceder le reset de journee"
            raise ValueError(msg)
        if not self.friday_entry_lock < self.friday_flat < self.trading_day_reset:
            msg = "jalons du vendredi incoherents : entry lock < flat < reset"
            raise ValueError(msg)
        return self

    def window_for(self, group: CurrencyGroup) -> tuple[SessionWindow, ...]:
        """Fenetres d'entree d'un groupe de devises."""
        if group is CurrencyGroup.EUROPE:
            return (self.europe_window,)
        if group is CurrencyGroup.AMERICAS:
            return (self.americas_window,)
        return self.asia_pacific_windows

    def blackout_for(self, category: str, tier: EventTier) -> BlackoutPolicy | None:
        """Politique applicable, avec repli sur le tier de l'evenement."""
        policy = self.blackouts.get(category.upper())
        if policy is not None:
            return policy
        return FALLBACK_BLACKOUT.get(tier)

    def fingerprint(self) -> str:
        """SHA256 du dump canonique, embarque dans les evaluations horaires."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CALENDAR_CONFIG = TradingCalendarConfig()


__all__ = [
    "BUSINESS_TIMEZONE",
    "CURRENCY_GROUPS",
    "DEFAULT_BLACKOUTS",
    "DEFAULT_CALENDAR_CONFIG",
    "FALLBACK_BLACKOUT",
    "INTERNAL_TIMEZONE",
    "BlackoutPolicy",
    "SessionWindow",
    "TradingCalendarConfig",
]
