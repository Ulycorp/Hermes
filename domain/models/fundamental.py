"""Contrats de l'analyse fondamentale enrichie (plan section 6).

Source metier : `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`
sections 6.2 a 6.14, et `docs/strategie/ameliorations_daytrading.md` section I.

La hierarchie de decision intraday de la section 6.1 est ce que ces modeles
rendent representable, dans cet ordre :

    driver du jour > score evenementiel > score tactique > delta des scores
    > biais de fond (veto) > pricing gap > reaction reelle du marche

Trois proprietes structurelles traversent le module :

- **le biais de fond ne declenche jamais un trade** (section 6.3). Il porte un
  `VetoStrength`, jamais une taille ni une direction d'entree ;
- **une source absente reste absente**. Chaque bloc transverse (refuge,
  petrole, Chine, pricing gap, triangulation) est optionnel dans le rapport et
  porte ses propres `evidence` : `None` signifie « pas de donnee », jamais
  « neutre ». C'est l'invariant central du projet ;
- **le score brut a `computed_at` n'est jamais ecrase par sa decroissance**.
  `CurrencyIntradayScore` conserve la valeur d'origine et range la valeur
  decrue a cote, ce qui rend `apply_decay` rejouable et auditable.

Le rapport `FundamentalReportV2` suit champ pour champ le JSON de la
section 6.14, avec deux ecarts documentes : `safe_haven_context` porte
l'evaluation structuree (`SafeHavenAssessment`) et non la chaine illustrative
« JPY_SUPPORTED », et `central_bank_context` est indexe par devise.
"""

from decimal import Decimal
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import (
    DataQualityStatus,
    Direction,
    DriverType,
    FundamentalBias,
    LiquidityTier,
    SafeHavenContext,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models.common import (
    SCHEMA_VERSION,
    Confidence,
    CurrencyCode,
    FiniteDecimal,
    Pair,
    SemVer,
    Sha256Hex,
    UtcDatetime,
)
from domain.models.macro import CentralBankData

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Borne des scores par devise. Les documents parlent d'un score « normalise »
#: (fondamentale section 16) sans fixer d'echelle ; l'echelle -100..+100 est un
#: choix de ce depot, gele ici parce qu'un `PairScore` (section 17) n'a de sens
#: comparable que si les deux devises sont mesurees sur la meme regle.
MAX_ABS_SCORE = Decimal(100)

#: Borne d'un delta ou d'un score relatif : deux scores bornes se soustraient.
MAX_ABS_RELATIVE_SCORE = MAX_ABS_SCORE * 2


def _check_bound(value: Decimal | None, *, bound: Decimal, label: str) -> None:
    if value is not None and abs(value) > bound:
        msg = f"{label} hors bornes : {value} (attendu dans [-{bound}, {bound}])"
        raise ValueError(msg)


class CurrencyIntradayScore(BaseModel):
    """Scores intraday d'une devise (plan sections 6.3 a 6.5).

    Deux horizons, deux roles : l'evenementiel (demi-vie 36 h) est le moteur
    principal, le tactique (demi-vie 168 h) n'est qu'un modulateur. Les fondre
    en un seul chiffre ferait disparaitre exactement l'information que la
    section 6.3 demande de separer.

    `event_score` et `tactical_score` sont les valeurs **telles que calculees a
    `computed_at`** et ne bougent plus. La decroissance ecrit dans
    `*_decayed` : conserver les deux permet de rejouer le calcul, et empeche
    une double decroissance si `apply_decay` est appele deux fois.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    currency: CurrencyCode
    #: Moteur principal (publication, surprise, banque centrale, intervention).
    event_score: FiniteDecimal
    #: Modulateur (tendance des donnees, sequence de surprises, trajectoire).
    tactical_score: FiniteDecimal
    #: Variation depuis la mesure precedente. `None` = pas de mesure
    #: precedente connue : un delta inconnu n'est pas un delta nul (section 6.4).
    event_score_delta: FiniteDecimal | None = None
    tactical_score_delta: FiniteDecimal | None = None
    computed_at: UtcDatetime
    decayed_at: UtcDatetime | None = None
    event_score_decayed: FiniteDecimal | None = None
    tactical_score_decayed: FiniteDecimal | None = None
    data_quality: DataQualityStatus = DataQualityStatus.FRESH
    sources: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_scores(self) -> Self:
        for label, value in (
            ("event_score", self.event_score),
            ("tactical_score", self.tactical_score),
            ("event_score_decayed", self.event_score_decayed),
            ("tactical_score_decayed", self.tactical_score_decayed),
        ):
            _check_bound(value, bound=MAX_ABS_SCORE, label=label)
        for label, value in (
            ("event_score_delta", self.event_score_delta),
            ("tactical_score_delta", self.tactical_score_delta),
        ):
            _check_bound(value, bound=MAX_ABS_RELATIVE_SCORE, label=label)
        return self

    @model_validator(mode="after")
    def _check_decay_coherence(self) -> Self:
        """La decroissance est complete ou absente, jamais a moitie appliquee."""
        decayed = (self.event_score_decayed, self.tactical_score_decayed)
        if self.decayed_at is None:
            if any(value is not None for value in decayed):
                msg = "score decru sans instant de decroissance : incoherent"
                raise ValueError(msg)
            return self
        if any(value is None for value in decayed):
            msg = "decroissance partielle : les deux scores doivent etre decrus"
            raise ValueError(msg)
        if self.decayed_at < self.computed_at:
            msg = "decroissance anterieure au calcul du score : look-ahead refuse"
            raise ValueError(msg)
        return self

    @property
    def is_decayed(self) -> bool:
        return self.decayed_at is not None

    @property
    def current_event_score(self) -> Decimal:
        """Valeur utilisable : decrue si elle l'a ete, brute sinon."""
        return self.event_score if self.event_score_decayed is None else self.event_score_decayed

    @property
    def current_tactical_score(self) -> Decimal:
        if self.tactical_score_decayed is None:
            return self.tactical_score
        return self.tactical_score_decayed


class BackgroundBias(BaseModel):
    """Biais de fond hebdomadaire d'une devise (plan section 6.3).

    > Il ne declenche pas le trade. Il sert de veto.

    Mis a jour une fois par semaine, dans la revue du vendredi et nulle part
    ailleurs : un veto qui bouge en cours de semaine n'est plus un garde-fou,
    c'est une opinion de plus.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    currency: CurrencyCode
    direction: FundamentalBias
    veto: VetoStrength = VetoStrength.NONE
    updated_at: UtcDatetime
    valid_until: UtcDatetime
    rationale: str = ""

    @model_validator(mode="after")
    def _check_validity(self) -> Self:
        if self.valid_until <= self.updated_at:
            msg = "biais de fond invalide : expiration avant mise a jour"
            raise ValueError(msg)
        if self.direction is FundamentalBias.NEUTRAL and self.veto is not VetoStrength.NONE:
            msg = "un biais NEUTRAL ne peut opposer aucun veto : il n'a pas de camp"
            raise ValueError(msg)
        return self

    def is_valid_at(self, at: UtcDatetime) -> bool:
        return self.updated_at <= at < self.valid_until


class BackgroundVetoAssessment(BaseModel):
    """Veto agrege sur une paire et une direction (plan section 6.3).

    Les deux devises d'une paire portent chacune leur biais, et un trade les
    engage en sens contraires : le veto retenu est le plus severe des deux.
    Les devises sans biais connu sont listees a part — l'absence de biais ne
    vaut pas feu vert, elle vaut « on ne sait pas », et Hermes doit le lire.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    direction: Direction
    strength: VetoStrength
    by_currency: dict[CurrencyCode, VetoStrength] = Field(default_factory=dict)
    missing_currencies: tuple[CurrencyCode, ...] = ()
    rationale: tuple[str, ...] = ()

    @property
    def is_blocking(self) -> bool:
        """HARD contre le biais de fond : le trade ne se fait pas."""
        return self.strength is VetoStrength.HARD


class PricingGap(BaseModel):
    """Ecart entre la vue Hermes et le pricing marche (plan section 6.6).

    > vue Hermes sur la trajectoire de taux - pricing marche

    C'est le seul endroit du systeme ou un « edge » fondamental est mesure :
    si le marche price deja ce que Hermes pense, il n'y a rien a gagner, quelle
    que soit la qualite du raisonnement.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    currency: CurrencyCode
    #: Trajectoire attendue par Hermes, en points de base.
    hermes_view_bp: FiniteDecimal
    #: Trajectoire deja pricee par le marche (OIS, futures), en points de base.
    market_pricing_bp: FiniteDecimal
    gap_bp: FiniteDecimal
    has_edge: bool
    threshold_bp: FiniteDecimal = Field(gt=0)
    #: Echeance visee (« prochaine reunion », « 2026-12 »...). Libre : les
    #: documents n'imposent aucune taxonomie d'horizon.
    horizon: str | None = None

    @model_validator(mode="after")
    def _check_arithmetic(self) -> Self:
        """Le modele ne peut pas mentir sur son propre calcul."""
        expected = self.hermes_view_bp - self.market_pricing_bp
        if self.gap_bp != expected:
            msg = f"pricing gap incoherent : {self.gap_bp} au lieu de {expected}"
            raise ValueError(msg)
        if self.has_edge != (abs(self.gap_bp) >= self.threshold_bp):
            msg = "has_edge incoherent avec l'ecart et le seuil"
            raise ValueError(msg)
        return self

    @property
    def supports_currency(self) -> bool | None:
        """Vrai si l'ecart est favorable a la devise, `None` sans edge.

        Hermes voit plus de resserrement que le marche -> soutien de la devise.
        Sans edge, la question n'a pas de reponse : ne pas repondre `False`,
        qui se lirait « pression baissiere ».
        """
        return self.gap_bp > 0 if self.has_edge else None


class CrossTriangulation(BaseModel):
    """Coherence d'une croix avec ses deux jambes en dollar (section 6.11).

    > Une croix n'est jamais un marche independant : c'est un produit de deux
    > jambes.

    `leg_a`/`leg_b` sont `None` quand la triangulation ne s'applique pas
    (paire deja en dollar) ou quand une devise sort du perimetre : dans les
    deux cas le verdict est `UNKNOWN` et `detail` dit lequel des deux.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    leg_a: Pair | None = None
    leg_b: Pair | None = None
    verdict: TriangulationVerdict = TriangulationVerdict.UNKNOWN
    detail: str = ""

    @property
    def is_blocking(self) -> bool:
        """INCOHERENT : « warning fort ou NO_TRADE » (section 6.11)."""
        return self.verdict is TriangulationVerdict.INCOHERENT


class SafeHavenAssessment(BaseModel):
    """Module refuge transversal (plan section 6.8).

    > En risk-off : JPY et CHF se renforcent quelles que soient leurs donnees
    > domestiques. En risk-on : AUD, NZD, CAD surperforment.

    Le regime remplace le Dollar Smile pour les paires non-USD ; le Smile
    reste un sous-module reserve aux paires en dollar.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    context: SafeHavenContext
    favoured_currencies: tuple[CurrencyCode, ...] = ()
    pressured_currencies: tuple[CurrencyCode, ...] = ()
    evidence: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_disjoint(self) -> Self:
        overlap = set(self.favoured_currencies) & set(self.pressured_currencies)
        if overlap:
            msg = f"devise a la fois favorisee et sous pression : {sorted(overlap)}"
            raise ValueError(msg)
        return self


class CommodityContext(BaseModel):
    """Contexte matiere premiere, WTI -> CAD (plan section 6.9).

    > Le WTI ne declenche jamais seul une position.

    Le modele ne porte donc **aucun verdict directionnel** : il dit quelle
    devise est soutenue ou sous pression, et laisse le setup technique, le
    Risk Engine et Hermes faire le reste.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    #: Symbole suivi (« WTI »). Libre : aucune taxonomie imposee.
    commodity: str = Field(min_length=1)
    #: Variation observee en pourcentage. `None` = source indisponible.
    change_pct: FiniteDecimal | None = None
    move_is_significant: bool = False
    supported_currencies: tuple[CurrencyCode, ...] = ()
    pressured_currencies: tuple[CurrencyCode, ...] = ()
    #: Paires ou l'effet se lit directement (USD/CAD pour le WTI).
    watched_pairs: tuple[Pair, ...] = ()
    evidence: tuple[str, ...] = ()

    @property
    def has_signal(self) -> bool:
        return self.move_is_significant and bool(self.supported_currencies)


class ChinaContext(BaseModel):
    """Contexte Chine pour AUD et NZD (plan section 6.10).

    Convention de signe explicite : `cnh_change_pct` est la variation de
    **USD/CNH**. Une hausse est donc un yuan plus faible, c'est-a-dire une
    pression sur AUD et NZD. Sans cette convention ecrite, le signe se
    retournerait silencieusement au premier changement de fournisseur.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    cnh_change_pct: FiniteDecimal | None = None
    china_pmi: FiniteDecimal | None = None
    #: `None` quand le PMI est absent : jamais devine a partir du CNH.
    pmi_expansion: bool | None = None
    asian_sentiment: SafeHavenContext = SafeHavenContext.UNKNOWN
    supported_currencies: tuple[CurrencyCode, ...] = ()
    pressured_currencies: tuple[CurrencyCode, ...] = ()
    evidence: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_disjoint(self) -> Self:
        overlap = set(self.supported_currencies) & set(self.pressured_currencies)
        if overlap:
            msg = f"devise a la fois soutenue et sous pression : {sorted(overlap)}"
            raise ValueError(msg)
        return self

    @property
    def has_signal(self) -> bool:
        return bool(self.supported_currencies or self.pressured_currencies)


class DriverProposal(BaseModel):
    """Proposition de driver du jour (plan sections 6.2 et 7.4).

    > Hermes choisit le driver final a partir des rapports.

    C'est une **proposition** : le moteur assemble, classe et expose ses
    contradictions, il ne tranche pas. Le `DriverOfDay` persiste, lui, le choix
    d'Hermes — les deux objets sont volontairement distincts pour que la trace
    montre ce qui a ete propose *et* ce qui a ete retenu.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    proposal_id: UUID = Field(default_factory=uuid4)
    driver_type: DriverType
    narrative: str = Field(min_length=1)
    affected_currencies: tuple[CurrencyCode, ...] = ()
    affected_pairs: tuple[Pair, ...] = ()
    #: Reaction attendue par devise **si** le driver se realise. Vide pour un
    #: driver evenementiel non encore publie : anticiper le sens d'une surprise
    #: serait inventer la donnee que l'on attend.
    expected_reactions: dict[CurrencyCode, FundamentalBias] = Field(default_factory=dict)
    confidence: Confidence = 0.0
    supporting_evidence: tuple[str, ...] = ()
    #: Un driver sans contradiction listee est suspect, pas rassurant.
    contradictions: tuple[str, ...] = ()
    #: Candidats ecartes, avec leur poids : la trace du choix, pas son resultat.
    alternatives: tuple[str, ...] = ()
    valid_from: UtcDatetime
    valid_until: UtcDatetime | None = None
    refresh_triggers: tuple[str, ...] = ()
    data_quality: DataQualityStatus = DataQualityStatus.FRESH
    missing_inputs: tuple[str, ...] = ()
    engine_version: SemVer
    config_fingerprint: Sha256Hex

    @model_validator(mode="after")
    def _check_validity(self) -> Self:
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            msg = "proposition de driver invalide : expiration avant debut de validite"
            raise ValueError(msg)
        if self.data_quality is DataQualityStatus.MISSING and not self.missing_inputs:
            msg = "qualite MISSING sans entree manquante nommee : refuse"
            raise ValueError(msg)
        return self


class FundamentalReportV2(BaseModel):
    """Rapport fondamental enrichi (plan section 6.14).

    Il reprend la structure du JSON du document et y ajoute ce que la
    tracabilite exige partout ailleurs dans le depot : instant d'analyse,
    version de moteur, empreinte de configuration, qualite de donnee et
    avertissements.

    `confidence_raw` est la confiance affichee par l'analyste ;
    `confidence_calibrated` est celle que le Risk Engine a le droit de lire.
    La seconde ne peut jamais depasser la premiere (section 6.13 : « le Risk
    Engine ne doit pas utiliser directement une confiance brute »).
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    report_id: UUID = Field(default_factory=uuid4)
    pair: Pair
    as_of: UtcDatetime
    liquidity_tier: LiquidityTier
    driver_of_day: DriverType = DriverType.NONE
    event_score_delta: dict[CurrencyCode, FiniteDecimal] = Field(default_factory=dict)
    tactical_score_delta: dict[CurrencyCode, FiniteDecimal] = Field(default_factory=dict)
    #: Score relatif de la paire (fondamentale section 17) ; `None` si l'une
    #: des deux devises n'a pas de score connu.
    pair_score: FiniteDecimal | None = None
    pair_score_delta: FiniteDecimal | None = None
    background_bias: dict[CurrencyCode, FundamentalBias] = Field(default_factory=dict)
    background_veto: VetoStrength = VetoStrength.NONE
    pricing_gap: PricingGap | None = None
    central_bank_context: dict[CurrencyCode, CentralBankData] = Field(default_factory=dict)
    safe_haven_context: SafeHavenAssessment | None = None
    commodity_context: CommodityContext | None = None
    china_context: ChinaContext | None = None
    cross_triangulation: CrossTriangulation | None = None
    confidence_raw: Confidence = 0.0
    confidence_calibrated: Confidence = 0.0
    recommendation: FundamentalBias = FundamentalBias.NEUTRAL
    #: « Une these qui ne peut pas etre refutee n'est pas une these. »
    invalidation_conditions: tuple[str, ...] = ()
    data_quality: DataQualityStatus = DataQualityStatus.FRESH
    warnings: tuple[str, ...] = ()
    engine_version: SemVer
    config_fingerprint: Sha256Hex

    @model_validator(mode="after")
    def _check_confidence(self) -> Self:
        if self.confidence_calibrated > self.confidence_raw:
            msg = (
                "confiance calibree superieure a la confiance brute : la "
                "calibration comprime, elle n'augmente jamais (section 6.13)"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_degradation(self) -> Self:
        if self.data_quality is not DataQualityStatus.FRESH and not self.warnings:
            msg = "rapport degrade sans avertissement : la degradation doit se lire"
            raise ValueError(msg)
        return self

    @property
    def is_tradable_tier(self) -> bool:
        """Hard gate de liquidite (section 6.12) : le tier 3 est exclu."""
        return self.liquidity_tier.is_tradable

    @property
    def has_edge(self) -> bool | None:
        """Edge de pricing, `None` quand aucun gap n'a pu etre mesure."""
        return self.pricing_gap.has_edge if self.pricing_gap is not None else None


__all__ = [
    "MAX_ABS_RELATIVE_SCORE",
    "MAX_ABS_SCORE",
    "BackgroundBias",
    "BackgroundVetoAssessment",
    "ChinaContext",
    "CommodityContext",
    "CrossTriangulation",
    "CurrencyIntradayScore",
    "DriverProposal",
    "FundamentalReportV2",
    "PricingGap",
    "SafeHavenAssessment",
]
