"""Configuration du moteur fondamental (plan sections 6.3 a 6.13).

Les valeurs chiffrees que le document donne explicitement — demi-vies 36 h et
168 h, seuil de pricing gap de 10 pb, exemple de compression 0,90 -> ~0,65,
listes Tier 1 / Tier 2, devises refuge et devises de risque — sont reprises
telles quelles.

Les autres seuils (mouvement significatif du WTI, repricing du 2 ans jugeant
un driver `RATES`, marge de driver `MIXED`, seuil de delta-score juge non
informatif) n'existent dans aucun document : ils sont **identifies comme
ambigus, rendus configurables et documentes ici** plutot que caches dans le
code, conformement a PLAN section 0. Aucun n'est un plafond de securite : les
seuls plafonds non negociables du systeme vivent dans `RiskEngineConfig`.

    « Ces valeurs sont des points de depart a calibrer. » (section 6.5)
"""

import hashlib
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import DriverType
from domain.models import Confidence, CurrencyCode, Pair

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Hierarchie de liquidite de la section 6.12, hard gate. Le Tier 3
#: (exotiques) n'est pas enumere : tout ce qui n'est ni Tier 1 ni Tier 2 en
#: releve, et se trouve donc exclu — « spreads et gaps incompatibles avec un
#: risk engine serieux ».
TIER_1_PAIRS: tuple[Pair, ...] = (
    Pair("EUR_USD"),
    Pair("USD_JPY"),
    Pair("GBP_USD"),
    Pair("USD_CHF"),
    Pair("USD_CAD"),
    Pair("AUD_USD"),
    Pair("NZD_USD"),
)

TIER_2_PAIRS: tuple[Pair, ...] = (
    Pair("EUR_GBP"),
    Pair("EUR_JPY"),
    Pair("GBP_JPY"),
    Pair("EUR_AUD"),
    Pair("AUD_JPY"),
)

#: Devises refuge (section 6.8) : elles se renforcent en risk-off « quelles que
#: soient leurs donnees domestiques ».
SAFE_HAVEN_CURRENCIES: tuple[CurrencyCode, ...] = ("JPY", "CHF")

#: Devises de risque : elles surperforment en risk-on.
RISK_CURRENCIES: tuple[CurrencyCode, ...] = ("AUD", "NZD", "CAD")

#: Les trois seuls niveaux de risque autorises (sheet.md section 58). Le
#: plafond du veto SOFT doit en faire partie : il plafonne, il n'invente pas un
#: quatrieme niveau.
_ALLOWED_RISK_LEVELS: tuple[Decimal, ...] = (Decimal("0.5"), Decimal("0.75"), Decimal("1.0"))


class FundamentalEngineConfig(BaseModel):
    """Reglages du moteur fondamental enrichi. Figee, empreinte SHA256."""

    model_config = _FROZEN

    # --- Decroissance des scores (section 6.5) ---------------------------
    #: Moteur principal : « 1 a 2 jours ». Valeur du document : 36 h.
    event_half_life_hours: Decimal = Field(default=Decimal(36), gt=0)
    #: Modulateur : « environ 1 semaine ». Valeur du document : 168 h.
    tactical_half_life_hours: Decimal = Field(default=Decimal(168), gt=0)
    #: Poids du tactique dans le score effectif. Le document dit « modulateur »
    #: sans chiffrer : moitie du poids de l'evenementiel est un point de depart
    #: a calibrer, jamais une regle metier.
    tactical_modulation_weight: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)

    # --- Delta-score (section 6.4) ---------------------------------------
    #: En deca, « un score eleve mais inchange n'est plus une information ».
    #: Aucun chiffre dans le document : seuil de depart, a calibrer.
    stale_score_delta_threshold: Decimal = Field(default=Decimal(5), ge=0)

    # --- Pricing gap (section 6.6) ---------------------------------------
    #: « environ 10 points de base ». Le document exige qu'il soit configurable.
    pricing_gap_threshold_bp: Decimal = Field(default=Decimal(10), gt=0)

    # --- Veto du biais de fond (section 6.3) ------------------------------
    #: « trade oppose + veto SOFT -> risque de base plafonne a 0,5 % ».
    soft_veto_risk_cap_pct: Decimal = Decimal("0.5")

    # --- Calibration de la confiance (section 6.13) -----------------------
    #: Cible du retrecissement : la confiance est ramenee vers cette valeur.
    confidence_prior: Confidence = 0.5
    #: Facteur de retrecissement. 0,375 reproduit l'exemple du document :
    #: 0,50 + (0,90 - 0,50) x 0,375 = 0,65.
    confidence_shrink: Confidence = 0.375
    #: Plafond dur de la confiance transmise au sizing.
    max_calibrated_confidence: Confidence = 0.75

    # --- Liquidite (section 6.12) ----------------------------------------
    tier1_pairs: tuple[Pair, ...] = TIER_1_PAIRS
    tier2_pairs: tuple[Pair, ...] = TIER_2_PAIRS

    # --- Modules transverses (sections 6.8 a 6.10) ------------------------
    safe_haven_currencies: tuple[CurrencyCode, ...] = SAFE_HAVEN_CURRENCIES
    risk_currencies: tuple[CurrencyCode, ...] = RISK_CURRENCIES
    #: « WTI monte fortement » n'est pas chiffre par le document : seuil de
    #: depart en pourcentage de variation, a calibrer.
    oil_significant_move_pct: Decimal = Field(default=Decimal("1.5"), gt=0)
    #: Idem pour USD/CNH, dont l'amplitude usuelle est bien plus faible.
    cnh_significant_move_pct: Decimal = Field(default=Decimal("0.3"), gt=0)
    #: Frontiere expansion/contraction d'un PMI : convention universelle, pas
    #: un reglage — mais exposee pour rester lisible dans l'empreinte.
    china_pmi_neutral: Decimal = Decimal(50)

    # --- Driver du jour (section 6.2) ------------------------------------
    #: Repricing du 2 ans a partir duquel les taux deviennent une histoire.
    rates_driver_threshold_bp: Decimal = Field(default=Decimal(5), gt=0)
    #: Repricing considere comme un mouvement plein (poids 1).
    rates_reference_bp: Decimal = Field(default=Decimal(15), gt=0)
    #: Ecart relatif en deca duquel deux candidats se valent : le driver est
    #: alors `MIXED`, ce qui est une reponse honnete, pas un echec.
    mixed_driver_margin: Decimal = Field(default=Decimal("0.15"), ge=0, le=1)
    #: Poids d'un contexte purement technique/liquidite, volontairement bas :
    #: il ne doit primer que faute de mieux.
    technical_liquidity_weight: Decimal = Field(default=Decimal("0.4"), ge=0, le=1)
    #: Multiplicateurs par type de driver, pour la calibration. Absent = 1.
    driver_weights: dict[DriverType, Decimal] = Field(default_factory=dict)
    #: Duree de validite d'une proposition de driver, bornee par ailleurs par
    #: l'entry lock de la journee.
    driver_validity_hours: int = Field(default=12, gt=0, le=48)
    #: Profondeur retenue pour les publications deja tombees.
    release_lookback_hours: int = Field(default=12, gt=0, le=48)
    #: Importance minimale (0-1) pour qu'une publication porte un driver.
    driver_release_min_importance: Confidence = 0.5

    # --- Vocabulaire des publications (section 6.2) -----------------------
    #: Rattachement d'une publication a une histoire, par mot-cle sur le nom de
    #: l'indicateur. Heuristique assumee et configurable : les fournisseurs ne
    #: publient aucune taxonomie commune, et deviner un type de driver a partir
    #: d'un libelle inconnu serait pire que ne rien conclure.
    inflation_keywords: tuple[str, ...] = ("CPI", "HICP", "PCE", "PPI", "INFLATION")
    employment_keywords: tuple[str, ...] = (
        "NFP",
        "PAYROLL",
        "EMPLOYMENT",
        "UNEMPLOYMENT",
        "JOBLESS",
        "WAGE",
        "EARNINGS",
    )
    central_bank_keywords: tuple[str, ...] = (
        "RATE DECISION",
        "FOMC",
        "ECB",
        "BOE",
        "BOJ",
        "BOC",
        "SNB",
        "RBA",
        "RBNZ",
        "MINUTES",
        "PRESS CONFERENCE",
    )

    @model_validator(mode="after")
    def _check_tiers(self) -> Self:
        overlap = set(self.tier1_pairs) & set(self.tier2_pairs)
        if overlap:
            msg = f"paire classee dans deux tiers : {sorted(str(p) for p in overlap)}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_currency_roles(self) -> Self:
        """Une devise ne peut pas etre refuge et devise de risque.

        Ce n'est pas une coquetterie : le module refuge favorise les unes et
        met les autres sous pression au meme instant. Une devise des deux cotes
        rendrait l'evaluation contradictoire avec elle-meme.
        """
        overlap = set(self.safe_haven_currencies) & set(self.risk_currencies)
        if overlap:
            msg = f"devise a la fois refuge et de risque : {sorted(overlap)}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_risk_cap(self) -> Self:
        if self.soft_veto_risk_cap_pct not in _ALLOWED_RISK_LEVELS:
            msg = (
                f"plafond de veto SOFT invalide : {self.soft_veto_risk_cap_pct} ; "
                "seuls 0.5 / 0.75 / 1.0 existent (sheet.md section 58) [RISK-003]"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_half_lives(self) -> Self:
        """Le tactique doit vivre plus longtemps que l'evenementiel.

        Inverser les deux ferait du modulateur le moteur : le score court
        survivrait au score long, et la hierarchie de la section 6.3 serait
        retournee sans que rien ne le signale.
        """
        if self.tactical_half_life_hours <= self.event_half_life_hours:
            msg = "demi-vies incoherentes : le tactique doit exceder l'evenementiel"
            raise ValueError(msg)
        if self.rates_reference_bp < self.rates_driver_threshold_bp:
            msg = "reference de repricing inferieure a son propre seuil de declenchement"
            raise ValueError(msg)
        return self

    def tradable_pairs(self) -> tuple[Pair, ...]:
        """Univers autorise : Tier 1 puis Tier 2, dans l'ordre du document."""
        return (*self.tier1_pairs, *self.tier2_pairs)

    def driver_weight(self, driver_type: DriverType) -> Decimal:
        """Multiplicateur de calibration d'un type de driver (1 par defaut)."""
        return self.driver_weights.get(driver_type, Decimal(1))

    def fingerprint(self) -> str:
        """SHA256 du dump canonique, embarque dans chaque sortie du moteur."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_FUNDAMENTAL_CONFIG = FundamentalEngineConfig()


__all__ = [
    "DEFAULT_FUNDAMENTAL_CONFIG",
    "RISK_CURRENCIES",
    "SAFE_HAVEN_CURRENCIES",
    "TIER_1_PAIRS",
    "TIER_2_PAIRS",
    "FundamentalEngineConfig",
]
