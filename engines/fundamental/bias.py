"""Biais de fond et veto (plan section 6.3).

    trade aligne          -> aucun frein
    trade oppose + SOFT   -> risque de base plafonne a 0,5 %
    trade oppose + HARD   -> NO_TRADE

Une seule chose compte ici, et elle est repetee par les deux documents
metier : **le biais de fond ne declenche jamais un trade**. Aucune fonction de
ce module ne rend une direction d'entree, une taille ou un feu vert. Elles ne
savent que freiner. C'est ce qui empeche un biais hebdomadaire — donc lent, et
souvent en retard — de devenir une source de signaux intraday.

Le biais s'applique par **devise**, la direction se decide par **paire** : un
LONG EUR/JPY est long EUR et short JPY, et se heurte donc au biais baissier de
l'EUR comme au biais haussier du JPY. `evaluate_pair_veto` agrege les deux
jambes en retenant le plus severe.
"""

from collections.abc import Mapping
from decimal import Decimal

from domain.enums import Direction, FundamentalBias, NoTradeReason, VetoStrength
from domain.models import Pair
from domain.models.fundamental import BackgroundBias, BackgroundVetoAssessment
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

#: Severite croissante. Le veto agrege d'une paire est le maximum au sens de
#: cet ordre : un frein SOFT sur une jambe ne compense jamais un HARD sur
#: l'autre.
_VETO_RANK: dict[VetoStrength, int] = {
    VetoStrength.NONE: 0,
    VetoStrength.SOFT: 1,
    VetoStrength.HARD: 2,
}


def strength_rank(strength: VetoStrength) -> int:
    """Rang de severite d'un veto, pour comparer deux jambes."""
    return _VETO_RANK[strength]


def currency_direction(pair: Pair, direction: Direction, currency: str) -> Direction | None:
    """Sens de l'exposition sur une devise de la paire, `None` si absente.

    Un LONG EUR/USD achete l'EUR et vend l'USD ; un SHORT fait l'inverse.
    C'est la traduction dont le veto a besoin : le biais parle de devises, la
    decision parle de paires.
    """
    normalised = currency.upper()
    if normalised == pair.base:
        return direction
    if normalised == pair.quote:
        return direction.opposite
    return None


def is_opposed(bias: BackgroundBias, direction: Direction) -> bool:
    """Le trade va-t-il contre le biais de fond de cette devise ?

    `direction` est l'exposition **sur la devise du biais**, pas sur la paire :
    la conversion est le role de `currency_direction`.
    """
    if bias.direction is FundamentalBias.BULLISH:
        return direction is Direction.SHORT
    if bias.direction is FundamentalBias.BEARISH:
        return direction is Direction.LONG
    return False


def evaluate_veto(bias: BackgroundBias, direction: Direction) -> VetoStrength:
    """Veto oppose par un biais de fond a une exposition (section 6.3).

    Aligne — ou biais neutre — : `NONE`. Oppose : la force declaree du biais,
    `SOFT` (plafonnement a 0,5 % par le Risk Engine) ou `HARD` (NO_TRADE).

    Le biais aligne ne rend jamais mieux que `NONE` : il n'existe pas de
    « bonus » de biais. Un biais ne peut que freiner.
    """
    return bias.veto if is_opposed(bias, direction) else VetoStrength.NONE


def evaluate_pair_veto(
    pair: Pair,
    direction: Direction,
    biases: Mapping[str, BackgroundBias],
) -> BackgroundVetoAssessment:
    """Veto agrege des deux devises d'une paire.

    Une devise sans biais connu n'est pas comptee comme alignee : elle est
    listee dans `missing_currencies`. Le veto n'est qu'un frein, donc son
    absence n'interdit rien — mais Hermes doit lire que la question n'a pas ete
    posee, plutot que de croire qu'elle a recu une reponse rassurante.
    """
    by_currency: dict[str, VetoStrength] = {}
    missing: list[str] = []
    rationale: list[str] = []

    for currency in pair.currencies:
        bias = biases.get(currency)
        if bias is None:
            missing.append(currency)
            rationale.append(f"{currency}: aucun biais de fond connu (non evalue)")
            continue
        exposure = currency_direction(pair, direction, currency)
        if exposure is None:  # pragma: no cover - devise issue de la paire elle-meme
            continue
        strength = evaluate_veto(bias, exposure)
        by_currency[currency] = strength
        if strength is VetoStrength.NONE:
            rationale.append(f"{currency}: {exposure.value} compatible avec {bias.direction.value}")
        else:
            rationale.append(
                f"{currency}: {exposure.value} contre un biais {bias.direction.value} "
                f"-> veto {strength.value}"
            )

    strongest = max(by_currency.values(), key=strength_rank, default=VetoStrength.NONE)
    return BackgroundVetoAssessment(
        pair=pair,
        direction=direction,
        strength=strongest,
        by_currency=by_currency,
        missing_currencies=tuple(missing),
        rationale=tuple(rationale),
    )


def risk_cap_pct(
    strength: VetoStrength,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> Decimal | None:
    """Plafond de risque demande au Risk Engine, en pourcentage de l'equity.

    `SOFT` -> 0,5 %, la valeur du document. `NONE` et `HARD` rendent `None`,
    mais pour deux raisons opposees : le premier n'impose aucun plafond, le
    second ne laisse aucun trade a dimensionner — `veto_refusal` est la
    fonction a lire dans ce cas. Rendre 0 pour `HARD` aurait invente un
    quatrieme niveau de risque, que sheet.md section 58 n'autorise pas.

    Le moteur fondamental **demande** ce plafond ; c'est le Risk Engine qui
    l'applique, et lui seul (invariant 2).
    """
    return config.soft_veto_risk_cap_pct if strength is VetoStrength.SOFT else None


def veto_refusal(strength: VetoStrength) -> NoTradeReason | None:
    """Code de refus journalise si le veto bloque (section 16.2).

    Seul `HARD` bloque. `SOFT` n'est pas un refus : c'est un plafonnement, et
    il appartient au Risk Engine — le journaliser comme NO_TRADE fausserait les
    statistiques de refus.
    """
    return NoTradeReason.BACKGROUND_VETO if strength is VetoStrength.HARD else None


__all__ = [
    "currency_direction",
    "evaluate_pair_veto",
    "evaluate_veto",
    "is_opposed",
    "risk_cap_pct",
    "strength_rank",
    "veto_refusal",
]
