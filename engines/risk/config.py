"""Configuration du Risk Engine.

Reprend champ pour champ le JSON de configuration de sheet.md section 48,
puis ajoute les parametres que les documents declarent configurables (heure
de reset Q-001, bandes de qualite Q-003, marge de slippage §31...).

Trois proprietes structurelles :

1. Les interdictions (`martingale_allowed`, `averaging_down_allowed`,
   `pyramiding_allowed`, `risk_engine_override_allowed`) sont typees
   `Literal[False]` : **aucune configuration ne peut les activer**. La
   surface de configuration fait partie de l'API publique, et « aucune
   violation possible via API publique » (MASTER §39) l'inclut.
2. Les plafonds durs (2 %, bornes 0,5-1 %, 2 trades, 3 positions, R/R 1,5)
   sont des constantes gelees du meme type : les changer exige une nouvelle
   version de strategie, pas une variable d'environnement.
3. La configuration est figee et possede une empreinte SHA256, embarquee
   dans chaque evaluation.
"""

import hashlib
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import VolatilityState

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Valeurs imposees par sheet.md §58 (« principes non negociables »).
DAILY_RISK_LIMIT_PCT = Decimal("2.0")
TRADE_RISK_MIN_PCT = Decimal("0.5")
TRADE_RISK_DEFAULT_PCT = Decimal("0.75")
TRADE_RISK_MAX_PCT = Decimal("1.0")
MAX_NEW_TRADES_PER_DAY = 2
MAX_OPEN_POSITIONS = 3
MAX_DAILY_STOP_LOSSES = 2
MIN_REWARD_RISK_RATIO = Decimal("1.5")
TARGET_REWARD_RISK_RATIO = Decimal("2.0")


class RiskEngineConfig(BaseModel):
    """Configuration complete, calquee sur sheet.md section 48."""

    model_config = _FROZEN

    # --- Plafonds non negociables (sheet §58) — geles, non configurables --
    daily_risk_limit_pct: Decimal = Field(default=DAILY_RISK_LIMIT_PCT, frozen=True)
    trade_risk_min_pct: Decimal = Field(default=TRADE_RISK_MIN_PCT, frozen=True)
    trade_risk_default_pct: Decimal = Field(default=TRADE_RISK_DEFAULT_PCT, frozen=True)
    trade_risk_max_pct: Decimal = Field(default=TRADE_RISK_MAX_PCT, frozen=True)
    max_new_trades_per_day: int = Field(default=MAX_NEW_TRADES_PER_DAY, frozen=True)
    max_open_positions: int = Field(default=MAX_OPEN_POSITIONS, frozen=True)
    max_daily_stop_losses: int = Field(default=MAX_DAILY_STOP_LOSSES, frozen=True)
    lock_after_any_closed_win: Literal[True] = True
    min_reward_risk_ratio: Decimal = Field(default=MIN_REWARD_RISK_RATIO, frozen=True)
    target_reward_risk_ratio: Decimal = Field(default=TARGET_REWARD_RISK_RATIO, frozen=True)
    martingale_allowed: Literal[False] = False
    averaging_down_allowed: Literal[False] = False
    pyramiding_allowed: Literal[False] = False
    risk_engine_override_allowed: Literal[False] = False

    # --- Reset journalier (Q-001) ----------------------------------------
    #: Heure UTC du reset ; recommandation sheet §4 : 00:00 UTC.
    daily_reset_hour_utc: int = Field(default=0, ge=0, le=23)

    # --- Bandes de qualite (sheet §9, Q-003) -----------------------------
    quality_no_trade_below: int = Field(default=60, ge=0, le=100)
    quality_default_from: int = Field(default=75, ge=0, le=100)
    quality_max_from: int = Field(default=90, ge=0, le=100)
    #: Agregation fundamental/technical quand `quality_score` est absent ;
    #: `min` = conservateur (la jambe la plus faible decide).
    quality_aggregation: Literal["min", "mean"] = "min"

    # --- Modulateurs du classifieur (sheet §7-8) -------------------------
    #: Plafond de risque par etat de volatilite (absent = pas de plafond).
    volatility_caps: dict[VolatilityState, Decimal] = Field(
        default_factory=lambda: {
            VolatilityState.HIGH: Decimal("0.75"),
            VolatilityState.EXTREME: Decimal("0.5"),
        }
    )
    #: Le niveau 1 % exige un R/R proche de 2 (sheet §7.3).
    rr_required_for_max_risk: Decimal = Field(default=Decimal("2.0"), gt=0)
    #: Evenement critique imminent : refus (defaut, gates fondamental/technique)
    #: ou plafonnement au risque minimal.
    event_risk_policy: Literal["REJECT", "CAP_MIN"] = "REJECT"

    # --- Sizing (sheet §31) ----------------------------------------------
    #: Marge de slippage appliquee a la distance au stop (0.05 = +5 %).
    #: Valeur initiale sans source chiffree — a calibrer (backlog P4-002).
    slippage_buffer_ratio: Decimal = Field(default=Decimal("0.05"), ge=0, le=1)

    # --- Plafonds en attente de definition metier ------------------------
    #: Risque portefeuille total (sheet §27) : « devra etre definie
    #: explicitement avant passage en reel » (Q-002). None = non applique.
    max_portfolio_risk_pct: Decimal | None = Field(default=None, gt=0)
    #: Exposition nette maximale par devise, en points de % (Q-005).
    max_currency_risk_pct: Decimal | None = Field(default=None, gt=0)

    # --- Spread (sheet §32) ----------------------------------------------
    #: Seuil par paire (unites de cotation) ; None/absent = non applicable
    #: tant que l'historique de spread n'existe pas (audit broker, phase 0).
    max_spread: dict[str, Decimal] = Field(default_factory=dict)
    default_max_spread: Decimal | None = Field(default=None, gt=0)

    # --- Approbation d'execution (PLAN §62, MASTER §9) -------------------
    #: Duree de validite du jeton. Une decision doit etre executee
    #: promptement : au-dela, le marche a change (PLAN §156).
    approval_ttl_seconds: int = Field(default=300, gt=0)
    #: Bande d'entree acceptee, en fraction de la distance au stop.
    #: Au-dela, le R/R et le risque reellement pris ne sont plus ceux
    #: qui ont ete approuves. A calibrer (backlog P5-002).
    entry_tolerance_ratio: Decimal = Field(default=Decimal("0.2"), gt=0, le=1)

    # --- Fraicheur (PLAN §157) -------------------------------------------
    max_data_age_seconds: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _enforce_hard_gates(self) -> Self:
        """Les plafonds de sheet.md §58 ne sont pas des parametres.

        Tenter de construire une configuration avec d'autres valeurs echoue :
        les changer exige une nouvelle version de strategie (MASTER §20),
        pas un fichier de configuration.
        """
        expected = {
            "daily_risk_limit_pct": DAILY_RISK_LIMIT_PCT,
            "trade_risk_min_pct": TRADE_RISK_MIN_PCT,
            "trade_risk_default_pct": TRADE_RISK_DEFAULT_PCT,
            "trade_risk_max_pct": TRADE_RISK_MAX_PCT,
            "max_new_trades_per_day": MAX_NEW_TRADES_PER_DAY,
            "max_open_positions": MAX_OPEN_POSITIONS,
            "max_daily_stop_losses": MAX_DAILY_STOP_LOSSES,
            "min_reward_risk_ratio": MIN_REWARD_RISK_RATIO,
            "target_reward_risk_ratio": TARGET_REWARD_RISK_RATIO,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                msg = (
                    f"{field} est un plafond non negociable (sheet.md §58) : "
                    f"{value} impose, {getattr(self, field)} refuse [RISK-023]"
                )
                raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_quality_bands(self) -> Self:
        if not (self.quality_no_trade_below <= self.quality_default_from <= self.quality_max_from):
            msg = "bandes de qualite incoherentes : exiger no_trade <= default <= max"
            raise ValueError(msg)
        for state, cap in self.volatility_caps.items():
            if cap not in self.allowed_risk_levels:
                msg = f"plafond de volatilite invalide pour {state.value} : {cap}"
                raise ValueError(msg)
        return self

    @property
    def allowed_risk_levels(self) -> tuple[Decimal, Decimal, Decimal]:
        """Les trois seuls niveaux possibles (RISK-003)."""
        return (self.trade_risk_min_pct, self.trade_risk_default_pct, self.trade_risk_max_pct)

    def spread_limit_for(self, pair: str) -> Decimal | None:
        return self.max_spread.get(pair, self.default_max_spread)

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique de la configuration."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CONFIG = RiskEngineConfig()
