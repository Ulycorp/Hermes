"""Les onze controles de session avant approbation (plan §11.7).

    phase / fenetre paire / blackout / tier liquidite / watchlist /
    plan conditionnel / temps avant entry lock / temps avant flat /
    biais de fond / triangulation / regulateur

Le Risk Engine **ne recalcule rien** de ce que d'autres composants savent
deja : il recoit un `TradingGateEvaluation` produit par le calendrier (phase,
session, fenetre, blackout, temps restants), un tier de liquidite, un verdict
de triangulation, un veto de biais de fond et un etat de regulateur. C'est le
critere de fin de la section 3.10 (« aucun autre service ne calcule ses
propres horaires Paris ») applique a la lettre : un moteur qui refait le
calcul finit par diverger de celui qui fait autorite.

Ce que le module ajoute par-dessus le verdict horaire, ce sont les controles
qui n'appartiennent qu'au risque : la double lecture de la phase et des
marges, la discipline de watchlist, et les trois freins qualitatifs.

Deux choix explicites :

- **tous les motifs sont rendus**, pas seulement le premier. Le depot rapporte
  deja l'integralite des violations (`RiskEvaluation.rejected_codes`) : savoir
  qu'un trade echoue sur la fenetre *et* sur le tier de liquidite vaut mieux
  que de decouvrir le second refus au tir suivant ;
- **une information absente refuse**. Un tier de liquidite inconnu vaut refus,
  jamais « probablement tier 1 » : c'est l'invariant central du projet, et
  c'est aussi le seul defaut sur : un refus coute une occasion, une hypothese
  coute une position.
"""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    LiquidityTier,
    NoTradeReason,
    RegulatorState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import CurrencyCode, Pair, TradingGateEvaluation
from engines.calendar import is_friday
from engines.risk.config import RiskEngineConfig

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Phases anterieures au Morning Brief. L'exigence de contexte de §7.8 porte
#: sur « toute entree posterieure a 08h00 » : avant, le brief n'existe pas
#: encore et ne peut pas etre cite.
_PRE_BRIEF_PHASES: frozenset[TradingPhase] = frozenset(
    {TradingPhase.RESET, TradingPhase.ASIA_SENTINEL, TradingPhase.MORNING_BRIEF}
)


class SessionGateContext(BaseModel):
    """Entrees des controles de session, **deja calculees** par leurs proprietaires.

    Chaque champ vient du composant qui fait autorite : le calendrier pour
    `gate`, la classification d'instruments pour `liquidity_tier`, le Morning
    Brief pour les trois identifiants, l'analyse fondamentale pour le veto et
    la triangulation, le regulateur statistique pour `regulator`.

    Les deux marges voyagent dans le contexte plutot que dans une
    configuration : la fonction d'evaluation reste une fonction d'un seul
    argument, et l'appelant les lit dans `RiskEngineConfig`.
    """

    model_config = _FROZEN

    gate: TradingGateEvaluation
    #: `None` = tier inconnu, traite comme non tradable (jamais devine).
    liquidity_tier: LiquidityTier | None = None
    morning_brief_id: UUID | None = None
    watchlist_entry_id: UUID | None = None
    conditional_plan_id: UUID | None = None
    #: Seule exception de §7.8 : un evenement critique asiatique avant le brief.
    critical_asian_event: bool = False
    background_veto: VetoStrength = VetoStrength.NONE
    triangulation: TriangulationVerdict = TriangulationVerdict.UNKNOWN
    regulator: RegulatorState = RegulatorState.NORMAL
    #: Statut de la journee logique. `None` = journee inconnue, traitee comme
    #: non tradable : une anomalie constatee au reset de 23h00 (ROUTINE-003)
    #: doit fermer la journee suivante, et elle ne le ferait pas si le statut
    #: n'atteignait jamais le composant qui autorise.
    trading_day_status: TradingDayStatus | None = None
    #: Le setup est-il de qualite maximale ? Seule porte de sortie du creux de
    #: midi (§12.8) et de l'apres-midi new-yorkais (§12.11), ou l'entree est
    #: refusee par defaut.
    #:
    #: **Ce champ n'est jamais accepte d'un appelant** : c'est le seul du
    #: contexte qui pourrait *desserrer* une porte, et le laisser declarer
    #: reviendrait a laisser Hermes se delivrer sa propre derogation. Le Risk
    #: Engine le recalcule avec `is_a_plus_setup_from` avant d'evaluer.
    is_a_plus_setup: bool = False
    #: Devise qui **porte le mouvement** : celle du driver du jour, celle dont
    #: la publication ou la banque centrale explique le setup.
    #:
    #: L'union des fenetres rend une paire tradable des que **l'une** de ses
    #: deux devises est en session. Elle ne dit pas laquelle. A 09h30,
    #: `EUR/USD` est ouvert parce que l'euro l'est ; un setup porte par le
    #: dollar y emprunterait la legitimite de l'euro alors que le dollar dort,
    #: c'est-a-dire au moment ou son spread est le plus large.
    #:
    #: `None` = non declaree. Le controle est alors non evaluable, pas vert.
    driver_currency: CurrencyCode | None = None
    #: La devise porteuse est-elle dans **sa propre** fenetre a cet instant ?
    #: Calcule par le calendrier, jamais par l'appelant.
    driver_currency_in_session: bool | None = None
    #: Session a laquelle le setup appartient (celle de sa detection). Un
    #: setup d'open de Londres n'a plus de sens a 19h00, meme si la paire est
    #: encore dans une fenetre ouverte par sa jambe americaine.
    setup_session: TradingSession | None = None
    #: Type de setup propose, confronte a ce que le plan conditionnel autorise.
    setup_type: str | None = None
    #: Types de setup autorises par le plan conditionnel du jour pour cette
    #: paire (§4.7). Vide = plan sans restriction declaree.
    allowed_setup_types: tuple[str, ...] = ()
    min_seconds_before_entry_lock: int = Field(default=0, ge=0)
    min_seconds_before_flat: int = Field(default=0, ge=0)
    #: L'appelant a-t-il fourni la couche metier (tier, watchlist, veto,
    #: triangulation, regulateur, statut de journee) ?
    #:
    #: `False` signifie « non renseigne », pas « conforme » : les controles
    #: correspondants sont alors **non evaluables** et rapportes comme tels,
    #: au lieu d'etre comptes verts. La distinction est la meme qu'entre
    #: `Unevaluable` et `None` cote Watcher, et elle a la meme raison d'etre :
    #: sans elle, un systeme qui ne connait pas encore sa watchlist serait
    #: indiscernable d'un systeme qui l'a verifiee.
    #:
    #: Les controles **horaires**, eux, s'appliquent toujours : ils ne
    #: dependent que de l'horloge et de la paire, que le Risk Engine
    #: recalcule lui-meme.
    business_context_known: bool = True

    @property
    def pair(self) -> Pair:
        return self.gate.pair

    @property
    def session(self) -> TradingSession:
        return self.gate.session

    @property
    def is_friday(self) -> bool:
        """Regime du vendredi, lu sur la journee logique du verdict horaire."""
        return is_friday(self.gate.trading_date)

    @property
    def has_brief_context(self) -> bool:
        """Les trois references obligatoires de §7.8 sont-elles citees ?"""
        return (
            self.morning_brief_id is not None
            and self.watchlist_entry_id is not None
            and self.conditional_plan_id is not None
        )


def _brief_context_satisfied(context: SessionGateContext) -> bool:
    """Discipline de watchlist et de plan conditionnel (§7.8, ROUTINE-007).

    Apres le brief, les trois identifiants sont obligatoires. Avant le brief,
    la seule porte ouverte est l'evenement critique asiatique : une entree
    nocturne sans evenement et sans contexte n'est pas une exception, c'est
    une entree hors discipline.
    """
    if context.has_brief_context:
        return True
    before_brief = context.gate.phase in _PRE_BRIEF_PHASES
    return before_brief and context.critical_asian_event


#: Phases ou l'entree est refusee **par defaut**, sauf setup de qualite
#: maximale. Elles restent dans `allows_new_entries` parce que la question s'y
#: pose encore — a la difference du pre-open ou du blackout, ou elle ne se
#: pose pas du tout.
_DEFENSIVE_PHASES: frozenset[TradingPhase] = frozenset(
    {TradingPhase.MIDDAY, TradingPhase.NY_AFTERNOON}
)


class AnalysisFacts(BaseModel):
    """Ce que seule l'analyse qui vient d'etre produite peut dire.

    Ce type existe pour une raison unique et suffisante : **empecher
    structurellement un appelant de desserrer un controle**. Le Risk Engine
    relit en base la watchlist, le plan, la journee, le biais de fond, le
    regulateur et le tier de liquidite ; il recalcule l'horloge et la qualite
    A+. Restent quatre faits qui n'ont de trace nulle part parce qu'ils
    naissent du rapport lui-meme — les voici, et rien d'autre.

    Chacun ne peut qu'**ajouter** un refus. Un champ laisse a `None` n'ouvre
    donc jamais une porte : il rend le controle non evaluable, ce que
    `checks` rapporte. C'est aussi pourquoi `SessionGateContext` n'est plus
    accepte a l'entree du service : un appelant qui pouvait fournir un `gate`
    ou un `watchlist_entry_id` pouvait, de fait, s'auto-autoriser.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Devise qui porte le mouvement (celle du driver du jour).
    driver_currency: CurrencyCode | None = None
    #: Session de detection du setup.
    setup_session: TradingSession | None = None
    #: Type de setup, confronte au plan conditionnel du matin.
    setup_type: str | None = None
    #: Verdict de triangulation. `UNKNOWN` par defaut : ne pas trianguler
    #: n'est pas trianguler favorablement.
    triangulation: TriangulationVerdict = TriangulationVerdict.UNKNOWN

    def as_overrides(self) -> dict[str, object]:
        """Champs a poser sur le contexte de session."""
        return {
            "driver_currency": self.driver_currency,
            "setup_session": self.setup_session,
            "setup_type": self.setup_type,
            "triangulation": self.triangulation,
        }


def is_a_plus_setup_from(
    *,
    quality_score: int | None,
    reward_risk_ratio: Decimal | None,
    liquidity_tier: LiquidityTier | None,
    background_veto: VetoStrength,
    triangulation: TriangulationVerdict,
    driver_currency_in_session: bool | None,
    config: RiskEngineConfig,
) -> bool:
    """Definition **deterministe** du setup A+ (§11.3).

    Le document enumere six conditions et exige qu'elles soient
    deterministes : « qualite au-dessus du seuil, driver aligne, biais de fond
    aligne, aucun warning critique, liquidite suffisante, R/R valide ». Toutes
    sont calculables ici, donc aucune n'a besoin d'etre declaree — et c'est
    tant mieux : un setup A+ ouvre le creux de midi, l'apres-midi
    new-yorkaise et la session asiatique.

    Chaque condition absente vaut `False`, jamais un doute favorable. Un setup
    dont on ignore le R/R n'est pas un setup de qualite maximale, et une
    triangulation `UNKNOWN` n'est pas une triangulation reussie : ne pas avoir
    verifie la coherence des trois lectures ne vaut pas les avoir vues
    concorder.
    """
    return (
        quality_score is not None
        and quality_score >= config.quality_max_from
        and reward_risk_ratio is not None
        and reward_risk_ratio >= config.rr_required_for_max_risk
        and liquidity_tier is LiquidityTier.TIER_1
        and background_veto is VetoStrength.NONE
        and triangulation is TriangulationVerdict.COHERENT
        and driver_currency_in_session is True
    )


def _setup_coherence_reasons(context: SessionGateContext) -> tuple[NoTradeReason, ...]:
    """Coherence entre le setup propose et la fenetre qui l'autorise.

    C'est le complement indispensable du mode `UNION` des fenetres. L'union
    ouvre la paire des que l'une de ses devises est en session ; ces trois
    controles verifient que le setup s'appuie bien sur **cette** devise-la,
    dans **cette** session-la, et avec un type que le plan du jour prevoyait :

    - **devise porteuse** : elle doit etre dans sa propre fenetre. Un setup
      dollar a 09h30 sur `EUR/USD` est refuse, un setup euro passe ;
    - **session du setup** : un setup detecte a l'open de Londres ne s'execute
      pas dans l'apres-midi new-yorkaise, la these n'est plus la meme ;
    - **type de setup** : le plan conditionnel du matin enumere ce qui est
      autorise sur cette paire ; y ajouter un setup en cours de journee
      reviendrait a reecrire le plan pour le faire coller au marche.

    Les trois refus sortent en `WINDOW_CLOSED` et `NOT_IN_WATCHLIST` : le
    catalogue de codes de §16.2 est ferme, et ces cas sont exactement « la
    fenetre n'est pas ouverte pour ce trade-la » et « ce trade ne figure pas
    dans le plan du jour ».

    Un champ non declare (`None`) ne produit aucun refus : l'appelant qui ne
    renseigne pas la devise porteuse n'obtient pas une autorisation plus
    large en silence, il obtient une evaluation dont `checks` dit qu'elle n'a
    pas verifie ce point.
    """
    reasons: list[NoTradeReason] = []

    if context.driver_currency is not None:
        carried_by_pair = context.driver_currency in context.pair.currencies
        if not carried_by_pair or context.driver_currency_in_session is False:
            reasons.append(NoTradeReason.WINDOW_CLOSED)

    if context.setup_session is not None and context.setup_session is not context.session:
        reasons.append(NoTradeReason.WINDOW_CLOSED)

    if (
        context.setup_type is not None
        and context.allowed_setup_types
        and context.setup_type not in context.allowed_setup_types
    ):
        reasons.append(NoTradeReason.NOT_IN_WATCHLIST)

    return tuple(reasons)


def evaluate_session_gates(context: SessionGateContext) -> tuple[NoTradeReason, ...]:
    """Tous les motifs de refus des controles de session, sans doublon.

    Un tuple vide signifie « aucun frein de session » — pas « trade
    autorise » : le budget, les verrous de journee, la geometrie et le sizing
    restent a evaluer par `evaluate_trade`.
    """
    reasons: list[NoTradeReason] = list(context.gate.reasons)

    # Double lecture volontaire de la phase et des fenetres : le calendrier les
    # a deja jugees, mais une evaluation construite a la main ou vieillie ne
    # doit pas pouvoir traverser le Risk Engine (meme logique que les controles
    # dupliques entre Risk Engine et Execution Gateway).
    if not context.gate.phase.allows_new_entries:
        reasons.append(NoTradeReason.WINDOW_CLOSED)
    if context.gate.seconds_to_entry_lock < context.min_seconds_before_entry_lock:
        reasons.append(NoTradeReason.WINDOW_CLOSED)
    if context.gate.seconds_to_flat < context.min_seconds_before_flat:
        reasons.append(NoTradeReason.TIME_TO_FLAT_INSUFFICIENT)

    if not context.business_context_known:
        # Couche metier absente : on ne pretend ni qu'elle est conforme, ni
        # qu'elle est en faute. Les interdictions horaires ci-dessus tiennent.
        return tuple(dict.fromkeys(reasons))

    if context.liquidity_tier is None or not context.liquidity_tier.is_tradable:
        reasons.append(NoTradeReason.LIQUIDITY_TIER)
    if not _brief_context_satisfied(context):
        reasons.append(NoTradeReason.NOT_IN_WATCHLIST)
    if context.background_veto is VetoStrength.HARD:
        reasons.append(NoTradeReason.BACKGROUND_VETO)

    reasons.extend(_setup_coherence_reasons(context))

    # Seul INCOHERENT refuse : MIXED est un avertissement dont l'arbitrage
    # appartient a Hermes, et UNKNOWN couvre les paires en USD, ou la
    # triangulation n'a pas de sens.
    if context.triangulation is TriangulationVerdict.INCOHERENT:
        reasons.append(NoTradeReason.CROSS_INCOHERENT)
    if context.regulator is RegulatorState.STOPPED_REVIEW:
        reasons.append(NoTradeReason.RISK_LOCK)

    # Journee degradee (ROUTINE-003) : le reset de 23h00 a constate une
    # anomalie et ouvert la journee en NO_TRADE_DEFAULT. Sans cette lecture,
    # le statut serait calcule, journalise... et ignore par le seul composant
    # capable de refuser.
    if context.trading_day_status is None or not context.trading_day_status.allows_new_entries:
        reasons.append(NoTradeReason.RISK_LOCK)

    # Creux de midi et apres-midi new-yorkais : « par defaut NO_NEW_ENTRY,
    # exception setup A+ » (§12.8 et §12.11). La definition de A+ est fournie
    # par l'appelant et deterministe (qualite au-dessus du seuil, driver
    # aligne, biais aligne, aucun warning critique, liquidite suffisante,
    # R/R valide — §11.3) : le Risk Engine ne la juge pas, il l'exige.
    if context.gate.phase in _DEFENSIVE_PHASES and not context.is_a_plus_setup:
        reasons.append(NoTradeReason.WINDOW_CLOSED)

    return tuple(dict.fromkeys(reasons))


__all__ = [
    "AnalysisFacts",
    "SessionGateContext",
    "evaluate_session_gates",
    "is_a_plus_setup_from",
]
