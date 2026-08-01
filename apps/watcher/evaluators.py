"""Evaluateurs de conditions de surveillance (PLAN sections 90-91, plan 13.2).

Quatorze types de conditions, quatorze fonctions **pures** : `(condition,
snapshot, now) -> TriggerResult | Unevaluable | None`. Aucune ne touche la
base, aucune n'appelle un LLM (invariant 3) — le Watcher detecte, il ne
raisonne pas.

Trois principes structurants :

- **la cassure se juge en cloture** (TECH-011) : `PRICE_BREAKS_LEVEL`,
  `ASIA_RANGE_BREAK` et `SESSION_EXTREME_BREAK` comparent la cloture de la
  derniere bougie **cloturee**, jamais un prix courant qui pourrait revenir.
  Une touche et une chasse de liquidite, elles, sont des faits de meche : la
  touche se lit sur l'amplitude, la chasse sur une meche au-dela **suivie
  d'une cloture revenue en deca** — c'est le retour qui fait le sweep ;
- **une donnee absente ne declenche rien** : sans bougie, sans spread, sans
  calendrier macro, l'evaluateur rend `Unevaluable` avec une raison. Il ne
  suppose jamais que « rien ne s'est produit » — cette distinction remonte au
  Watcher, qui journalise les conditions inevaluables ;
- **un declenchement nomme ce qui a change** : `changed_fields` alimente le
  reveil cible de la section 13.5, pour qu'Hermes recoive un fait circonscrit
  et non un tick brut.

Le `condition_payload` porte tout ce dont l'evaluateur a besoin : les bornes
d'une zone, un niveau, un timeframe. C'est ce qui permet au Watcher de ne
charger que le minimum (« fetch_minimum_required_data », PLAN section 91)
plutot que de recalculer une carte de zones a chaque tour.
"""

import hashlib
from collections.abc import Collection
from datetime import datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    EventSeverity,
    EventType,
    IntradayLevelType,
    PostNewsState,
    Timeframe,
    WatchConditionType,
)
from domain.models import Candle, Pair, Price, WatchCondition

#: Timeframe par defaut des conditions intraday. M15 est le timeframe
#: d'execution (section 8.3) : il porte les niveaux de la journee sans
#: emettre d'evenement de cloture, contrairement a H1/H4/D1.
INTRADAY_TIMEFRAME = Timeframe.M15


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

    @property
    def snapshot_id(self) -> str:
        """Identifiant du marche observe, transmis au reveil (section 13.5).

        Aucune table d'instantanes de marche n'existe : l'identifiant est
        donc **adressable par contenu**. Memes bougies cloturees, meme
        identifiant — deux reveils declenches sur le meme etat de marche sont
        reconnaissables comme tels, et un reveil se rejoue a l'identique.
        """
        parts = [str(self.pair)]
        for timeframe in sorted(self.last_closed, key=lambda item: item.value):
            candle = self.last_closed[timeframe]
            parts.append(f"{timeframe.value}@{candle.close_time.isoformat()}={candle.close.value}")
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


class TriggerResult(BaseModel):
    """Declenchement d'une condition : de quoi construire un evenement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_type: EventType
    severity: EventSeverity = EventSeverity.INFO
    reason: str = Field(min_length=1)
    payload: dict[str, str] = Field(default_factory=dict)
    #: Ce que le declenchement a fait bouger, pour le reveil cible de la
    #: section 13.5 : Hermes recoit un fait nomme, pas un tick brut.
    changed_fields: tuple[str, ...] = ()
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


def _tolerance(payload: dict[str, str | float | bool | None], key: str) -> Decimal:
    """Marge de reglage, nulle par defaut.

    Une marge absente n'est pas une donnee manquante : c'est la definition
    stricte du niveau, sans amortisseur. Elle ne se devine donc pas, elle
    vaut zero.
    """
    value = _decimal(payload, key)
    return value if value is not None else Decimal(0)


def _side(
    payload: dict[str, str | float | bool | None], key: str, allowed: Collection[str]
) -> str | None:
    """Cote surveille, normalise. `None` si absent ou hors vocabulaire."""
    raw = payload.get(key)
    if not isinstance(raw, str):
        return None
    value = raw.upper()
    return value if value in allowed else None


def _closed(
    condition: WatchCondition, snapshot: PairSnapshot, *, default: Timeframe
) -> tuple[Timeframe, Candle] | Unevaluable:
    """Derniere bougie cloturee du timeframe surveille, ou l'impossibilite."""
    timeframe = _timeframe(condition.condition_payload, default)
    candle = snapshot.last_closed.get(timeframe)
    if candle is None:
        return Unevaluable(reason=f"aucune bougie {timeframe.value} cloturee")
    return (timeframe, candle)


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


def evaluate_asia_range_break(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Cassure du range asiatique, jugee **en cloture** (TECH-011, section 9.7).

    Le range doit etre finalise. Avant 08h00 ses bords grandissent encore, et
    « casser » un bord mobile n'a aucun sens : un range non finalise est donc
    inevaluable, jamais intact. C'est la meme exigence que le detecteur de
    setup, qui refuse de travailler sur un `SessionRange` non final.
    """
    high = _decimal(condition.condition_payload, "high")
    low = _decimal(condition.condition_payload, "low")
    if high is None or low is None:
        return Unevaluable(reason="bornes du range asiatique absentes du condition_payload")
    if condition.condition_payload.get("finalized") is not True:
        return Unevaluable(reason="range asiatique non finalise : bords encore mobiles")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    buffer = _tolerance(condition.condition_payload, "buffer")
    close = candle.close.value
    if close > high + buffer:
        side = "ABOVE"
    elif close < low - buffer:
        side = "BELOW"
    else:
        return None
    return TriggerResult(
        event_type=EventType.ASIA_RANGE_BROKEN,
        severity=EventSeverity.WARNING,
        reason=f"cloture {close} hors du range [{low}, {high}] sur {timeframe.value}",
        payload={"high": str(high), "low": str(low), "side": side, "close": str(close)},
        changed_fields=("asia_range_status", "close"),
        occurred_at=candle.close_time,
    )


def evaluate_asia_range_reclaim(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Retour du prix dans le range asiatique apres une cassure (section 9.8).

    Un reclaim n'existe qu'apres une cassure : sans `broken_side`, la
    condition est inevaluable — dire « pas de reclaim » reviendrait a affirmer
    qu'aucune cassure n'a eu lieu, ce que l'evaluateur ne sait pas.
    """
    high = _decimal(condition.condition_payload, "high")
    low = _decimal(condition.condition_payload, "low")
    if high is None or low is None:
        return Unevaluable(reason="bornes du range asiatique absentes du condition_payload")
    broken_side = _side(condition.condition_payload, "broken_side", ("ABOVE", "BELOW"))
    if broken_side is None:
        return Unevaluable(reason="broken_side absent ou invalide : aucune cassure de reference")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    close = candle.close.value
    if not low <= close <= high:
        return None
    return TriggerResult(
        event_type=EventType.ASIA_RANGE_RECLAIMED,
        severity=EventSeverity.WARNING,
        reason=f"cloture {close} de retour dans [{low}, {high}] sur {timeframe.value}",
        payload={
            "high": str(high),
            "low": str(low),
            "broken_side": broken_side,
            "close": str(close),
        },
        changed_fields=("asia_range_status", "close"),
        occurred_at=candle.close_time,
    )


#: Evenement emis par cote balaye (Asia High ou Asia Low).
SWEEP_EVENTS: dict[str, EventType] = {
    "HIGH": EventType.ASIA_HIGH_SWEPT,
    "LOW": EventType.ASIA_LOW_SWEPT,
}


def evaluate_liquidity_sweep(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Chasse de liquidite sur l'extreme asiatique (section 9.8).

    La meche depasse l'extreme, va chercher les stops qui y dorment, et la
    **cloture revient en deca**. C'est ce retour qui distingue la chasse de la
    cassure, et c'est pourquoi la cloture reste le juge (TECH-011) meme si le
    fait declencheur est une meche.

    La penetration est bornee des deux cotes quand le plan le precise : trop
    faible, l'extreme n'a pas ete reellement depasse ; trop forte, le marche
    est parti et traiter cela en sweep reviendrait a se placer contre lui.
    """
    level = _decimal(condition.condition_payload, "level")
    if level is None:
        return Unevaluable(reason="niveau absent du condition_payload")
    side = _side(condition.condition_payload, "side", SWEEP_EVENTS)
    if side is None:
        return Unevaluable(reason="side absent ou invalide : HIGH ou LOW attendu")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    minimum = _tolerance(condition.condition_payload, "min_penetration")
    maximum = _decimal(condition.condition_payload, "max_penetration")
    close = candle.close.value
    if side == "HIGH":
        penetration = candle.high.value - level
        extreme = candle.high.value
        returned = close <= level
    else:
        penetration = level - candle.low.value
        extreme = candle.low.value
        returned = close >= level

    if penetration < minimum or not returned:
        return None
    if maximum is not None and penetration > maximum:
        # Au-dela de la borne haute, ce n'est plus une chasse : c'est une
        # cassure, et `ASIA_RANGE_BREAK` est la condition qui la surveille.
        return None
    return TriggerResult(
        event_type=SWEEP_EVENTS[side],
        severity=EventSeverity.WARNING,
        reason=f"meche a {extreme} au-dela de {level}, cloture {close} sur {timeframe.value}",
        payload={
            "level": str(level),
            "side": side,
            "swept_extreme": str(extreme),
            "penetration": str(penetration),
            "close": str(close),
        },
        changed_fields=("swept_extreme", "close"),
        occurred_at=candle.close_time,
    )


#: Evenement emis par type de niveau touche. Le dictionnaire est **etroit**
#: par choix : un type de niveau sans evenement au catalogue rend la condition
#: inevaluable au lieu de produire un evenement approchant.
LEVEL_TOUCH_EVENTS: dict[IntradayLevelType, EventType] = {
    IntradayLevelType.PDH: EventType.PDH_TOUCHED,
    IntradayLevelType.PDL: EventType.PDL_TOUCHED,
}


def _touched(candle: Candle, level: Decimal, tolerance: Decimal) -> bool:
    """Le niveau est-il dans l'amplitude de la bougie ?

    Une touche est un fait de meche : le prix a atteint le niveau, qu'il y
    ait cloture ou non. La regle de cloture (TECH-011) concerne les cassures,
    pas les touches — la confondre ici ferait rater tous les rejets nets, qui
    sont precisement le signal recherche.
    """
    return candle.low.value - tolerance <= level <= candle.high.value + tolerance


def evaluate_intraday_level_touch(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Touche d'un niveau de la carte intraday : PDH ou PDL (section 9.2)."""
    level = _decimal(condition.condition_payload, "level")
    if level is None:
        return Unevaluable(reason="niveau absent du condition_payload")
    raw_type = condition.condition_payload.get("level_type")
    if not isinstance(raw_type, str):
        return Unevaluable(reason="level_type absent du condition_payload")
    try:
        level_type = IntradayLevelType(raw_type)
    except ValueError:
        return Unevaluable(reason=f"level_type inconnu : {raw_type}")
    event_type = LEVEL_TOUCH_EVENTS.get(level_type)
    if event_type is None:
        return Unevaluable(reason=f"aucun evenement de touche pour {level_type.value}")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    if not _touched(candle, level, _tolerance(condition.condition_payload, "tolerance")):
        return None
    return TriggerResult(
        event_type=event_type,
        reason=f"{level_type.value} a {level} touche sur {timeframe.value}",
        payload={
            "level": str(level),
            "level_type": level_type.value,
            "close": str(candle.close.value),
        },
        changed_fields=("level_touched", "close"),
        occurred_at=candle.close_time,
    )


def evaluate_session_vwap_touch(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Touche du VWAP de session (section 9.6).

    Le VWAP se deplace a chaque bougie : sa valeur courante vient du plan, et
    son absence est un `VWAP_UNAVAILABLE`, pas un VWAP a zero. Le VWAP ne
    declenche jamais seul — l'evenement dit ou est le prix, pas quoi en faire.
    """
    vwap = _decimal(condition.condition_payload, "vwap")
    if vwap is None:
        return Unevaluable(reason="VWAP de session indisponible (VWAP_UNAVAILABLE)")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    if not _touched(candle, vwap, _tolerance(condition.condition_payload, "tolerance")):
        return None
    return TriggerResult(
        event_type=EventType.SESSION_VWAP_TOUCHED,
        reason=f"VWAP de session {vwap} touche sur {timeframe.value}",
        payload={"vwap": str(vwap), "close": str(candle.close.value)},
        changed_fields=("session_vwap", "close"),
        occurred_at=candle.close_time,
    )


#: Etats post-news ou un retest a un sens. Avant `WAIT_TECHNICAL_RETEST`, le
#: plan n'est pas revise : signaler un retest reviendrait a proposer le spike.
RETEST_READY_STATES: frozenset[PostNewsState] = frozenset(
    {PostNewsState.WAIT_TECHNICAL_RETEST, PostNewsState.READY}
)


def evaluate_post_news_retest(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Retest d'un niveau post-news (sections 10.4 et 10.6).

    L'etat de la machine post-news est une condition d'existence : « Hermes ne
    trade jamais le spike », et un retest signale pendant l'observation serait
    exactement cela. Un etat absent est donc inevaluable — le supposer atteint
    serait inventer l'autorisation la plus dangereuse du systeme.

    Dans un etat anterieur au retest, l'evaluateur rend `None` : le niveau a
    peut-etre ete touche, mais le fait surveille — un retest exploitable — ne
    s'est pas produit.
    """
    level = _decimal(condition.condition_payload, "level")
    if level is None:
        return Unevaluable(reason="niveau post-news absent du condition_payload")
    raw_state = condition.condition_payload.get("post_news_state")
    if not isinstance(raw_state, str):
        return Unevaluable(reason="post_news_state absent : machine post-news inconnue")
    try:
        state = PostNewsState(raw_state)
    except ValueError:
        return Unevaluable(reason=f"post_news_state inconnu : {raw_state}")
    if state not in RETEST_READY_STATES:
        return None

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    if not _touched(candle, level, _tolerance(condition.condition_payload, "tolerance")):
        return None
    return TriggerResult(
        event_type=EventType.POST_NEWS_LEVEL_RETESTED,
        severity=EventSeverity.WARNING,
        reason=f"niveau post-news {level} retest sur {timeframe.value}",
        payload={
            "level": str(level),
            "post_news_state": state.value,
            "close": str(candle.close.value),
        },
        changed_fields=("post_news_level", "close"),
        occurred_at=candle.close_time,
    )


#: Evenement emis par extreme de session casse.
SESSION_BREAK_EVENTS: dict[str, EventType] = {
    "HIGH": EventType.SESSION_HIGH_BROKEN,
    "LOW": EventType.SESSION_LOW_BROKEN,
}


def evaluate_session_extreme_break(
    condition: WatchCondition, snapshot: PairSnapshot, now: datetime
) -> Outcome:
    """Cassure du high ou du low de session, **en cloture** (section 9.4).

    Meme definition que partout ailleurs : une meche qui traverse et revient
    est une reaction, pas une cassure (TECH-011).
    """
    level = _decimal(condition.condition_payload, "level")
    if level is None:
        return Unevaluable(reason="niveau absent du condition_payload")
    side = _side(condition.condition_payload, "side", SESSION_BREAK_EVENTS)
    if side is None:
        return Unevaluable(reason="side absent ou invalide : HIGH ou LOW attendu")

    closed = _closed(condition, snapshot, default=INTRADAY_TIMEFRAME)
    if isinstance(closed, Unevaluable):
        return closed
    timeframe, candle = closed

    buffer = _tolerance(condition.condition_payload, "buffer")
    close = candle.close.value
    broken = close > level + buffer if side == "HIGH" else close < level - buffer
    if not broken:
        return None
    return TriggerResult(
        event_type=SESSION_BREAK_EVENTS[side],
        severity=EventSeverity.WARNING,
        reason=f"cloture {close} au-dela du {side} de session {level} sur {timeframe.value}",
        payload={"level": str(level), "side": side, "close": str(close)},
        changed_fields=("session_extreme", "close"),
        occurred_at=candle.close_time,
    )


#: Un evaluateur par type de condition (PLAN section 90, plan section 13.2).
#: Le dictionnaire est exhaustif : un type sans evaluateur casse au demarrage
#: du Watcher.
EVALUATORS = {
    WatchConditionType.PRICE_IN_ZONE: evaluate_price_in_zone,
    WatchConditionType.PRICE_BREAKS_LEVEL: evaluate_price_breaks_level,
    WatchConditionType.CANDLE_CLOSE: evaluate_candle_close,
    WatchConditionType.SETUP_EXPIRY: evaluate_setup_expiry,
    WatchConditionType.VOLATILITY_THRESHOLD: evaluate_volatility_threshold,
    WatchConditionType.SPREAD_THRESHOLD: evaluate_spread_threshold,
    WatchConditionType.MACRO_EVENT: evaluate_macro_event,
    WatchConditionType.ASIA_RANGE_BREAK: evaluate_asia_range_break,
    WatchConditionType.ASIA_RANGE_RECLAIM: evaluate_asia_range_reclaim,
    WatchConditionType.LIQUIDITY_SWEEP: evaluate_liquidity_sweep,
    WatchConditionType.INTRADAY_LEVEL_TOUCH: evaluate_intraday_level_touch,
    WatchConditionType.SESSION_VWAP_TOUCH: evaluate_session_vwap_touch,
    WatchConditionType.POST_NEWS_RETEST: evaluate_post_news_retest,
    WatchConditionType.SESSION_EXTREME_BREAK: evaluate_session_extreme_break,
}


def evaluate(condition: WatchCondition, snapshot: PairSnapshot, now: datetime) -> Outcome:
    """Evalue une condition avec l'evaluateur de son type."""
    return EVALUATORS[condition.type](condition, snapshot, now)


__all__ = [
    "CANDLE_EVENTS",
    "EVALUATORS",
    "INTRADAY_TIMEFRAME",
    "LEVEL_TOUCH_EVENTS",
    "RETEST_READY_STATES",
    "SESSION_BREAK_EVENTS",
    "SWEEP_EVENTS",
    "Outcome",
    "PairSnapshot",
    "TriggerResult",
    "Unevaluable",
    "evaluate",
    "evaluate_asia_range_break",
    "evaluate_asia_range_reclaim",
    "evaluate_intraday_level_touch",
    "evaluate_liquidity_sweep",
    "evaluate_post_news_retest",
    "evaluate_session_extreme_break",
    "evaluate_session_vwap_touch",
]
