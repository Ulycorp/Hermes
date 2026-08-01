"""Dow Engine : classification de structure sur swings confirmes (PLAN §27).

Methode (strategie technique section 4) :

- chaque swing est etiquete par rapport au **precedent swing de meme nature** :
  HH/LH/EH pour les hauts, HL/LL/EL pour les bas (E = egalite) ;
- regime courant a partir des deux dernieres etiquettes (une par nature) :
    HH + HL -> BULLISH        LH + LL -> BEARISH
- mixte : si l'etat evalue **avant le dernier swing** etait directionnel,
  c'est une TRANSITION (structure en train de changer) ; sinon un RANGE ;
- moins de deux hauts ou moins de deux bas -> UNKNOWN ;
- break_of_structure : le dernier swing contredit frontalement le regime
  precedent (LL apres BULLISH, HH apres BEARISH). Un simple LH apres BULLISH
  est un affaiblissement, pas une rupture.
"""

from collections.abc import Sequence

from domain.enums import DowRegime, SwingKind
from domain.models import DowStructure, Swing
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("dow")


def _labels(swings: Sequence[Swing]) -> list[str | None]:
    """Etiquette de chaque swing vs le precedent de meme nature (None si premier)."""
    last_high: Swing | None = None
    last_low: Swing | None = None
    labels: list[str | None] = []
    for swing in swings:
        if swing.kind is SwingKind.HIGH:
            if last_high is None:
                labels.append(None)
            elif swing.price.value > last_high.price.value:
                labels.append("HH")
            elif swing.price.value < last_high.price.value:
                labels.append("LH")
            else:
                labels.append("EH")
            last_high = swing
        else:
            if last_low is None:
                labels.append(None)
            elif swing.price.value > last_low.price.value:
                labels.append("HL")
            elif swing.price.value < last_low.price.value:
                labels.append("LL")
            else:
                labels.append("EL")
            last_low = swing
    return labels


def _directional_state(swings: Sequence[Swing], labels: Sequence[str | None]) -> DowRegime | None:
    """BULLISH/BEARISH d'apres les dernieres etiquettes, None si mixte/inconnu."""
    latest_high_label: str | None = None
    latest_low_label: str | None = None
    for swing, label in zip(swings, labels, strict=True):
        if label is None:
            continue
        if swing.kind is SwingKind.HIGH:
            latest_high_label = label
        else:
            latest_low_label = label
    if latest_high_label is None or latest_low_label is None:
        return None
    if latest_high_label == "HH" and latest_low_label == "HL":
        return DowRegime.BULLISH
    if latest_high_label == "LH" and latest_low_label == "LL":
        return DowRegime.BEARISH
    return None


def analyse_dow(swings: Sequence[Swing], *, sequence_length: int = 12) -> DowStructure:
    """Structure Dow de la serie de swings confirmes, en ordre chronologique."""
    ordered = sorted(swings, key=lambda s: s.at)
    labels = _labels(ordered)

    highs = [s for s in ordered if s.kind is SwingKind.HIGH]
    lows = [s for s in ordered if s.kind is SwingKind.LOW]
    last_high = highs[-1] if highs else None
    last_low = lows[-1] if lows else None
    sequence = [label for label in labels if label is not None][-sequence_length:]

    if len(highs) < 2 or len(lows) < 2:
        return DowStructure(
            regime=DowRegime.UNKNOWN,
            last_high=last_high,
            last_low=last_low,
            sequence=sequence,
            break_of_structure=False,
            swing_count=len(ordered),
            algorithm_version=_VERSION,
        )

    current = _directional_state(ordered, labels)
    previous = _directional_state(ordered[:-1], labels[:-1])
    last_label = labels[-1]

    if current is not None:
        regime = current
    elif previous in {DowRegime.BULLISH, DowRegime.BEARISH}:
        regime = DowRegime.TRANSITION
    else:
        regime = DowRegime.RANGE

    break_of_structure = (previous is DowRegime.BULLISH and last_label == "LL") or (
        previous is DowRegime.BEARISH and last_label == "HH"
    )

    return DowStructure(
        regime=regime,
        last_high=last_high,
        last_low=last_low,
        sequence=sequence,
        break_of_structure=break_of_structure,
        swing_count=len(ordered),
        algorithm_version=_VERSION,
    )
