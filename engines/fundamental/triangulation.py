"""Triangulation des croix (plan section 6.11).

    Signal sur EUR/JPY -> verifier EUR/USD et USD/JPY
    Signal sur AUD/NZD -> verifier AUD/USD et NZD/USD

    « Une croix n'est jamais un marche independant : c'est un produit de deux
      jambes. »

Le controle est purement mecanique : une croix `BASE/QUOTE` monte quand la base
se renforce et/ou la cotation s'affaiblit. Chaque devise possede une jambe en
dollar, dont le sens attendu depend de la place du dollar dans la cotation
conventionnelle — EUR/USD mais USD/JPY. Comparer le sens attendu au sens
observe donne le verdict.

Le module ne devine jamais une jambe manquante : sans les deux directions
observees, le verdict est `UNKNOWN`, ce qui est une information (« le controle
n'a pas pu etre fait ») et non un feu vert.
"""

from domain.enums import Direction, NoTradeReason, TriangulationVerdict
from domain.models import Pair
from domain.models.fundamental import CrossTriangulation

#: Hierarchie de cotation du marche : la devise la plus a gauche est toujours
#: la base face a celles qui la suivent. C'est elle qui dit si la jambe en
#: dollar s'ecrit `XXX/USD` (EUR, GBP, AUD, NZD) ou `USD/XXX` (CAD, CHF, JPY).
#: Une devise absente de cette liste n'a pas de jambe deductible : on refuse de
#: choisir un sens de cotation a sa place.
_QUOTATION_RANK: tuple[str, ...] = ("EUR", "GBP", "AUD", "NZD", "USD", "CAD", "CHF", "JPY")

_USD = "USD"

#: Detail explicite d'un cas ou la triangulation n'a simplement pas d'objet.
NOT_APPLICABLE_DETAIL = "paire en dollar : la triangulation est sans objet"

#: Verdict selon le nombre de jambes qui confirment la croix. `MIXED` n'est pas
#: une demi-mesure : c'est le cas ou la croix ne bouge que parce qu'une seule
#: des deux devises travaille, et le savoir change la these.
_VERDICT_BY_CONFIRMED_LEGS: dict[int, TriangulationVerdict] = {
    0: TriangulationVerdict.INCOHERENT,
    1: TriangulationVerdict.MIXED,
    2: TriangulationVerdict.COHERENT,
}


def _usd_leg(currency: str) -> Pair | None:
    """Jambe en dollar d'une devise, dans le sens ou le marche la cote."""
    if currency == _USD or currency not in _QUOTATION_RANK:
        return None
    if _QUOTATION_RANK.index(currency) < _QUOTATION_RANK.index(_USD):
        return Pair.of(currency, _USD)
    return Pair.of(_USD, currency)


def legs_of(pair: Pair) -> tuple[Pair, Pair] | None:
    """Les deux jambes en dollar d'une croix, `None` si sans objet.

    `None` couvre deux cas distincts, tous deux documentes par `detail` dans
    `triangulate` : la paire contient deja le dollar (elle *est* une jambe), ou
    l'une de ses devises sort de la hierarchie de cotation connue.
    """
    if _USD in pair.currencies:
        return None
    leg_a = _usd_leg(pair.base)
    leg_b = _usd_leg(pair.quote)
    if leg_a is None or leg_b is None:
        return None
    return (leg_a, leg_b)


def _expected_from_legs(
    pair: Pair, cross_direction: Direction, leg_a: Pair, leg_b: Pair
) -> tuple[Direction, Direction]:
    """Sens attendu sur chaque jambe, une fois les jambes connues."""
    long_base = cross_direction is Direction.LONG
    base_up = long_base if leg_a.base == pair.base else not long_base
    quote_down = not long_base if leg_b.base == pair.quote else long_base
    return (
        Direction.LONG if base_up else Direction.SHORT,
        Direction.LONG if quote_down else Direction.SHORT,
    )


def expected_leg_directions(
    pair: Pair, cross_direction: Direction
) -> tuple[Direction, Direction] | None:
    """Sens attendu sur chaque jambe si la croix va dans `cross_direction`.

    Un LONG `BASE/QUOTE` est long BASE et short QUOTE. Sur la jambe de la base,
    « long BASE » s'ecrit LONG si la jambe est `BASE/USD` et SHORT si elle est
    `USD/BASE` ; sur la jambe de la cotation, « short QUOTE » s'ecrit SHORT si
    la jambe est `QUOTE/USD` et LONG si elle est `USD/QUOTE`.

    D'ou, pour un LONG EUR/JPY : LONG EUR/USD et LONG USD/JPY. Et pour un LONG
    AUD/NZD : LONG AUD/USD et SHORT NZD/USD.
    """
    legs = legs_of(pair)
    if legs is None:
        return None
    return _expected_from_legs(pair, cross_direction, legs[0], legs[1])


def triangulate(
    pair: Pair,
    cross_direction: Direction,
    leg_a_direction: Direction | None,
    leg_b_direction: Direction | None,
) -> CrossTriangulation:
    """Coherence d'une croix avec ses deux jambes.

    Verdicts : `COHERENT` (les deux jambes confirment), `MIXED` (une seule),
    `INCOHERENT` (aucune — « warning fort ou NO_TRADE ») et `UNKNOWN` des
    qu'une jambe manque ou que la triangulation ne s'applique pas.

    `MIXED` n'est pas une demi-mesure : c'est le cas ou la croix bouge parce
    qu'une seule devise travaille. Le dire permet a Hermes de savoir sur
    laquelle des deux repose reellement sa these.
    """
    legs = legs_of(pair)
    if legs is None:
        detail = (
            NOT_APPLICABLE_DETAIL
            if _USD in pair.currencies
            else f"devise hors hierarchie de cotation connue : {pair}"
        )
        return CrossTriangulation(pair=pair, verdict=TriangulationVerdict.UNKNOWN, detail=detail)

    leg_a, leg_b = legs
    expected_a, expected_b = _expected_from_legs(pair, cross_direction, leg_a, leg_b)

    if leg_a_direction is None or leg_b_direction is None:
        missing = [
            str(leg)
            for leg, direction in ((leg_a, leg_a_direction), (leg_b, leg_b_direction))
            if direction is None
        ]
        return CrossTriangulation(
            pair=pair,
            leg_a=leg_a,
            leg_b=leg_b,
            verdict=TriangulationVerdict.UNKNOWN,
            detail=f"jambe(s) sans direction observee : {', '.join(missing)}",
        )

    confirmed = (leg_a_direction is expected_a) + (leg_b_direction is expected_b)
    return CrossTriangulation(
        pair=pair,
        leg_a=leg_a,
        leg_b=leg_b,
        verdict=_VERDICT_BY_CONFIRMED_LEGS[confirmed],
        detail=(
            f"{pair} {cross_direction.value} attend "
            f"{leg_a} {expected_a.value} et {leg_b} {expected_b.value} ; "
            f"observe {leg_a} {leg_a_direction.value} et {leg_b} {leg_b_direction.value}"
        ),
    )


def triangulation_refusal(result: CrossTriangulation) -> NoTradeReason | None:
    """Code de refus journalise pour une croix incoherente (section 16.2).

    `MIXED` et `UNKNOWN` ne refusent pas : le premier est une these plus fragile
    a arbitrer par Hermes, le second un controle impossible a mener. Les
    transformer en refus mecanique reviendrait a interdire toute croix des
    qu'une jambe n'a pas ete mesuree.
    """
    return NoTradeReason.CROSS_INCOHERENT if result.is_blocking else None


__all__ = [
    "NOT_APPLICABLE_DETAIL",
    "expected_leg_directions",
    "legs_of",
    "triangulate",
    "triangulation_refusal",
]
