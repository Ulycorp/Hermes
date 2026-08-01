"""Configuration du Risk Engine.

Reprend champ pour champ le JSON de configuration de sheet.md section 48,
puis ajoute les parametres que les documents declarent configurables (bandes
de qualite Q-003, marge de slippage §31...) et ceux de l'enrichissement day
trading (plan enrichissement §11.2 a §11.7).

Quatre proprietes structurelles :

1. Les interdictions (`martingale_allowed`, `averaging_down_allowed`,
   `pyramiding_allowed`, `risk_engine_override_allowed`) sont typees
   `Literal[False]` : **aucune configuration ne peut les activer**. La
   surface de configuration fait partie de l'API publique, et « aucune
   violation possible via API publique » (MASTER §39) l'inclut.
2. Les plafonds durs (2 %, bornes 0,5-1 %, 2 trades, 3 positions, R/R 1,5)
   sont des constantes gelees du meme type : les changer exige une nouvelle
   version de strategie, pas une variable d'environnement.
3. Le Risk Engine ne possede plus d'heure de reset a lui : il porte une
   `TradingCalendarConfig` et delegue. « Aucun autre service ne calcule ses
   propres horaires Paris » (plan enrichissement §3.10) — une heure de reset
   locale au moteur aurait fait diverger ses compteurs de la journee logique
   deux fois par an, au changement d'heure.
4. La configuration est figee et possede une empreinte SHA256, embarquee
   dans chaque evaluation.
"""

import hashlib
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import RegulatorState, TradingSession, VolatilityState
from engines.calendar import TradingCalendarConfig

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

#: Coefficients du regulateur statistique (plan enrichissement §11.6). Figes
#: et non configurables : ce sont les trois etats du document, pas des
#: reglages. Ils vivent ici plutot que dans `multipliers.py` parce que
#: `achievable_final_risk_levels` en derive l'ensemble des risques finaux
#: possibles, et qu'une configuration doit pouvoir repondre seule a la
#: question « ce niveau de risque est-il atteignable ? ».
REGULATOR_MULTIPLIERS: dict[RegulatorState, Decimal] = {
    RegulatorState.NORMAL: Decimal(1),
    RegulatorState.REDUCED: Decimal("0.5"),
    RegulatorState.STOPPED_REVIEW: Decimal(0),
}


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

    # --- Journee logique (plan enrichissement §11.2, RISK-045) -----------
    #: Le reset journalier n'est plus une heure UTC : la journee de trading
    #: est celle du calendrier (23h00 Europe/Paris), et tous les compteurs
    #: utilisent le meme `trading_day_id` que le reste du systeme.
    calendar: TradingCalendarConfig = Field(default_factory=TradingCalendarConfig)

    # --- Plafonds de session (plan enrichissement §11.3, RISK-033) -------
    #: Plafond de risque par session ; absent = pas de plafond. La session
    #: asiatique est plafonnee a 0,5 % parce que le spread nocturne et la
    #: liquidite y rendent une taille pleine indefendable.
    session_risk_caps: dict[TradingSession, Decimal] = Field(
        default_factory=lambda: {TradingSession.ASIA: TRADE_RISK_MIN_PCT}
    )

    # --- Regulateur statistique (plan enrichissement §11.6, §17.2) -------
    #: Tailles d'echantillon des deux paliers du regulateur.
    regulator_reduced_sample: int = Field(default=30, gt=0)
    regulator_stopped_sample: int = Field(default=40, gt=0)
    #: Nombre de reechantillonnages du bootstrap et niveau de confiance.
    regulator_bootstrap_iterations: int = Field(default=2000, gt=0)
    regulator_confidence: Decimal = Field(default=Decimal("0.95"), gt=0, lt=1)
    #: Graine figee : un verdict de regulateur doit etre reproductible a
    #: l'identique des mois plus tard, sinon le meme historique pourrait
    #: couper le risque un jour et pas le lendemain.
    regulator_bootstrap_seed: int = Field(default=20260101)

    # --- Marges avant les jalons de fin de journee (§11.7) ---------------
    #: Duree minimale restant avant l'entry lock / le flat obligatoire pour
    #: qu'une entree ait un sens. Valeur initiale 0 = mecanisme en place,
    #: seuil non calibre (meme statut que `max_portfolio_risk_pct`) : les
    #: interdictions dures restent portees par le calendrier.
    min_seconds_before_entry_lock: int = Field(default=0, ge=0)
    min_seconds_before_flat: int = Field(default=0, ge=0)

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

    @model_validator(mode="after")
    def _check_session_and_regulator(self) -> Self:
        """Plafonds de session sur l'echelle de base, paliers du regulateur ordonnes.

        Un plafond de session doit etre un **palier de base**. C'est ce qui
        garantit que la chaine du risque final ne produit jamais autre chose
        qu'un palier de base multiplie par un coefficient de regulateur, donc
        un ensemble fini et enumerable (`achievable_final_risk_levels`).
        """
        for session, cap in self.session_risk_caps.items():
            if cap not in self.allowed_risk_levels:
                msg = f"plafond de session invalide pour {session.value} : {cap} [RISK-033]"
                raise ValueError(msg)
        if self.regulator_reduced_sample >= self.regulator_stopped_sample:
            msg = (
                "paliers du regulateur incoherents : l'echantillon de reduction "
                "doit preceder celui de l'arret [RISK-036, RISK-037]"
            )
            raise ValueError(msg)
        return self

    @property
    def allowed_risk_levels(self) -> tuple[Decimal, Decimal, Decimal]:
        """Les trois seuls niveaux de **base** possibles (RISK-003)."""
        return (self.trade_risk_min_pct, self.trade_risk_default_pct, self.trade_risk_max_pct)

    @property
    def achievable_final_risk_levels(self) -> frozenset[Decimal]:
        """Risques finaux que la chaine peut reellement produire (RISK-039).

        Ce n'est **pas** une echelle imposee : le risque final garde sa valeur
        mathematique exacte. Cet ensemble ne sert qu'a refuser une reservation
        qui ne pourrait venir d'aucune combinaison legitime — il conserve
        l'esprit de RISK-003 (« aucun pourcentage arbitraire ») sans imposer
        d'arrondi.

        Sa forme se demontre. Le cran du vendredi et les plafonds (session,
        veto de fond) ne font que descendre **a l'interieur** de l'echelle de
        base — le validateur ci-dessus impose d'ailleurs qu'un plafond de
        session en soit un palier. Le seul facteur qui en sort est le
        coefficient du regulateur. L'ensemble est donc exactement :

            {0,5 ; 0,75 ; 1,0} x {1 ; 0,5} = {0,25 ; 0,375 ; 0,5 ; 0,75 ; 1,0}

        0,375 % y figure de plein droit : c'est 0,75 % reduit de moitie par le
        regulateur, exactement ce que decrit le document.
        """
        return frozenset(
            base * factor
            for base in self.allowed_risk_levels
            for factor in REGULATOR_MULTIPLIERS.values()
            if factor > 0
        )

    def spread_limit_for(self, pair: str) -> Decimal | None:
        return self.max_spread.get(pair, self.default_max_spread)

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique de la configuration."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CONFIG = RiskEngineConfig()
