"""Configuration du moteur intraday (plan sections 9.3 a 9.12).

Tous les coefficients viennent du document sans y etre chiffres : celui-ci
ecrit « k x ATR(H1) », « penetration minimale », « pas d'extension
excessive », jamais une valeur. Les valeurs initiales sont donc **posees, pas
mesurees** : elles sont ici pour etre calibrees par backtest, et un plateau de
robustesse devra les valider (plan section 8.10).

Ce qui n'est **pas** ici, volontairement :

- le R/R minimal de 1,5. C'est un plafond dur de `sheet.md` section 58, gele
  dans `RiskEngineConfig` ; le repliquer en configuration intraday
  permettrait de le contourner par un fichier ;
- les heures de Paris. Les fenetres sont ecrites en heure locale de la place
  et converties par `TradingCalendarService` : aucun fuseau ni offset n'est
  manipule ici (critere de fin de la section 3.10).
"""

import hashlib
from datetime import time
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import IntradayLevelType
from engines.calendar.config import SessionWindow

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Niveaux acceptes comme support d'un pullback (section 9.9). Le VWAP y
#: figure comme point d'appui, jamais comme declencheur : « VWAP ne declenche
#: jamais seul » (section 9.6).
DEFAULT_PULLBACK_LEVELS: tuple[IntradayLevelType, ...] = (
    IntradayLevelType.PDH,
    IntradayLevelType.PDL,
    IntradayLevelType.ASIA_HIGH,
    IntradayLevelType.ASIA_LOW,
    IntradayLevelType.H4_OVERNIGHT_SUPPORT,
    IntradayLevelType.H4_OVERNIGHT_RESISTANCE,
    IntradayLevelType.SESSION_VWAP,
    IntradayLevelType.POST_NEWS_HIGH,
    IntradayLevelType.POST_NEWS_LOW,
    IntradayLevelType.POST_NEWS_RETEST,
)

#: Types d'extremes derriere lesquels les stops s'accumulent (section 9.8).
DEFAULT_POOL_LEVELS: tuple[IntradayLevelType, ...] = (
    IntradayLevelType.PDH,
    IntradayLevelType.PDL,
    IntradayLevelType.ASIA_HIGH,
    IntradayLevelType.ASIA_LOW,
    IntradayLevelType.SESSION_HIGH,
    IntradayLevelType.SESSION_LOW,
)


class IntradayEngineConfig(BaseModel):
    """Reglages du moteur intraday, figes et empreintes."""

    model_config = _FROZEN

    # --- Stop (section 9.11) ---------------------------------------------
    #: Le `k` de `k x ATR(H1)`. Marge minimale entre l'invalidation reelle et
    #: le stop : sans elle, le bruit d'une seule bougie suffit a sortir.
    atr_stop_buffer_k: Decimal = Field(default=Decimal("0.5"), gt=0)
    #: Marge supplementaire au-dela d'une poche de liquidite. Se poser
    #: exactement sur le pool revient a offrir son stop a la chasse.
    liquidity_pool_buffer_atr: Decimal = Field(default=Decimal("0.1"), ge=0)

    # --- Range asiatique (section 9.3) -----------------------------------
    #: Un range trop etroit n'a pas de bord exploitable ; un range trop large
    #: a deja consomme le mouvement de la journee.
    min_range_size_atr: Decimal = Field(default=Decimal("0.5"), gt=0)
    max_range_size_atr: Decimal = Field(default=Decimal("3.0"), gt=0)

    # --- Cassure + retest (section 9.7) ----------------------------------
    breakout_window: SessionWindow = SessionWindow(start=time(9, 0), end=time(11, 0))
    #: La cloture doit depasser le bord de cette marge : une cloture pile sur
    #: le bord n'est pas une cassure, c'est un test.
    breakout_close_buffer_atr: Decimal = Field(default=Decimal("0.1"), ge=0)
    #: Tolerance de retour sur le bord pour reconnaitre un retest.
    retest_tolerance_atr: Decimal = Field(default=Decimal("0.25"), gt=0)
    #: Bougies de confirmation exigees apres le retest.
    retest_confirmation_bars: int = Field(default=1, ge=1, le=5)

    # --- Sweep + reclaim (section 9.8) -----------------------------------
    #: En deca, l'extreme n'a pas ete reellement depasse ; au-dela, ce n'est
    #: plus une chasse aux stops mais une cassure a part entiere.
    sweep_min_penetration_atr: Decimal = Field(default=Decimal("0.1"), gt=0)
    sweep_max_penetration_atr: Decimal = Field(default=Decimal("1.0"), gt=0)
    reclaim_confirmation_bars: int = Field(default=1, ge=1, le=5)
    #: Distance en deca de laquelle un extreme est considere comme le pool
    #: effectivement chasse.
    liquidity_pool_tolerance_atr: Decimal = Field(default=Decimal("0.25"), gt=0)

    # --- Pullback sur niveau (section 9.9) -------------------------------
    pullback_tolerance_atr: Decimal = Field(default=Decimal("0.25"), gt=0)
    pullback_level_types: tuple[IntradayLevelType, ...] = DEFAULT_PULLBACK_LEVELS

    # --- Continuation Asie (section 9.10) --------------------------------
    continuation_window: SessionWindow = SessionWindow(start=time(9, 0), end=time(12, 0))
    #: « Mouvement propre » : le corps de la session doit representer cette
    #: fraction de son amplitude. Un range aller-retour ne continue rien.
    continuation_min_body_ratio: Decimal = Field(default=Decimal("0.5"), gt=0, le=1)
    #: Repli minimal exige avant de parler de pullback disponible.
    continuation_min_pullback_atr: Decimal = Field(default=Decimal("0.3"), gt=0)
    #: « Pas d'extension excessive » : distance maximale, en ATR, entre le
    #: depart du mouvement et le prix au moment de l'entree.
    max_extension_atr: Decimal = Field(default=Decimal("2.0"), gt=0)

    # --- Poches de liquidite ---------------------------------------------
    pool_level_types: tuple[IntradayLevelType, ...] = DEFAULT_POOL_LEVELS

    # --- VWAP de session (section 9.6) -----------------------------------
    #: Sous ce nombre de bougies pondereees, la moyenne n'a pas de sens.
    vwap_min_samples: int = Field(default=10, ge=1)
    #: Un volume rigoureusement constant est un remplissage, pas une mesure :
    #: exiger deux valeurs distinctes rend le cas detectable.
    vwap_min_distinct_volumes: int = Field(default=2, ge=1)

    # --- Cible (section 9.12) --------------------------------------------
    #: Marge devant l'obstacle vise : viser le niveau exact revient a esperer
    #: qu'il soit traverse.
    target_buffer_atr: Decimal = Field(default=Decimal("0.1"), ge=0)
    #: Progression directionnelle attendue par heure, en fraction de l'ATR
    #: horaire. Le prix ne se deplace pas en ligne droite : 1.0 surestimerait
    #: systematiquement l'atteignabilite. Valeur a calibrer.
    progress_atr_per_hour_ratio: Decimal = Field(default=Decimal("0.5"), gt=0)
    #: Temps minimal a laisser vivre au trade avant le flat obligatoire.
    min_seconds_before_flat: int = Field(default=1800, ge=0)

    # --- Bornes de calcul -------------------------------------------------
    #: Profondeur maximale exploree par les detecteurs de setup, en bougies.
    #: Borne de cout, pas de regle metier.
    max_setup_lookback_bars: int = Field(default=96, ge=2)
    #: Age maximal de la bougie de confirmation, en bougies. Un signal
    #: confirme il y a trois heures n'est plus un signal : le prix d'entree
    #: qu'il porte n'existe plus, et le stop calcule dessus non plus.
    max_signal_age_bars: int = Field(default=1, ge=1, le=8)

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        if self.min_range_size_atr >= self.max_range_size_atr:
            msg = "range asiatique incoherent : min_range_size_atr >= max_range_size_atr"
            raise ValueError(msg)
        if self.sweep_min_penetration_atr >= self.sweep_max_penetration_atr:
            msg = "sweep incoherent : penetration minimale >= penetration maximale"
            raise ValueError(msg)
        if not self.pullback_level_types:
            msg = "aucun type de niveau autorise pour le pullback : setup inapplicable"
            raise ValueError(msg)
        return self

    def fingerprint(self) -> str:
        """SHA256 du dump canonique, embarque dans chaque carte produite."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_INTRADAY_CONFIG = IntradayEngineConfig()


__all__ = [
    "DEFAULT_INTRADAY_CONFIG",
    "DEFAULT_POOL_LEVELS",
    "DEFAULT_PULLBACK_LEVELS",
    "IntradayEngineConfig",
]
