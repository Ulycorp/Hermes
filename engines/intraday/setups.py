"""Les quatre setups intraday (plan sections 9.7 a 9.10).

Ils **s'ajoutent** aux setups existants, ils ne les remplacent pas (critere de
fin de la section 9.13).

Convention commune, valable pour les quatre detecteurs :

- une condition **violee** annule le setup : la fonction rend `None` ;
- une condition **non evaluable** faute de donnee ne devient jamais une
  condition satisfaite. Elle produit un avertissement nomme dans
  `warnings` et n'apparait pas dans `confirmations`. C'est l'invariant
  central du projet : une source absente ne se remplace pas par une valeur
  plausible ;
- un candidat n'est **pas** un ordre. Il ne porte ni taille, ni verdict. Le
  R/R expose est informatif, le Risk Engine recalcule le sien, verifie de
  nouveau le spread, le blackout et les plafonds, et garde son veto absolu.

Les quatre detecteurs sont des fonctions pures : aucune horloge murale,
aucune base, aucun LLM. L'instant d'observation est toujours `at`, et la
barriere anti look-ahead vient de `prepare_series` via `series.prepared`.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from domain.enums import Direction, IntradaySetupType
from domain.models import Candle, Pair, Price, SessionRange
from domain.models.intraday import IntradayLevel, IntradaySetupCandidate, LiquidityPool
from engines.calendar import ScheduledEvent, TradingCalendarService
from engines.intraday.config import IntradayEngineConfig
from engines.intraday.series import is_within_window, prepared, slice_between
from engines.intraday.stops import stop_for
from engines.risk.config import MIN_REWARD_RISK_RATIO
from engines.technical import price_extension_ratio, reward_risk_ratio


def _clock_allows(
    pair: Pair,
    at: datetime,
    *,
    calendar: TradingCalendarService,
    events: Sequence[ScheduledEvent],
    config: IntradayEngineConfig,
) -> bool:
    """Fenetre de la paire, blackout et temps restant avant le flat.

    Le blackout est un hard gate : « meme si le setup est parfait ». Un
    candidat produit pendant un blackout serait une invitation a trader le
    spike, ce que le document interdit sans exception (section 10.1).
    """
    verdict = calendar.evaluate_entry_time(
        pair,
        at,
        events=events,
        min_seconds_before_flat=config.min_seconds_before_flat,
    )
    return verdict.allowed


def _driver_alignment(
    direction: Direction,
    driver_direction: Direction | None,
    *,
    confirmations: list[str],
    warnings: list[str],
) -> bool:
    """Compatibilite avec le driver du jour. Faux seulement si oppose.

    Un driver inconnu n'est pas un driver contraire : le setup survit avec un
    avertissement, et c'est Hermes qui tranche. Un driver oppose, lui, annule
    le setup — « le fondamental donne la direction » (hierarchie du document).
    """
    if driver_direction is None:
        warnings.append("DRIVER_DIRECTION_UNKNOWN : alignement au driver non verifie")
        return True
    if driver_direction is not direction:
        return False
    confirmations.append("DRIVER_ALIGNED")
    return True


def _spread_acceptable(
    spread: Decimal | None,
    max_spread: Decimal | None,
    *,
    confirmations: list[str],
    warnings: list[str],
) -> bool:
    if spread is None or max_spread is None:
        warnings.append("SPREAD_UNAVAILABLE : condition de spread non verifiee")
        return True
    if spread > max_spread:
        return False
    confirmations.append("SPREAD_OK")
    return True


def _recent(series: Sequence[Candle], *, config: IntradayEngineConfig) -> tuple[Candle, ...]:
    """Fenetre de travail bornee en cout, pas en semantique."""
    return tuple(series[-config.max_setup_lookback_bars :])


def _confirmation_after(
    series: Sequence[Candle],
    index: int,
    *,
    direction: Direction,
    reference: Decimal,
    bars: int,
    config: IntradayEngineConfig,
) -> int | None:
    """Indice de la derniere des `bars` cloturees au-dela de `reference`.

    Toutes doivent tenir : une seule bougie qui repasse derriere la reference
    detruit la confirmation, elle ne la reporte pas.

    La confirmation doit en plus etre **fraiche** : un signal confirme il y a
    plusieurs heures porte un prix d'entree qui n'existe plus, donc un stop et
    un R/R faux. Passe `max_signal_age_bars`, il n'y a plus de candidat.
    """
    window = series[index + 1 : index + 1 + bars]
    if len(window) < bars:
        return None
    for candle in window:
        beyond = (
            candle.close.value > reference
            if direction is Direction.LONG
            else candle.close.value < reference
        )
        if not beyond:
            return None
    last = index + bars
    if last < len(series) - config.max_signal_age_bars:
        return None
    return last


def _build_candidate(
    *,
    pair: Pair,
    setup_type: IntradaySetupType,
    direction: Direction,
    entry: Price,
    invalidation: Price,
    atr_value: Decimal,
    pools: Sequence[LiquidityPool],
    config: IntradayEngineConfig,
    at: datetime,
    confirmations: list[str],
    warnings: list[str],
    quality_inputs: dict[str, str],
    target: Price | None,
) -> IntradaySetupCandidate | None:
    """Assemble le candidat : stop derriere l'invalidation, puis R/R.

    Rend `None` si la geometrie est degeneree (invalidation du mauvais cote
    de l'entree) ou si le R/R tombe sous le minimum de `sheet.md` §58. Le
    stop n'est jamais rapproche pour sauver le ratio.
    """
    wrong_side = (
        invalidation.value >= entry.value
        if direction is Direction.LONG
        else invalidation.value <= entry.value
    )
    if wrong_side:
        return None

    stop = stop_for(
        invalidation=invalidation,
        direction=direction,
        atr=atr_value,
        pools=pools,
        config=config,
    )
    suggested = target
    if target is None:
        warnings.append("TARGET_NOT_EVALUATED : R/R non verifie a la detection")
    else:
        try:
            ratio = reward_risk_ratio(entry.value, stop.value, target.value)
        except ValueError:
            warnings.append("RR_UNCOMPUTABLE : stop et cible n'encadrent pas l'entree")
            suggested = None
        else:
            if ratio < MIN_REWARD_RISK_RATIO:
                return None
            confirmations.append("RR_ABOVE_MINIMUM")
            quality_inputs["reward_risk"] = str(ratio)

    quality_inputs["risk_distance"] = str(abs(entry.value - stop.value))
    quality_inputs["atr"] = str(atr_value)
    return IntradaySetupCandidate(
        pair=pair,
        setup_type=setup_type,
        direction=direction,
        entry=entry,
        stop=stop,
        suggested_target=suggested,
        confirmations=tuple(confirmations),
        warnings=tuple(warnings),
        quality_inputs=quality_inputs,
        detected_at=at,
    )


def _check_range_size(
    session_range: SessionRange,
    *,
    config: IntradayEngineConfig,
    confirmations: list[str],
    warnings: list[str],
) -> bool:
    """Taille du range asiatique, en ATR (section 9.3)."""
    size_atr = session_range.range_size_atr
    if size_atr is None:
        warnings.append("RANGE_SIZE_ATR_UNAVAILABLE : taille de range non normalisee")
        return True
    if not config.min_range_size_atr <= size_atr <= config.max_range_size_atr:
        return False
    confirmations.append("RANGE_SIZE_OK")
    return True


def detect_asia_range_breakout_retest(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    at: datetime,
    asia: SessionRange,
    atr_value: Decimal,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    driver_direction: Direction | None = None,
    events: Sequence[ScheduledEvent] = (),
    spread: Decimal | None = None,
    max_spread: Decimal | None = None,
    target: Price | None = None,
    pools: Sequence[LiquidityPool] = (),
) -> IntradaySetupCandidate | None:
    """Setup 1 : cassure du range asiatique puis retest (section 9.7).

    Les neuf conditions du document, dans l'ordre : cassure confirmee du
    range, cloture hors range, direction compatible avec le driver, retest du
    bord, maintien du niveau, spread acceptable, pas de blackout,
    confirmation sur la bougie suivante, R/R >= 1,5.

    Le range doit etre **finalise** (08h00 depasse) : un bord encore en
    construction n'est pas un bord, et la « cassure » d'un range qui grandit
    encore n'a aucun sens. Fenetre du setup : 09h00-11h00 Paris.
    """
    if atr_value <= 0 or not asia.is_final:
        return None
    trading_date = calendar.trading_day_id(at)
    if not is_within_window(at, trading_date, config.breakout_window, calendar=calendar):
        return None
    if not _clock_allows(pair, at, calendar=calendar, events=events, config=config):
        return None

    confirmations: list[str] = ["ASIA_RANGE_FINALIZED"]
    warnings: list[str] = []
    if not _check_range_size(asia, config=config, confirmations=confirmations, warnings=warnings):
        return None

    series = _recent(
        slice_between(prepared(candles, pair=pair, as_of=at), start=asia.ends_at, end=at),
        config=config,
    )
    if len(series) < 3:
        return None

    buffer = config.breakout_close_buffer_atr * atr_value
    tolerance = config.retest_tolerance_atr * atr_value
    high = asia.high.value
    low = asia.low.value

    breakout_index: int | None = None
    direction: Direction | None = None
    for index, candle in enumerate(series):
        if candle.close.value > high + buffer:
            breakout_index, direction = index, Direction.LONG
            break
        if candle.close.value < low - buffer:
            breakout_index, direction = index, Direction.SHORT
            break
    if breakout_index is None or direction is None:
        return None
    confirmations.append("BREAKOUT_CLOSED_OUTSIDE_RANGE")

    if not _driver_alignment(
        direction, driver_direction, confirmations=confirmations, warnings=warnings
    ):
        return None
    if not _spread_acceptable(spread, max_spread, confirmations=confirmations, warnings=warnings):
        return None

    edge = high if direction is Direction.LONG else low
    retest_index: int | None = None
    for index in range(breakout_index + 1, len(series)):
        candle = series[index]
        approached = (
            candle.low.value <= edge + tolerance
            if direction is Direction.LONG
            else candle.high.value >= edge - tolerance
        )
        # Maintien du niveau : la cloture doit rester du bon cote du bord.
        # Une cloture qui repasse dans le range invalide la cassure.
        held = (
            candle.close.value >= edge
            if direction is Direction.LONG
            else candle.close.value <= edge
        )
        if approached and held:
            retest_index = index
            break
        if not held:
            return None
    if retest_index is None:
        return None
    confirmations.extend(["EDGE_RETESTED", "LEVEL_HELD"])

    retest = series[retest_index]
    reference = retest.high.value if direction is Direction.LONG else retest.low.value
    confirmed = _confirmation_after(
        series,
        retest_index,
        direction=direction,
        reference=reference,
        bars=config.retest_confirmation_bars,
        config=config,
    )
    if confirmed is None:
        return None
    confirmation = series[confirmed]
    confirmations.append("CONFIRMATION_CANDLE")

    invalidation = Price(
        min(retest.low.value, edge) if direction is Direction.LONG else max(retest.high.value, edge)
    )
    return _build_candidate(
        pair=pair,
        setup_type=IntradaySetupType.ASIA_RANGE_BREAKOUT_RETEST,
        direction=direction,
        entry=confirmation.close,
        invalidation=invalidation,
        atr_value=atr_value,
        pools=pools,
        config=config,
        at=at,
        confirmations=confirmations,
        warnings=warnings,
        quality_inputs={
            "asia_range_size": str(asia.range_size),
            "asia_range_size_atr": "" if asia.range_size_atr is None else str(asia.range_size_atr),
            "breakout_edge": str(edge),
        },
        target=target,
    )


def detect_sweep_reclaim(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    at: datetime,
    asia: SessionRange,
    atr_value: Decimal,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    pools: Sequence[LiquidityPool] = (),
    driver_direction: Direction | None = None,
    events: Sequence[ScheduledEvent] = (),
    spread: Decimal | None = None,
    max_spread: Decimal | None = None,
    target: Price | None = None,
) -> IntradaySetupCandidate | None:
    """Setup 2 : chasse de liquidite puis reprise (section 9.8).

    Le prix depasse l'Asia High ou l'Asia Low, va chercher les stops qui y
    dorment, puis **cloture de retour dans le range**. La direction du trade
    est celle du retour, pas celle de la meche : c'est tout l'interet du
    setup.

    La penetration est bornee des deux cotes : trop faible, l'extreme n'a pas
    reellement ete depasse ; trop forte, ce n'est plus une chasse mais une
    cassure, et la traiter comme un sweep reviendrait a se placer contre un
    mouvement en cours.

    Le stop se place **au-dela de la liquidite chassee**, jamais devant : un
    stop pose sous l'extreme du sweep est un stop offert au prochain balayage.
    """
    if atr_value <= 0 or not asia.is_final:
        return None
    if not _clock_allows(pair, at, calendar=calendar, events=events, config=config):
        return None

    confirmations: list[str] = ["ASIA_RANGE_FINALIZED"]
    warnings: list[str] = []
    series = _recent(
        slice_between(prepared(candles, pair=pair, as_of=at), start=asia.ends_at, end=at),
        config=config,
    )
    if len(series) < 2:
        return None

    minimum = config.sweep_min_penetration_atr * atr_value
    maximum = config.sweep_max_penetration_atr * atr_value
    high = asia.high.value
    low = asia.low.value

    sweep_index: int | None = None
    direction: Direction | None = None
    swept: Decimal | None = None
    for index, candle in enumerate(series):
        above = candle.high.value - high
        below = low - candle.low.value
        if minimum <= above <= maximum and candle.close.value <= high:
            sweep_index, direction, swept = index, Direction.SHORT, candle.high.value
            break
        if minimum <= below <= maximum and candle.close.value >= low:
            sweep_index, direction, swept = index, Direction.LONG, candle.low.value
            break
    if sweep_index is None or direction is None or swept is None:
        return None
    confirmations.append("LIQUIDITY_SWEPT")

    if not _hunted_pool(
        pools,
        level=high if direction is Direction.SHORT else low,
        atr_value=atr_value,
        config=config,
        confirmations=confirmations,
        warnings=warnings,
    ):
        return None

    if not _driver_alignment(
        direction, driver_direction, confirmations=confirmations, warnings=warnings
    ):
        return None
    if not _spread_acceptable(spread, max_spread, confirmations=confirmations, warnings=warnings):
        return None

    reclaimed = _confirmation_after(
        series,
        sweep_index,
        direction=direction,
        reference=high if direction is Direction.SHORT else low,
        bars=config.reclaim_confirmation_bars,
        config=config,
    )
    if reclaimed is None:
        return None
    reclaim = series[reclaimed]
    confirmations.append("RECLAIM_CONFIRMED")

    return _build_candidate(
        pair=pair,
        setup_type=IntradaySetupType.SWEEP_RECLAIM,
        direction=direction,
        entry=reclaim.close,
        invalidation=Price(swept),
        atr_value=atr_value,
        pools=pools,
        config=config,
        at=at,
        confirmations=confirmations,
        warnings=warnings,
        quality_inputs={
            "swept_extreme": str(swept),
            "penetration": str(abs(swept - (high if direction is Direction.SHORT else low))),
        },
        target=target,
    )


def _hunted_pool(
    pools: Sequence[LiquidityPool],
    *,
    level: Decimal,
    atr_value: Decimal,
    config: IntradayEngineConfig,
    confirmations: list[str],
    warnings: list[str],
) -> bool:
    """La liquidite chassee correspond-elle a une poche connue ?

    Aucune poche fournie signifie « non evaluable » : avertissement, pas
    validation. Des poches fournies mais aucune a portee signifie « le sweep
    n'a chasse aucun stop identifie » : la condition 2 est violee.
    """
    if not pools:
        warnings.append("LIQUIDITY_POOL_UNKNOWN : chasse de liquidite non verifiee")
        return True
    reach = config.liquidity_pool_tolerance_atr * atr_value
    if any(abs(pool.price.value - level) <= reach for pool in pools):
        confirmations.append("LIQUIDITY_POOL_HUNTED")
        return True
    return False


def detect_intraday_level_pullback(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    at: datetime,
    levels: Sequence[IntradayLevel],
    direction: Direction,
    atr_value: Decimal,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    driver_direction: Direction | None = None,
    events: Sequence[ScheduledEvent] = (),
    spread: Decimal | None = None,
    max_spread: Decimal | None = None,
    target: Price | None = None,
    pools: Sequence[LiquidityPool] = (),
) -> IntradaySetupCandidate | None:
    """Setup 3 : pullback sur un niveau de la carte (section 9.9).

    Niveaux acceptes : PDH, PDL, zone H4, VWAP, bord du range, niveau
    post-news. Un niveau **casse** est exclu : il a change de camp, et le
    retester dans son ancien role reviendrait a trader un souvenir.

    Le VWAP figure comme point d'appui parmi d'autres. Il ne declenche jamais
    seul : ce qui declenche est la reaction du prix sur le niveau, confirmee
    en cloture.
    """
    if atr_value <= 0:
        return None
    if not _clock_allows(pair, at, calendar=calendar, events=events, config=config):
        return None

    series = _recent(prepared(candles, pair=pair, as_of=at), config=config)
    if not series:
        return None
    last = series[-1]

    confirmations: list[str] = []
    warnings: list[str] = []
    if not _driver_alignment(
        direction, driver_direction, confirmations=confirmations, warnings=warnings
    ):
        return None
    if not _spread_acceptable(spread, max_spread, confirmations=confirmations, warnings=warnings):
        return None

    # Reaction en cloture : une bougie qui touche le niveau et cloture contre
    # le sens du trade n'est pas un appui, c'est un debut de cassure.
    reacted = last.is_bullish if direction is Direction.LONG else last.is_bearish
    if not reacted:
        return None

    tolerance = config.pullback_tolerance_atr * atr_value
    allowed = set(config.pullback_level_types)
    touched = [
        level
        for level in levels
        if level.type in allowed
        and not level.is_broken
        and _level_supports(level, last, direction=direction, tolerance=tolerance)
    ]
    if not touched:
        return None
    level = (
        max(touched, key=lambda item: item.price.value)
        if direction is Direction.LONG
        else min(touched, key=lambda item: item.price.value)
    )
    confirmations.extend(["LEVEL_PULLBACK", "CLOSE_REACTION"])

    invalidation = Price(
        min(last.low.value, level.price.value)
        if direction is Direction.LONG
        else max(last.high.value, level.price.value)
    )
    return _build_candidate(
        pair=pair,
        setup_type=IntradaySetupType.INTRADAY_LEVEL_PULLBACK,
        direction=direction,
        entry=last.close,
        invalidation=invalidation,
        atr_value=atr_value,
        pools=pools,
        config=config,
        at=at,
        confirmations=confirmations,
        warnings=warnings,
        quality_inputs={
            "level_type": level.type.value,
            "level_price": str(level.price.value),
            "level_score": "" if level.score is None else str(level.score),
        },
        target=target,
    )


def _level_supports(
    level: IntradayLevel, candle: Candle, *, direction: Direction, tolerance: Decimal
) -> bool:
    """Le niveau a-t-il servi d'appui a cette bougie, dans ce sens ?"""
    if direction is Direction.LONG:
        return (
            candle.low.value <= level.price.value + tolerance
            and candle.close.value > level.price.value
        )
    return (
        candle.high.value >= level.price.value - tolerance
        and candle.close.value < level.price.value
    )


def detect_asia_continuation(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    at: datetime,
    asia: SessionRange,
    atr_value: Decimal,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    driver_direction: Direction | None = None,
    events: Sequence[ScheduledEvent] = (),
    spread: Decimal | None = None,
    max_spread: Decimal | None = None,
    target: Price | None = None,
    pools: Sequence[LiquidityPool] = (),
) -> IntradaySetupCandidate | None:
    """Setup 4 : continuation du mouvement asiatique (section 9.10).

    Cinq conditions : mouvement asiatique propre, driver aligne, pas
    d'extension excessive, pullback disponible, fenetre europeenne
    compatible.

    « Propre » se mesure : le corps de la session doit representer une
    fraction suffisante de son amplitude. Une session qui fait l'aller-retour
    n'a rien continue, elle a bruite — et suivre son sens net serait suivre
    un artefact d'arrondi.

    Le refus d'entrer en extension est ce qui distingue une continuation d'une
    poursuite : entrer apres deux ATR de mouvement place le stop trop loin et
    la cible dans le vide.
    """
    if atr_value <= 0 or not asia.is_final:
        return None
    trading_date = calendar.trading_day_id(at)
    if not is_within_window(at, trading_date, config.continuation_window, calendar=calendar):
        return None
    if not _clock_allows(pair, at, calendar=calendar, events=events, config=config):
        return None

    full = prepared(candles, pair=pair, as_of=at)
    night = slice_between(full, start=asia.starts_at, end=asia.ends_at)
    if not night or asia.range_size <= 0:
        return None

    move = night[-1].close.value - night[0].open.value
    if move == 0:
        return None
    direction = Direction.LONG if move > 0 else Direction.SHORT

    confirmations: list[str] = []
    warnings: list[str] = []
    if abs(move) / asia.range_size < config.continuation_min_body_ratio:
        return None
    confirmations.append("CLEAN_ASIA_MOVE")
    if not _check_range_size(asia, config=config, confirmations=confirmations, warnings=warnings):
        return None
    if not _driver_alignment(
        direction, driver_direction, confirmations=confirmations, warnings=warnings
    ):
        return None
    if not _spread_acceptable(spread, max_spread, confirmations=confirmations, warnings=warnings):
        return None

    series = _recent(slice_between(full, start=asia.ends_at, end=at), config=config)
    if len(series) < 2:
        return None
    pullback = _pullback_after(series, direction=direction, atr_value=atr_value, config=config)
    if pullback is None:
        return None
    invalidation, resumption = pullback
    confirmations.extend(["PULLBACK_AVAILABLE", "MOVE_RESUMED"])

    origin = asia.low.value if direction is Direction.LONG else asia.high.value
    extension = abs(price_extension_ratio(resumption.close.value, origin, atr_value))
    if extension > config.max_extension_atr:
        return None
    confirmations.append("EXTENSION_ACCEPTABLE")

    return _build_candidate(
        pair=pair,
        setup_type=IntradaySetupType.ASIA_CONTINUATION,
        direction=direction,
        entry=resumption.close,
        invalidation=invalidation,
        atr_value=atr_value,
        pools=pools,
        config=config,
        at=at,
        confirmations=confirmations,
        warnings=warnings,
        quality_inputs={
            "asia_move": str(move),
            "asia_body_ratio": str(abs(move) / asia.range_size),
            "extension_atr": str(extension),
        },
        target=target,
    )


def _pullback_after(
    series: Sequence[Candle],
    *,
    direction: Direction,
    atr_value: Decimal,
    config: IntradayEngineConfig,
) -> tuple[Price, Candle] | None:
    """Repli suffisant puis reprise : rend (invalidation, bougie de reprise).

    La reprise est la **derniere bougie cloturee** : le setup se declenche
    maintenant ou pas du tout. Chercher une reprise trois bougies en arriere
    produirait un prix d'entree qui n'existe plus.

    L'invalidation est l'extreme du repli, pas le bord du range : c'est lui
    que le marche doit respecter pour que la continuation tienne encore.
    """
    if len(series) < 3:
        return None
    depth = config.continuation_min_pullback_atr * atr_value
    resumption = series[-1]
    body = series[:-1]

    if direction is Direction.LONG:
        peak_index = max(range(len(body)), key=lambda i: body[i].high.value)
        tail = body[peak_index + 1 :]
        if not tail:
            return None
        extreme = min(tail, key=lambda candle: candle.low.value)
        if body[peak_index].high.value - extreme.low.value < depth:
            return None
        if resumption.close.value <= extreme.high.value:
            return None
        return (extreme.low, resumption)

    trough_index = min(range(len(body)), key=lambda i: body[i].low.value)
    tail = body[trough_index + 1 :]
    if not tail:
        return None
    extreme = max(tail, key=lambda candle: candle.high.value)
    if extreme.high.value - body[trough_index].low.value < depth:
        return None
    if resumption.close.value >= extreme.low.value:
        return None
    return (extreme.high, resumption)


__all__ = [
    "detect_asia_continuation",
    "detect_asia_range_breakout_retest",
    "detect_intraday_level_pullback",
    "detect_sweep_reclaim",
]
