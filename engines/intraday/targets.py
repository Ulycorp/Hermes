"""Choix et faisabilite de la cible intraday (plan section 9.12).

La cible vise le **prochain obstacle reel** — niveau intraday, poche de
liquidite, zone structurelle — et non un multiple de R decide a l'avance :
un TP place derriere la premiere grosse zone opposee est un TP qui ne sera
pas touche (strategie technique section 18).

Deux durees sont confrontees, et c'est tout l'objet du module :

    time_to_flat               temps restant avant la fermeture obligatoire
    estimated_time_to_target   temps qu'il faudrait pour aller la-bas

Si la seconde depasse la premiere, la cible est ramenee a ce qui est
atteignable, ou le verdict est `NO_TRADE`. Ce qui n'est **jamais** fait :
rapprocher le stop pour que le R/R tienne. Le R/R minimal de 1,5 vient de
`sheet.md` section 58 et se mesure sur l'invalidation reelle ; le sauver en
degradant le stop reviendrait a mentir sur le risque pris.

Le module ne decide pas d'un trade : `NO_TRADE` dit ici « pas de cible
tenable », pas « pas d'opportunite ». Hermes arbitre, le Risk Engine oppose
son veto et recalcule son propre R/R (PLAN section 51).
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from domain.enums import Direction, NoTradeReason
from domain.models import ObstacleReport, Pair, Price
from domain.models.intraday import (
    IntradayLevel,
    IntradayTargetEvaluation,
    LiquidityPool,
    TargetVerdict,
)
from engines.calendar import TradingCalendarService
from engines.intraday.config import IntradayEngineConfig
from engines.risk.config import MIN_REWARD_RISK_RATIO
from engines.technical import reward_risk_ratio

_SECONDS_PER_HOUR = Decimal(3600)


def _is_ahead(price: Decimal, *, entry: Decimal, direction: Direction) -> bool:
    return price > entry if direction is Direction.LONG else price < entry


def _with_buffer(price: Decimal, *, direction: Direction, buffer: Decimal) -> Decimal:
    """Cible ramenee juste avant l'obstacle : viser le prix exact revient a
    esperer qu'il soit traverse."""
    return price - buffer if direction is Direction.LONG else price + buffer


def candidate_targets(
    *,
    direction: Direction,
    entry: Price,
    levels: Sequence[IntradayLevel] = (),
    pools: Sequence[LiquidityPool] = (),
    obstacles: ObstacleReport | None = None,
    atr_value: Decimal | None,
    config: IntradayEngineConfig,
) -> tuple[Price, ...]:
    """Cibles possibles devant l'entree, de la plus proche a la plus lointaine.

    Sans ATR, la marge devant l'obstacle est nulle : la cible tombe alors
    exactement sur le niveau. C'est degrade et signale par l'appelant, jamais
    remplace par une marge inventee.
    """
    usable_atr = atr_value is not None and atr_value > 0
    buffer = config.target_buffer_atr * atr_value if usable_atr and atr_value else Decimal(0)
    raw: set[Decimal] = set()
    raw.update(level.price.value for level in levels)
    raw.update(pool.price.value for pool in pools)
    if obstacles is not None:
        raw.update(obstacle.zone.lower_bound.value for obstacle in obstacles.obstacles)
        raw.update(obstacle.zone.upper_bound.value for obstacle in obstacles.obstacles)

    entry_value = entry.value
    kept = {
        _with_buffer(price, direction=direction, buffer=buffer)
        for price in raw
        if _is_ahead(price, entry=entry_value, direction=direction)
    }
    # La marge peut ramener une cible derriere l'entree : elle disparait alors,
    # plutot que de devenir une cible a l'envers.
    ahead = sorted(
        (
            price
            for price in kept
            if price > 0 and _is_ahead(price, entry=entry_value, direction=direction)
        ),
        reverse=direction is Direction.SHORT,
    )
    return tuple(Price(price) for price in ahead)


def _safe_rr(entry: Price, stop: Price, target: Price) -> Decimal | None:
    try:
        return reward_risk_ratio(entry.value, stop.value, target.value)
    except ValueError:
        return None


def _travel_seconds(
    distance: Decimal, *, atr_value: Decimal | None, config: IntradayEngineConfig
) -> int | None:
    """Duree estimee pour parcourir `distance`, ou None si non estimable.

    L'hypothese est volontairement conservatrice : le prix ne progresse pas
    d'un ATR par heure en ligne droite, `progress_atr_per_hour_ratio` en
    represente la fraction directionnelle. Valeur posee, a calibrer.
    """
    if atr_value is None or atr_value <= 0:
        return None
    speed = atr_value * config.progress_atr_per_hour_ratio
    if speed <= 0:
        return None
    return int((distance / speed * _SECONDS_PER_HOUR).to_integral_value(rounding=ROUND_CEILING))


def _reachable_distance(
    *, seconds: int, atr_value: Decimal | None, config: IntradayEngineConfig
) -> Decimal | None:
    if atr_value is None or atr_value <= 0:
        return None
    return atr_value * config.progress_atr_per_hour_ratio * Decimal(seconds) / _SECONDS_PER_HOUR


def evaluate_target(
    *,
    pair: Pair,
    direction: Direction,
    entry: Price,
    stop: Price,
    at: datetime,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    levels: Sequence[IntradayLevel] = (),
    pools: Sequence[LiquidityPool] = (),
    obstacles: ObstacleReport | None = None,
    requested_target: Price | None = None,
    atr_value: Decimal | None = None,
) -> IntradayTargetEvaluation:
    """Retient une cible tenable avant le flat, ou refuse (section 9.12).

    Args:
        requested_target: cible proposee. Absente, la plus proche des cibles
            candidates est retenue. Presente, elle est plafonnee par le
            premier obstacle de `obstacles` : une zone entre l'entree et
            l'objectif est un fait, pas une opinion (strategie technique §6).
        obstacles: rapport du Zone Engine. Son `suggested_target` est une
            geometrie, jamais un verdict.
        atr_value: ATR de reference. Absent, aucune duree n'est estimee et
            l'atteignabilite n'est **pas** affirmee.
    """
    warnings: list[str] = []

    flat = calendar.flat_deadline(calendar.trading_day_id(at))
    time_to_flat = max(0, int((flat - at).total_seconds()))

    candidates = candidate_targets(
        direction=direction,
        entry=entry,
        levels=levels,
        pools=pools,
        obstacles=obstacles,
        atr_value=atr_value,
        config=config,
    )
    if atr_value is None or atr_value <= 0:
        warnings.append("ATR_UNAVAILABLE : marge devant l'obstacle nulle, duree non estimee")

    def refuse(reason: NoTradeReason) -> IntradayTargetEvaluation:
        return IntradayTargetEvaluation(
            pair=pair,
            direction=direction,
            entry=entry,
            stop=stop,
            requested_target=requested_target,
            target=None,
            reward_risk=None,
            time_to_flat_seconds=time_to_flat,
            estimated_time_to_target_seconds=None,
            verdict="NO_TRADE",
            reasons=(reason,),
            warnings=tuple(warnings),
            evaluated_at=at,
        )

    if time_to_flat < config.min_seconds_before_flat:
        return refuse(NoTradeReason.TIME_TO_FLAT_INSUFFICIENT)

    target = requested_target
    verdict: TargetVerdict = "TARGET_OK"
    if target is None:
        if not candidates:
            warnings.append("NO_TARGET_CANDIDATE : aucun niveau devant l'entree")
            return refuse(NoTradeReason.NO_EDGE)
        # Le prochain niveau devant l'entree n'est pas une cible degradee :
        # c'est la cible naturelle du document (section 9.12).
        target = candidates[0]

    if obstacles is not None and obstacles.suggested_target is not None:
        capped = obstacles.suggested_target
        blocks = (
            capped.value < target.value
            if direction is Direction.LONG
            else capped.value > target.value
        )
        if blocks:
            target = capped
            verdict = "TARGET_ADJUSTED"
            warnings.append("TARGET_CAPPED_BY_ZONE : zone structurelle entre l'entree et la cible")

    if not _is_ahead(target.value, entry=entry.value, direction=direction):
        warnings.append("TARGET_BEHIND_ENTRY : la cible retenue n'est plus devant l'entree")
        return refuse(NoTradeReason.NO_EDGE)

    estimated = _travel_seconds(abs(target.value - entry.value), atr_value=atr_value, config=config)
    if estimated is not None and estimated > time_to_flat:
        reach = _reachable_distance(seconds=time_to_flat, atr_value=atr_value, config=config)
        shorter = (
            [
                candidate
                for candidate in candidates
                if reach is not None and abs(candidate.value - entry.value) <= reach
            ]
            if reach is not None
            else []
        )
        if not shorter:
            warnings.append("TARGET_UNREACHABLE : aucune cible atteignable avant le flat")
            return refuse(NoTradeReason.TIME_TO_FLAT_INSUFFICIENT)
        target = shorter[-1]
        verdict = "TARGET_ADJUSTED"
        estimated = _travel_seconds(
            abs(target.value - entry.value), atr_value=atr_value, config=config
        )
    elif estimated is None:
        warnings.append("TIME_TO_TARGET_UNKNOWN : atteignabilite avant le flat non demontree")

    reward_risk = _safe_rr(entry, stop, target)
    if reward_risk is None:
        warnings.append("RR_UNCOMPUTABLE : stop et cible n'encadrent pas l'entree")
        return refuse(NoTradeReason.NO_EDGE)
    if reward_risk < MIN_REWARD_RISK_RATIO:
        # Le stop n'est jamais rapproche pour sauver le ratio : c'est
        # l'invalidation qui commande, pas la mesure.
        warnings.append(f"RR_BELOW_MINIMUM : {reward_risk} < {MIN_REWARD_RISK_RATIO}")
        return refuse(NoTradeReason.RR_TOO_LOW)

    return IntradayTargetEvaluation(
        pair=pair,
        direction=direction,
        entry=entry,
        stop=stop,
        requested_target=requested_target,
        target=target,
        reward_risk=reward_risk,
        time_to_flat_seconds=time_to_flat,
        estimated_time_to_target_seconds=estimated,
        verdict=verdict,
        reasons=(),
        warnings=tuple(warnings),
        evaluated_at=at,
    )


__all__ = [
    "candidate_targets",
    "evaluate_target",
]
