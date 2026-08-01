"""Evaluateurs de conditions de surveillance (PLAN sections 90-91).

Sept types de conditions, sept fonctions **pures** : `(condition, snapshot,
now) -> TriggerResult | None`. Aucune ne touche la base, aucune n'appelle un
LLM (invariant 3) — le Watcher detecte, il ne raisonne pas.

Deux principes structurants :

- **la cassure se juge en cloture** (TECH-011) : `PRICE_BREAKS_LEVEL` compare
  la cloture de la derniere bougie **cloturee**, jamais un prix courant qui
  pourrait revenir ;
- **une donnee absente ne declenche rien** : sans bougie, sans spread, sans
  calendrier macro, l'evaluateur rend `None` avec une raison. Il ne suppose
  jamais que « rien ne s'est produit » — cette distinction remonte au
  Watcher, qui journalise les conditions inevaluables.

Le `condition_payload` porte tout ce dont l'evaluateur a besoin : les bornes
d'une zone, un niveau, un timeframe. C'est ce qui permet au Watcher de ne
charger que le minimum (« fetch_minimum_required_data », PLAN section 91)
plutot que de recalculer une carte de zones a chaque tour.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import EventSeverity, EventType, Timeframe, WatchConditionType
from domain.models import Candle, Pair, Price, WatchCondition


class PairSnapshot(BaseModel):
    """Donnees minimales chargees par le Watcher pour une paire.

    Un champ `None` signifie **inconnu**, jamais « nul » : les evaluateurs le
    traitent comme une impossibilite d'evaluer, pas comme une absence de
    declencheur.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    pair: Pair
    #: Derniere bougie cloturee par timeframe surveille.
    last_closed: dict[Timeframe, Candle] = Field(default_factory=dict)
    #: Percentile d'ATR courant (0-1) sur le timeframe de reference.
    atr_percentile: Decimal | None = None
    #: Ecart bid/ask. `None` tant qu'aucune source n'est branchee (P6-004).
    spread: Decimal | None = None

    def close_of(self, timeframe: Timeframe) -> Price | None:
        candle = self.last_closed.get(timeframe)
        return candle.close if candle is not None else None

    @property
    def reference_price(self) -> Price | None:
        """Derniere cloture du timeframe le plus fin disponible."""
        if not self.last_closed:
            return None
        finest = min(self.last_closed, key=lambda tf: tf.duration)
        return self.last_closed[finest].close


class TriggerResult(BaseModel):
    """Declenchement d'une condition : de quoi construire un evenement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_type: EventType
    severity: EventSeverity = EventSeverity.INFO
    reason: str = Field(min_length=1)
    payload: dict[str, str] = Field(default_factory=dict)
    #: Instant du fait declencheur (cloture de bougie, expiration...).
    occurred_at: datetime


class Unevaluable(BaseModel):
    """La condition n'a pas pu etre evaluee : donnee manquante."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reason: str = Field(min_length=1)


Outcome = TriggerResult | Unevaluable | None


def _decimal(payload: dict[str, str | float | bool | None], key: str) -> Decimal | None:
    raw = payload.get(key)
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None


def _timeframe(payload: dict[str, str | float | bool | None], default: Timeframe) -> Timeframe:
    raw = payload.get("timeframe")
    if isinstance(raw, str):
        try:
            return Timeframe(raw)
        except ValueError:
            return default
    return default


def evaluate_price_in_zone(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Le prix est entre dans l'intervalle surveille (FONCTIONNEMENT section 13)."""
    lower = _decimal(condition.condition_payload, "lower")
    upper = _decimal(condition.condition_payload, "upper")
    if lower is None or upper is None:
        return Unevaluable(reason="bornes de zone absentes du condition_payload")
    timeframe = _timeframe(condition.condition_payload, Timeframe.H1)
    candle = snapshot.last_closed.get(timeframe)
    if candle is None:
        return Unevaluable(reason=f"aucune bougie {timeframe.value} cloturee")

    low, high = min(lower, upper), max(lower, upper)
    # La bougie a traverse la zone si son intervalle la recoupe : une meche
    # dans la zone est une entree, meme si la cloture en ressort.
    if candle.high.value < low or candle.low.value > high:
        return None
    return TriggerResult(
        event_type=EventType.PRICE_ZONE_ENTERED,
        reason=f"prix dans [{low}, {high}] sur {timeframe.value}",
        payload={"lower": str(low), "upper": str(high), "close": str(candle.close.value)},
        occurred_at=candle.close_time,
    )


def evaluate_price_breaks_level(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Cassure d'un niveau, jugee **en cloture** (TECH-011).

    Une meche qui traverse et revient est une reaction, pas une cassure : le
    document est explicite, et c'est la definition retenue par le Zone Engine.
    """
    level = _decimal(condition.condition_payload, "level")
    if level is None:
        return Unevaluable(reason="niveau absent du condition_payload")
    raw_direction = condition.condition_payload.get("direction")
    direction = str(raw_direction).upper() if raw_direction is not None else "ABOVE"
    if direction not in {"ABOVE", "BELOW"}:
        return Unevaluable(reason=f"direction de cassure invalide : {direction}")

    timeframe = _timeframe(condition.condition_payload, Timeframe.H1)
    candle = snapshot.last_closed.get(timeframe)
    if candle is None:
        return Unevaluable(reason=f"aucune bougie {timeframe.value} cloturee")

    close = candle.close.value
    broken = close > level if direction == "ABOVE" else close < level
    if not broken:
        return None
    return TriggerResult(
        event_type=EventType.ZONE_BROKEN,
        severity=EventSeverity.WARNING,
        reason=f"cloture {close} {direction} {level} sur {timeframe.value}",
        payload={"level": str(level), "direction": direction, "close": str(close)},
        occurred_at=candle.close_time,
    )


#: Type d'evenement emis par timeframe pour une cloture de bougie.
CANDLE_EVENTS: dict[Timeframe, EventType] = {
    Timeframe.H1: EventType.CANDLE_H1_CLOSED,
    Timeframe.H4: EventType.CANDLE_H4_CLOSED,
    Timeframe.D1: EventType.CANDLE_D1_CLOSED,
}


def evaluate_candle_close(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Une bougie du timeframe surveille a cloture depuis la derniere evaluation."""
    timeframe = _timeframe(condition.condition_payload, Timeframe.H1)
    event_type = CANDLE_EVENTS.get(timeframe)
    if event_type is None:
        return Unevaluable(reason=f"aucun evenement de cloture pour {timeframe.value}")
    candle = snapshot.last_closed.get(timeframe)
    if candle is None:
        return Unevaluable(reason=f"aucune bougie {timeframe.value} cloturee")

    # Le declenchement est borne par `last_evaluated_at` : sans cela, la
    # condition se redeclencherait a chaque tour sur la meme bougie.
    if condition.last_evaluated_at is not None and candle.close_time <= condition.last_evaluated_at:
        return None
    return TriggerResult(
        event_type=event_type,
        reason=f"cloture {timeframe.value} a {candle.close_time.isoformat()}",
        payload={"timeframe": timeframe.value, "close": str(candle.close.value)},
        occurred_at=candle.close_time,
    )


def evaluate_setup_expiry(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Le setup surveille a depasse sa date de peremption (RISK-025)."""
    if condition.expires_at is None:
        return Unevaluable(reason="condition sans expires_at")
    if now < condition.expires_at:
        return None
    return TriggerResult(
        event_type=EventType.SETUP_EXPIRED,
        severity=EventSeverity.WARNING,
        reason=f"setup expire depuis {condition.expires_at.isoformat()}",
        payload={"expired_at": condition.expires_at.isoformat()},
        occurred_at=condition.expires_at,
    )


def evaluate_volatility_threshold(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """La volatilite depasse le percentile surveille."""
    threshold = _decimal(condition.condition_payload, "max_percentile")
    if threshold is None:
        return Unevaluable(reason="max_percentile absent du condition_payload")
    if snapshot.atr_percentile is None:
        return Unevaluable(reason="percentile d'ATR indisponible")
    if snapshot.atr_percentile <= threshold:
        return None
    return TriggerResult(
        event_type=EventType.VOLATILITY_SPIKE,
        severity=EventSeverity.WARNING,
        reason=f"percentile ATR {snapshot.atr_percentile} > {threshold}",
        payload={"percentile": str(snapshot.atr_percentile), "threshold": str(threshold)},
        occurred_at=now,
    )


def evaluate_spread_threshold(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Le spread depasse la limite surveillee (RISK-016).

    Sans source de cotation (P6-004), la condition est **inevaluable** : le
    Watcher le journalise plutot que de conclure a un spread normal.
    """
    limit = _decimal(condition.condition_payload, "max_spread")
    if limit is None:
        return Unevaluable(reason="max_spread absent du condition_payload")
    if snapshot.spread is None:
        return Unevaluable(reason="aucune source de spread branchee (P6-004)")
    if snapshot.spread <= limit:
        return None
    return TriggerResult(
        event_type=EventType.SPREAD_ABNORMAL,
        severity=EventSeverity.WARNING,
        reason=f"spread {snapshot.spread} > {limit}",
        payload={"spread": str(snapshot.spread), "limit": str(limit)},
        occurred_at=now,
    )


def evaluate_macro_event(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Publication macro imminente.

    Aucune source macro n'est branchee (P6-005) : la condition reste
    inevaluable tant qu'un calendrier n'existe pas. Rendre `None` ferait
    croire qu'aucun evenement n'approche — exactement l'erreur que
    SYSTEM-007 interdit.
    """
    scheduled = condition.condition_payload.get("scheduled_at")
    if not isinstance(scheduled, str):
        return Unevaluable(reason="aucune source de calendrier macro branchee (P6-005)")
    try:
        moment = datetime.fromisoformat(scheduled)
    except ValueError:
        return Unevaluable(reason=f"scheduled_at invalide : {scheduled}")
    if moment.tzinfo is None:
        return Unevaluable(reason="scheduled_at doit etre timezone-aware")
    if now < moment:
        return None
    return TriggerResult(
        event_type=EventType.MACRO_RELEASE,
        severity=EventSeverity.WARNING,
        reason=f"publication macro a {moment.isoformat()}",
        payload={"scheduled_at": moment.isoformat()},
        occurred_at=moment,
    )


#: Un evaluateur par type de condition (PLAN section 90). Le dictionnaire est
#: exhaustif : un type sans evaluateur casse au demarrage du Watcher.
EVALUATORS = {
    WatchConditionType.PRICE_IN_ZONE: evaluate_price_in_zone,
    WatchConditionType.PRICE_BREAKS_LEVEL: evaluate_price_breaks_level,
    WatchConditionType.CANDLE_CLOSE: evaluate_candle_close,
    WatchConditionType.SETUP_EXPIRY: evaluate_setup_expiry,
    WatchConditionType.VOLATILITY_THRESHOLD: evaluate_volatility_threshold,
    WatchConditionType.SPREAD_THRESHOLD: evaluate_spread_threshold,
    WatchConditionType.MACRO_EVENT: evaluate_macro_event,
}


def evaluate(condition: WatchCondition, snapshot: PairSnapshot, now: datetime) -> Outcome:
    """Evalue une condition avec l'evaluateur de son type."""
    return EVALUATORS[condition.type](condition, snapshot, now)


__all__ = [
    "CANDLE_EVENTS",
    "EVALUATORS",
    "Outcome",
    "PairSnapshot",
    "TriggerResult",
    "Unevaluable",
    "evaluate",
]
