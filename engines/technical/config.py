"""Configuration du Technical Engine.

Tous les parametres dont le document metier dit qu'ils « doivent etre valides
par backtest » (N des swings, buffers ATR, seuils de percentile, ratios de
patterns...) sont regroupes ici, avec des valeurs initiales documentees. Les
valeurs par defaut ne sont **pas** considerees comme optimales (strategie
technique section 32) — backlog Q-004 / P2-002.

La configuration est figee (frozen) et possede une empreinte SHA256 : deux
snapshots portant la meme empreinte ont ete calcules avec exactement les
memes parametres.
"""

import hashlib
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import STRUCTURAL_TIMEFRAMES, Timeframe

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class SwingConfig(BaseModel):
    """Detection des swings (strategie technique section 4, PLAN section 26)."""

    model_config = _FROZEN

    #: N : l'extremum doit dominer strictement les N bougies precedentes ET
    #: les N bougies suivantes. Le swing n'est confirme qu'a la cloture de la
    #: N-ieme bougie suivante.
    lookback: int = Field(default=2, ge=1)
    #: Filtre de prominence en multiples d'ATR ; 0 = filtre desactive.
    #: Lorsqu'il est actif, un candidat sans ATR disponible (warmup) est
    #: ecarte : impossible de verifier, donc refus (jamais deviner).
    min_prominence_atr: Decimal = Field(default=Decimal(0), ge=0)


class PatternConfig(BaseModel):
    """Seuils des figures de chandeliers (strategie technique section 12)."""

    model_config = _FROZEN

    #: Corps courant >= ratio x corps precedent pour un avalement.
    engulfing_min_body_ratio: Decimal = Field(default=Decimal(1), gt=0)
    #: Meche dominante >= fraction de l'amplitude totale (pin bar).
    pin_bar_min_wick_fraction: Decimal = Field(default=Decimal("0.66"), gt=0, lt=1)
    #: Corps <= fraction de l'amplitude totale (pin bar).
    pin_bar_max_body_fraction: Decimal = Field(default=Decimal("0.33"), gt=0, lt=1)
    #: Marteau / etoile filante : meche dominante >= ratio x corps...
    hammer_min_wick_body_ratio: Decimal = Field(default=Decimal(2), gt=0)
    #: ... et meche opposee <= ratio x corps.
    hammer_max_opposite_wick_body_ratio: Decimal = Field(default=Decimal(1), ge=0)
    #: Etoiles (morning/evening) : corps central <= ratio x corps du premier.
    star_max_center_body_ratio: Decimal = Field(default=Decimal("0.3"), gt=0, lt=1)
    #: Morning/evening star desactivees par defaut : le document metier ne les
    #: retient que si les tests confirment leur valeur.
    enable_star_patterns: bool = False


class VolatilityConfig(BaseModel):
    """Classification par percentile d'ATR (PLAN section 30).

    Les bornes n'ont aucune source metier chiffree : valeurs initiales a
    valider par backtest (backlog P2-002).
    """

    model_config = _FROZEN

    window: int = Field(default=90, ge=2)
    min_samples: int = Field(default=30, ge=2)
    low_threshold: Decimal = Field(default=Decimal("0.25"), gt=0, lt=1)
    high_threshold: Decimal = Field(default=Decimal("0.75"), gt=0, lt=1)
    extreme_threshold: Decimal = Field(default=Decimal("0.95"), gt=0, lt=1)

    @model_validator(mode="after")
    def _check_ordering(self) -> Self:
        if not (self.low_threshold < self.high_threshold < self.extreme_threshold):
            msg = "seuils de volatilite incoherents : exiger low < high < extreme"
            raise ValueError(msg)
        if self.min_samples > self.window:
            msg = "min_samples ne peut pas depasser window"
            raise ValueError(msg)
        return self


class BollingerWidthConfig(BaseModel):
    """Percentile de largeur des bandes et detection de compression."""

    model_config = _FROZEN

    window: int = Field(default=90, ge=2)
    min_samples: int = Field(default=30, ge=2)
    #: Compression (squeeze) si le percentile de largeur est <= ce seuil.
    squeeze_percentile: Decimal = Field(default=Decimal("0.15"), gt=0, lt=1)

    @model_validator(mode="after")
    def _check_samples(self) -> Self:
        if self.min_samples > self.window:
            msg = "min_samples ne peut pas depasser window"
            raise ValueError(msg)
        return self


class TechnicalEngineConfig(BaseModel):
    """Configuration complete du moteur technique.

    Periodes de depart imposees par la strategie technique (section 32) :
    EMA 20/50/200, ATR 14, RSI 14, Bollinger 20/2.
    """

    model_config = _FROZEN

    ema_periods: tuple[int, int, int] = (20, 50, 200)
    atr_period: int = Field(default=14, ge=1)
    rsi_period: int = Field(default=14, ge=1)
    bollinger_period: int = Field(default=20, ge=2)
    bollinger_stddev: Decimal = Field(default=Decimal(2), gt=0)

    swing: SwingConfig = SwingConfig()
    patterns: PatternConfig = PatternConfig()
    volatility: VolatilityConfig = VolatilityConfig()
    bollinger_width: BollingerWidthConfig = BollingerWidthConfig()

    #: Confirmation : exiger le depassement de l'extreme de la bougie signal
    #: (strategie section 13 : « eventuel depassement » -> optionnel).
    require_break_of_signal_extreme: bool = False

    #: Nombre de bougies chargees par timeframe pour un snapshot.
    snapshot_candle_count: int = Field(default=500, ge=50, le=5000)
    #: Nombre de swings recents exposes dans le snapshot.
    snapshot_max_swings: int = Field(default=10, ge=1)
    #: Longueur maximale de la sequence Dow exposee.
    dow_sequence_length: int = Field(default=12, ge=2)
    #: Timeframes du snapshot multi-timeframes (strategie section 3).
    snapshot_timeframes: tuple[Timeframe, ...] = STRUCTURAL_TIMEFRAMES

    @model_validator(mode="after")
    def _check_emas(self) -> Self:
        if not all(p >= 1 for p in self.ema_periods):
            msg = "periodes EMA invalides"
            raise ValueError(msg)
        if len(set(self.ema_periods)) != 3:
            msg = "les trois periodes EMA doivent etre distinctes"
            raise ValueError(msg)
        if not self.snapshot_timeframes:
            msg = "snapshot_timeframes ne peut pas etre vide"
            raise ValueError(msg)
        return self

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique de la configuration."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CONFIG = TechnicalEngineConfig()
