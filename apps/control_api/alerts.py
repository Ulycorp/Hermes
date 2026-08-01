"""Alertes critiques du cockpit (plan section 18.3).

    « L'alerting ne depend pas d'Hermes. » (section 18.3)

C'est la contrainte structurante de ce module, et elle a une consequence
directe sur son code : `evaluate_alerts` est une **fonction pure**, sans I/O,
sans agent, sans invocation de modele. Elle lit des faits deja observes par
leurs proprietaires (Risk Engine, reconciliation, flat manager, post-news) et
applique des regles chiffrees. Un LLM en panne, une session Claude Code
expiree ou un budget epuise ne doivent jamais eteindre la sonnette.

Deux principes.

**Un etat inconnu n'est pas un etat sain.** Quand une information de securite
manque — joignabilite du broker, issue du flat — l'alerte est levee malgre
tout, en `WARNING` et en le disant. Taire l'inconnu ferait passer un capteur
mort pour un systeme calme ; le hurler en `CRITICAL` noierait les vraies
urgences.

**Un seuil non calibre est un parametre, pas une constante cachee.** Les deux
seuils de marche (surprise BoJ, intervention) sont des arguments avec une
valeur initiale documentee : le plan ne les chiffre pas, et inventer une
constante en dur reviendrait a fabriquer une regle metier.

Le module ne decide de rien : il **signale**. Le kill switch appartient au
Risk Engine, la cloture au Gateway, et le cockpit n'a aucun acces broker.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import DiscrepancyKind, FlatOutcome, RiskLockState
from domain.models import (
    FlatOperation,
    MarketReaction,
    ReconciliationReport,
    RiskState,
)
from domain.models.common import SCHEMA_VERSION, FiniteDecimal, SemVer, UtcDatetime

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Les huit alertes critiques de la section 18.3, litteralement.
AlertCode = Literal[
    "BOJ_SURPRISE",
    "INTERVENTION",
    "BROKER_DISCONNECTED",
    "FLAT_FAILURE",
    "UNKNOWN_POSITION",
    "RISK_VIOLATION",
    "KILL_SWITCH",
    "DATA_FEED_FAILURE",
]

#: `WARNING` est reserve a l'inconnu : un fait avere est toujours `CRITICAL`.
AlertSeverity = Literal["CRITICAL", "WARNING"]

#: Ordre d'affichage, du plus grave au moins grave. Deux alertes de meme
#: severite sont ensuite triees par code : l'ordre est stable d'un appel a
#: l'autre, ce qui rend le diff de deux etats lisible.
_SEVERITY_RANK: Final[dict[str, int]] = {"CRITICAL": 0, "WARNING": 1}

#: Amplitude, en ATR, au-dela de laquelle une reaction a une decision BoJ est
#: qualifiee de surprise. Valeur initiale a calibrer sur donnees reelles : le
#: plan ne la chiffre pas (section 18.3).
DEFAULT_SURPRISE_ATR: Final = Decimal("2.0")

#: Amplitude, en ATR, evoquant une intervention sur le JPY. Meme statut : a
#: calibrer, jamais figee en dur ailleurs.
DEFAULT_INTERVENTION_ATR: Final = Decimal("4.0")


class Alert(BaseModel):
    """Une alerte levee par la supervision (plan section 18.3)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    code: AlertCode
    severity: AlertSeverity = "CRITICAL"
    #: Phrase lisible par un humain de garde, en francais.
    message: str = Field(min_length=1)
    at: UtcDatetime
    detail: str = ""


class AlertInputs(BaseModel):
    """Faits observes, tels que leurs proprietaires les ont etablis.

    Aucun champ n'est calcule ici : le Risk Engine possede son etat, la
    reconciliation ses ecarts, le flat manager son issue, le protocole
    post-news ses reactions. Le cockpit assemble, il ne mesure pas — et il
    n'a **aucun** acces broker pour le faire.

    Un champ a `None` signifie « non observe » et produit une alerte
    `WARNING` la ou l'ignorance est dangereuse (joignabilite du broker,
    issue du flat un soir de journee ouverte).
    """

    model_config = _FROZEN

    risk_state: RiskState | None = None
    #: Plafond de positions ouvertes, lu dans la configuration du Risk Engine.
    #: `None` = plafond inconnu : le controle est alors omis, jamais devine.
    max_open_positions: int | None = Field(default=None, ge=1)
    reconciliation: ReconciliationReport | None = None
    #: `None` = joignabilite non testee, ce qui n'est pas « joignable ».
    broker_reachable: bool | None = None
    flat_operation: FlatOperation | None = None
    #: La journee attend-elle un flat ? Sert a distinguer « pas encore » de
    #: « jamais fait » : avant l'echeance, l'absence d'operation est normale.
    flat_expected: bool = False
    #: Reaction mesuree a une decision de la Banque du Japon, s'il y en a eu.
    boj_reaction: MarketReaction | None = None
    #: Mouvement JPY de courte fenetre, en ATR, quand il a pu etre mesure.
    jpy_move_atr: FiniteDecimal | None = None
    #: Sources de donnees non fraiches, nommees par leur proprietaire.
    degraded_sources: tuple[str, ...] = ()


def _risk_alerts(inputs: AlertInputs, *, at: datetime) -> list[Alert]:
    state = inputs.risk_state
    if state is None:
        return [
            Alert(
                code="RISK_VIOLATION",
                severity="WARNING",
                message="Etat du Risk Engine illisible : aucune garantie de limite respectee.",
                at=at,
            )
        ]

    alerts: list[Alert] = []
    if state.kill_switch_engaged or state.lock_state is RiskLockState.KILL_SWITCH:
        alerts.append(
            Alert(
                code="KILL_SWITCH",
                message="Kill switch engage : aucun nouvel ordre ne sera place.",
                at=at,
                detail=state.lock_reason or "motif non renseigne",
            )
        )
    if state.daily_risk_reserved.amount > state.daily_risk_limit.amount:
        alerts.append(
            Alert(
                code="RISK_VIOLATION",
                message="Budget de risque quotidien depasse par les reservations en cours.",
                at=at,
                detail=(
                    f"reserve {state.daily_risk_reserved} pour une limite "
                    f"de {state.daily_risk_limit}"
                ),
            )
        )
    if inputs.max_open_positions is not None and state.open_positions > inputs.max_open_positions:
        alerts.append(
            Alert(
                code="RISK_VIOLATION",
                message="Plus de positions ouvertes que le plafond autorise.",
                at=at,
                detail=f"{state.open_positions} ouvertes pour {inputs.max_open_positions} permises",
            )
        )
    return alerts


def _broker_alerts(inputs: AlertInputs, *, at: datetime) -> list[Alert]:
    alerts: list[Alert] = []
    report = inputs.reconciliation

    reachable = inputs.broker_reachable
    if reachable is None and report is not None:
        reachable = report.broker_reachable
    if reachable is False:
        alerts.append(
            Alert(
                code="BROKER_DISCONNECTED",
                message="Broker injoignable : l'exposition reelle n'est plus verifiable.",
                at=at,
            )
        )
    elif reachable is None:
        alerts.append(
            Alert(
                code="BROKER_DISCONNECTED",
                severity="WARNING",
                message="Joignabilite du broker inconnue : aucune reconciliation recente.",
                at=at,
            )
        )

    if report is None:
        return alerts

    unknown = [item for item in report.discrepancies if item.kind is DiscrepancyKind.MISSING_LOCAL]
    if unknown:
        alerts.append(
            Alert(
                code="UNKNOWN_POSITION",
                message="Position ouverte chez le broker et inconnue localement.",
                at=at,
                detail="; ".join(item.detail for item in unknown),
            )
        )
    others = [
        item for item in report.discrepancies if item.kind is not DiscrepancyKind.MISSING_LOCAL
    ]
    if others:
        alerts.append(
            Alert(
                code="RISK_VIOLATION",
                message="Ecart local/broker constate a la reconciliation.",
                at=at,
                detail="; ".join(f"{item.kind.value}: {item.detail}" for item in others),
            )
        )
    return alerts


def _flat_alerts(inputs: AlertInputs, *, at: datetime) -> list[Alert]:
    operation = inputs.flat_operation
    if operation is None:
        if not inputs.flat_expected:
            return []
        return [
            Alert(
                code="FLAT_FAILURE",
                severity="WARNING",
                message="Flat attendu et aucune operation tracee : issue inconnue.",
                at=at,
            )
        ]

    try:
        outcome = FlatOutcome(operation.outcome)
    except ValueError:
        return [
            Alert(
                code="FLAT_FAILURE",
                severity="WARNING",
                message="Issue de flat non interpretable : etat des positions inconnu.",
                at=at,
                detail=operation.outcome,
            )
        ]

    if outcome.is_clean and operation.is_clean:
        return []
    return [
        Alert(
            code="FLAT_FAILURE",
            message="Flat obligatoire incomplet : des positions survivent a la journee.",
            at=at,
            detail=(
                f"{outcome.value}, {operation.positions_after} position(s) restante(s) "
                f"apres {operation.attempts} tentative(s)"
            ),
        )
    ]


def _market_alerts(
    inputs: AlertInputs,
    *,
    at: datetime,
    surprise_atr: Decimal,
    intervention_atr: Decimal,
) -> list[Alert]:
    alerts: list[Alert] = []
    reaction = inputs.boj_reaction
    if reaction is not None and reaction.amplitude_atr is not None:
        if reaction.amplitude_atr >= surprise_atr:
            alerts.append(
                Alert(
                    code="BOJ_SURPRISE",
                    message="Reaction hors norme a une decision de la Banque du Japon.",
                    at=at,
                    detail=(
                        f"{reaction.pair} : {reaction.amplitude_atr} ATR (seuil {surprise_atr})"
                    ),
                )
            )
    elif reaction is not None:
        alerts.append(
            Alert(
                code="BOJ_SURPRISE",
                severity="WARNING",
                message="Decision BoJ observee sans amplitude mesurable : reaction non jugee.",
                at=at,
                detail=reaction.quality.value,
            )
        )

    if inputs.jpy_move_atr is not None and inputs.jpy_move_atr >= intervention_atr:
        alerts.append(
            Alert(
                code="INTERVENTION",
                message="Mouvement JPY compatible avec une intervention officielle.",
                at=at,
                detail=f"{inputs.jpy_move_atr} ATR (seuil {intervention_atr})",
            )
        )
    return alerts


def evaluate_alerts(
    inputs: AlertInputs,
    *,
    at: datetime,
    surprise_atr: Decimal = DEFAULT_SURPRISE_ATR,
    intervention_atr: Decimal = DEFAULT_INTERVENTION_ATR,
) -> tuple[Alert, ...]:
    """Les huit alertes critiques de la section 18.3, par regles chiffrees.

    Fonction pure : aucun appel reseau, aucun agent, aucune horloge murale.
    `at` est l'instant d'evaluation, fourni par l'appelant — c'est ce qui rend
    l'evaluation rejouable a l'identique sur un incident passe.

    Args:
        inputs: faits observes par leurs proprietaires respectifs.
        at: instant de l'evaluation.
        surprise_atr: amplitude qualifiant une surprise BoJ, en ATR.
        intervention_atr: amplitude evoquant une intervention, en ATR.

    Le resultat est trie severite puis code : deux evaluations du meme etat
    rendent la meme sequence.
    """
    alerts = [
        *_risk_alerts(inputs, at=at),
        *_broker_alerts(inputs, at=at),
        *_flat_alerts(inputs, at=at),
        *_market_alerts(
            inputs, at=at, surprise_atr=surprise_atr, intervention_atr=intervention_atr
        ),
    ]
    if inputs.degraded_sources:
        alerts.append(
            Alert(
                code="DATA_FEED_FAILURE",
                message="Flux de donnees degrade : des analyses tournent sans source fiable.",
                at=at,
                detail=", ".join(inputs.degraded_sources),
            )
        )
    return tuple(sorted(alerts, key=lambda alert: (_SEVERITY_RANK[alert.severity], alert.code)))


def critical_only(alerts: Sequence[Alert]) -> tuple[Alert, ...]:
    """Les seules alertes qui justifient de reveiller quelqu'un la nuit."""
    return tuple(alert for alert in alerts if alert.severity == "CRITICAL")


__all__ = [
    "DEFAULT_INTERVENTION_ATR",
    "DEFAULT_SURPRISE_ATR",
    "Alert",
    "AlertCode",
    "AlertInputs",
    "AlertSeverity",
    "critical_only",
    "evaluate_alerts",
]
