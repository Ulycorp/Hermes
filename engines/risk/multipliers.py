"""Risque final : crans, plafonds et multiplicateurs (plan §11.3 a §11.6).

Chaine imposee par le document, appliquee dans cet ordre :

    base (0,5 / 0,75 / 1,0)
      -> cran du vendredi        (§11.4)
      -> plafond de session      (§11.3)
      -> plafond du biais de fond (§11.5)
      -> multiplicateur du regulateur (§11.6)

L'ordre n'est pas indifferent : le cran du vendredi s'applique au **palier de
base**, pas au resultat, sinon un vendredi en session asiatique reduirait
deux fois la meme contrainte. Les plafonds viennent ensuite parce qu'un
plafond ne doit jamais remonter un niveau deja abaisse.

Ou s'arrete « aucun palier intermediaire »
==========================================

Les trois paliers 0,5 / 0,75 / 1,0 de sheet §7 sont ceux du **risque de
base** : ils bornent ce que le classifieur a le droit de proposer. Le risque
**final** en est un derive, et il conserve sa valeur mathematique exacte :

    0,75 % x 0,5 = 0,375 %      0,5 % x 0,5 = 0,25 %      1 % x 0,5 = 0,5 %

Aucun arrondi n'est applique ici. Arrondir le pourcentage reviendrait a
arrondir deux fois : la seule quantification legitime est celle de la
**taille de position**, faite par `calculate_position_size` aux contraintes
du broker (`instrument.unit_step`, toujours vers le bas). Quantifier aussi le
pourcentage ferait perdre la tracabilite entre ce que le regulateur a decide
et ce qui a ete reellement risque.

L'ensemble des valeurs atteignables reste fini et enumerable —
`RiskEngineConfig.achievable_final_risk_levels` le derive des paliers de base
et des coefficients du regulateur — ce qui preserve l'esprit de RISK-003
(« aucun pourcentage arbitraire ») sans imposer d'echelle.

Les trois paliers de **base** restent geles par `_enforce_hard_gates` : ce
module ne les touche pas, il ne fait que descendre a partir d'eux.
"""

from decimal import Decimal
from typing import Final

from domain.enums import RegulatorState, TradingSession, VetoStrength
from engines.risk.config import (
    REGULATOR_MULTIPLIERS,
    TRADE_RISK_DEFAULT_PCT,
    TRADE_RISK_MAX_PCT,
    TRADE_RISK_MIN_PCT,
    RiskEngineConfig,
)

#: Echelle des paliers de base, dans l'ordre croissant (sheet §7).
_BASE_LADDER: Final[tuple[Decimal, ...]] = (
    TRADE_RISK_MIN_PCT,
    TRADE_RISK_DEFAULT_PCT,
    TRADE_RISK_MAX_PCT,
)


def friday_step_down(base: Decimal) -> Decimal:
    """Reduction d'un cran le vendredi (§11.4, RISK-034).

        1,0 -> 0,75    0,75 -> 0,5    0,5 -> 0,5

    C'est un **cran sur l'echelle**, pas un multiplicateur : 0,75 x 0,75
    donnerait 0,5625, une valeur que le document n'ecrit nulle part. Un
    niveau deja au plancher reste au plancher — le vendredi reduit
    l'exposition, il n'interdit pas de trader.
    """
    lower = [level for level in _BASE_LADDER if level < base]
    return max(lower) if lower else base


def session_cap(base: Decimal, session: TradingSession, *, config: RiskEngineConfig) -> Decimal:
    """Plafond de risque de la session (§11.3, RISK-033).

    La session asiatique plafonne a 0,5 % : le spread nocturne et la
    liquidite y transforment une taille pleine en pari sur l'execution. Une
    session sans plafond configure ne modifie rien.
    """
    cap = config.session_risk_caps.get(session)
    return min(base, cap) if cap is not None else base


def background_veto_cap(base: Decimal, veto: VetoStrength) -> Decimal | None:
    """Frein du biais de fond (§11.5, §6.3, RISK-035).

    Le biais de fond ne declenche jamais un trade ; il ne sait que freiner :

        veto SOFT -> plafond 0,5 %
        veto HARD -> refus (`None`)

    `None` est un refus, pas un zero : un appelant qui confondrait les deux
    calculerait une taille nulle au lieu de ne pas trader.
    """
    if veto is VetoStrength.HARD:
        return None
    if veto is VetoStrength.SOFT:
        return min(base, TRADE_RISK_MIN_PCT)
    return base


def statistical_multiplier(state: RegulatorState) -> Decimal:
    """Multiplicateur du regulateur statistique (§11.6, RISK-036, RISK-037).

        NORMAL = 1,0    REDUCED = 0,5    STOPPED_REVIEW = 0

    Un etat inconnu leve `KeyError` plutot que de retomber sur 1,0 : supposer
    « normal » face a un etat qu'on ne comprend pas est exactement l'erreur
    que le regulateur existe pour empecher.
    """
    return REGULATOR_MULTIPLIERS[state]


def final_risk_pct(
    base: Decimal,
    *,
    session: TradingSession,
    is_friday: bool,
    veto: VetoStrength,
    regulator: RegulatorState,
    config: RiskEngineConfig,
) -> Decimal | None:
    """Risque final d'un trade, ou `None` quand il n'y a plus de trade.

    La valeur rendue est **exacte** : 0,75 % reduit de moitie par le
    regulateur vaut 0,375 %, pas 0,25 %. Seule la taille de position sera
    arrondie ensuite, aux contraintes du broker.

    `None` couvre deux situations, que l'appelant sait deja distinguer
    puisque chacune produit son propre motif de refus : veto HARD et
    regulateur `STOPPED_REVIEW`. `None` n'est jamais un zero — un appelant
    qui confondrait les deux calculerait une taille nulle au lieu de ne pas
    trader.

    Raises:
        ValueError: `base` n'est pas un des trois paliers geles. Le classifieur
            est le seul producteur legitime de cette valeur (RISK-003) ; une
            valeur libre signalerait un contournement, pas une erreur de saisie.
    """
    if base not in config.allowed_risk_levels:
        msg = f"risque de base hors des trois paliers geles : {base} [RISK-003]"
        raise ValueError(msg)

    level = friday_step_down(base) if is_friday else base
    level = session_cap(level, session, config=config)

    capped = background_veto_cap(level, veto)
    if capped is None:
        return None

    final = capped * statistical_multiplier(regulator)
    return final if final > 0 else None


__all__ = [
    "background_veto_cap",
    "final_risk_pct",
    "friday_step_down",
    "session_cap",
    "statistical_multiplier",
]
