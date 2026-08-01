"""Scenarios de zones imposes par PLAN section 44.

    weekly resistance blocks daily target
    support flip after breakout
    multiple H1 zones inside one Daily zone
    broken zone

Deux contraintes gouvernent la construction de ces series :

1. **Longueur** : au moins ~30 bougies, sinon l'ATR14 n'est pas encore
   disponible et le Zone Engine refuse (a juste titre) de produire des zones.
2. **Extremes toujours distincts** : la detection de swings utilise des
   comparaisons strictes. Avec `open = close precedent` et une marge
   constante, la bougie de sommet et la suivante partagent le meme plus-haut
   et aucun swing n'est vu. Les marges sont donc **asymetriques** : une
   bougie haussiere depasse sa cloture, une bougie baissiere ne depasse son
   ouverture que d'un cheveu.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from domain.enums import Timeframe
from domain.models import Candle, Pair, Price
from tests.fixtures.candles import DEFAULT_PAIR, START

#: Marge de la meche du cote du mouvement.
_WIDE = Decimal("0.0006")
#: Marge de la meche du cote oppose : strictement plus petite, pour casser
#: les egalites d'extremes entre bougies consecutives.
_TIGHT = Decimal("0.0002")


def bars(
    specs: Sequence[tuple[str, str, str, str]],
    *,
    pair: Pair = DEFAULT_PAIR,
    timeframe: Timeframe = Timeframe.H1,
    start: datetime = START,
    source: str = "fixture",
) -> list[Candle]:
    """Serie explicite : chaque bougie est donnee par (open, high, low, close)."""
    candles: list[Candle] = []
    for index, (open_, high, low, close) in enumerate(specs):
        open_time = start + timeframe.duration * index
        candles.append(
            Candle(
                pair=pair,
                timeframe=timeframe,
                open_time=open_time,
                close_time=open_time + timeframe.duration,
                open=Price(Decimal(open_)),
                high=Price(Decimal(high)),
                low=Price(Decimal(low)),
                close=Price(Decimal(close)),
                source=source,
                is_closed=True,
            )
        )
    return candles


def path(
    targets: Sequence[Decimal],
    *,
    origin: Decimal,
    wide: Decimal = _WIDE,
    tight: Decimal = _TIGHT,
    pair: Pair = DEFAULT_PAIR,
    timeframe: Timeframe = Timeframe.H1,
    start: datetime = START,
) -> list[Candle]:
    """Serie continue passant par une suite de clotures.

    `open[i] = close[i-1]`. Marges asymetriques : la meche depasse la cloture
    de `wide` dans le sens du mouvement et l'ouverture de `tight` de l'autre
    cote.
    """
    specs: list[tuple[str, str, str, str]] = []
    previous = origin
    for target in targets:
        if target >= previous:
            high, low = target + wide, previous - tight
        else:
            high, low = previous + tight, target - wide
        specs.append((str(previous), str(high), str(low), str(target)))
        previous = target
    return bars(specs, pair=pair, timeframe=timeframe, start=start)


def _oscillating_targets(
    *,
    low: Decimal,
    high: Decimal,
    cycles: int,
    legs: int = 3,
    jitter: Decimal = Decimal("0.0001"),
) -> list[Decimal]:
    """Clotures d'un va-et-vient entre deux niveaux.

    Chaque cycle resserre legerement les extremes (`jitter`) : les sommets
    successifs sont ainsi strictement decroissants et les creux strictement
    croissants, ce qui produit de vrais swings tout en gardant une zone
    etroite.
    """
    targets: list[Decimal] = []
    for cycle in range(cycles):
        offset = jitter * cycle
        top = high - offset
        bottom = low + offset
        span = top - bottom
        targets += [bottom + span * Decimal(step) / Decimal(legs) for step in range(1, legs + 1)]
        targets += [top - span * Decimal(step) / Decimal(legs) for step in range(1, legs + 1)]
    return targets


def oscillation(
    *,
    low: Decimal,
    high: Decimal,
    cycles: int,
    legs: int = 3,
    wide: Decimal = _WIDE,
    tight: Decimal = _TIGHT,
    jitter: Decimal = Decimal("0.0001"),
    timeframe: Timeframe = Timeframe.H1,
    start: datetime = START,
    pair: Pair = DEFAULT_PAIR,
) -> list[Candle]:
    """Va-et-vient repete entre deux niveaux, sans egalite d'extremes."""
    targets = _oscillating_targets(low=low, high=high, cycles=cycles, legs=legs, jitter=jitter)
    return path(
        targets,
        origin=low,
        wide=wide,
        tight=tight,
        pair=pair,
        timeframe=timeframe,
        start=start,
    )


# ---------------------------------------------------------------------------
# Scenario 1 — weekly resistance blocks daily target
# ---------------------------------------------------------------------------


def weekly_resistance() -> list[Candle]:
    """Serie W1 butant a repetition sous 1.0852.

    Calibree pour produire une zone proche de la resistance Weekly
    1.0845-1.0860 de l'exemple de la strategie technique section 24 : un TP a
    1.0900 depuis une entree a 1.0800 devient irrealiste.
    """
    return oscillation(
        low=Decimal("1.0700"),
        high=Decimal("1.0852"),
        cycles=7,
        wide=Decimal("0.0015"),
        tight=Decimal("0.0005"),
        jitter=Decimal("0.0004"),
        timeframe=Timeframe.W1,
    )


def daily_uptrend_below_resistance() -> list[Candle]:
    """Serie D1 evoluant sous la resistance Weekly."""
    return oscillation(
        low=Decimal("1.0720"),
        high=Decimal("1.0810"),
        cycles=7,
        wide=Decimal("0.0010"),
        tight=Decimal("0.0003"),
        jitter=Decimal("0.0003"),
        timeframe=Timeframe.D1,
    )


# ---------------------------------------------------------------------------
# Scenario 2 — support flip after breakout
# ---------------------------------------------------------------------------


def support_flip_after_breakout() -> list[Candle]:
    """Resistance 1.1000 testee, cassee en cloture, puis retestee en support.

    Statut attendu : FLIPPED (strategie technique section 14.3 —
    « resistance cassee -> retour sur l'ancienne resistance -> la zone tient
    comme support »).
    """
    targets: list[Decimal] = []
    # 1) Six rejets sous 1.1000, sommets strictement decroissants.
    for cycle in range(6):
        top = Decimal("1.0998") - Decimal("0.0002") * cycle
        bottom = Decimal("1.0930") + Decimal("0.0002") * cycle
        targets += [top, bottom, (top + bottom) / 2]
    # 2) Cassure franche en cloture, puis eloignement.
    targets += [Decimal("1.1060"), Decimal("1.1110")]
    # 3) Retest par le haut : la zone tient, le prix repart.
    targets += [
        Decimal("1.1005"),  # touche la zone
        Decimal("1.1070"),  # defendue depuis le haut
        Decimal("1.1130"),
        Decimal("1.1180"),
    ]
    return path(targets, origin=Decimal("1.0930"))


# ---------------------------------------------------------------------------
# Scenario 3 — broken zone
# ---------------------------------------------------------------------------


def broken_zone() -> list[Candle]:
    """Support 1.0800 respecte plusieurs fois, puis casse sans retour.

    Statut attendu : BROKEN — et la zone ne doit plus compter comme obstacle
    (PLAN section 42).
    """
    targets: list[Decimal] = []
    for cycle in range(6):
        bottom = Decimal("1.0802") + Decimal("0.0002") * cycle
        top = Decimal("1.0880") - Decimal("0.0002") * cycle
        targets += [bottom, top, (top + bottom) / 2]
    # Cassure vers le bas puis eloignement continu : aucun retest.
    targets += [
        Decimal("1.0730"),
        Decimal("1.0680"),
        Decimal("1.0620"),
        Decimal("1.0560"),
    ]
    return path(targets, origin=Decimal("1.0880"))


# ---------------------------------------------------------------------------
# Scenario 4 — multiple H1 zones inside one Daily zone
# ---------------------------------------------------------------------------


def nested_h1_zones() -> list[Candle]:
    """Serie H1 visitant trois paliers distincts autour de 1.0950.

    Les trois paliers (1.0930, 1.0950, 1.0970) sont assez espaces pour rester
    trois zones H1 distinctes apres clustering, mais assez proches pour tenir
    dans une seule zone Daily — c'est le scenario « multiple H1 zones inside
    one Daily zone ».
    """
    targets: list[Decimal] = []
    for level in (Decimal("1.0930"), Decimal("1.0950"), Decimal("1.0970")):
        for cycle in range(5):
            offset = Decimal("0.00004") * cycle
            targets += [
                level + Decimal("0.0004") - offset,
                level - Decimal("0.0004") + offset,
                level,
            ]
    return path(
        targets,
        origin=Decimal("1.0930"),
        wide=Decimal("0.0003"),
        tight=Decimal("0.0001"),
        timeframe=Timeframe.H1,
    )


def daily_range_containing_h1() -> list[Candle]:
    """Serie D1 reagissant a repetition autour de 1.0950.

    L'ATR Daily etant nettement superieur a l'ATR H1, la zone Daily produite
    est large et englobe les trois zones H1 de `nested_h1_zones`.
    """
    return oscillation(
        low=Decimal("1.0800"),
        high=Decimal("1.0950"),
        cycles=7,
        wide=Decimal("0.0016"),
        tight=Decimal("0.0005"),
        jitter=Decimal("0.0004"),
        timeframe=Timeframe.D1,
    )
