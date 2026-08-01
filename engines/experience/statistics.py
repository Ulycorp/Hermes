"""Statistiques d'un echantillon de trades (PLAN section 108).

Fonctions pures, `Decimal` uniquement. Trois principes :

- **rien n'est calcule sur un echantillon vide** : `None`, jamais zero. Une
  esperance de 0 sur zero trade est un mensonge arithmetique ;
- **l'echantillon faible est signale**, pas corrige : sous
  `MIN_RELIABLE_SAMPLE`, les chiffres sont rendus **avec** un avertissement,
  parce que les masquer priverait Hermes d'une information qu'il sait
  ponderer ;
- **les trades sans R connu sont exclus des moyennes** et comptes a part :
  les inclure a zero biaiserait l'esperance vers le neutre.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import TradeOutcome
from domain.models import FailureMode, SimilarTradesResponse, TradeFeatures
from domain.models.experience import MIN_RELIABLE_SAMPLE


def _mean(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, Decimal(0)) / len(values) if values else None


def max_drawdown_r(values: Sequence[Decimal]) -> Decimal | None:
    """Pire creux cumule de la serie, en R (toujours <= 0).

    Calcule sur la courbe d'equity en R, dans l'ordre chronologique fourni :
    c'est la perte maximale qu'un operateur aurait effectivement subie.
    """
    if not values:
        return None
    cumulative = Decimal(0)
    peak = Decimal(0)
    worst = Decimal(0)
    for value in values:
        cumulative += value
        peak = max(peak, cumulative)
        worst = min(worst, cumulative - peak)
    return worst


def summarize(
    trades: Sequence[TradeFeatures],
    *,
    failure_modes: Sequence[tuple[str, int]] = (),
    validated_lessons: Sequence[str] = (),
) -> SimilarTradesResponse:
    """Resume statistique d'un echantillon comparable."""
    warnings: list[str] = []

    if not trades:
        # Les lecons validees sont rendues meme sans echantillon : elles ont
        # deja passe backtest, walk-forward et shadow. Les retenir parce que
        # *cette* recherche ne trouve rien cacherait un savoir etabli.
        return SimilarTradesResponse(
            sample_size=0,
            validated_lessons=list(validated_lessons),
            warnings=["EMPTY_SAMPLE: aucune configuration comparable en historique"],
        )

    decided = [trade for trade in trades if trade.outcome is not TradeOutcome.FLAT]
    wins = [trade for trade in decided if trade.outcome is TradeOutcome.WIN]
    with_r = [trade.realized_r for trade in trades if trade.realized_r is not None]

    if len(trades) < MIN_RELIABLE_SAMPLE:
        warnings.append(
            f"SMALL_SAMPLE: {len(trades)} trades (< {MIN_RELIABLE_SAMPLE}), "
            "statistiques indicatives seulement"
        )
    if len(with_r) < len(trades):
        warnings.append(
            f"MISSING_R: {len(trades) - len(with_r)} trade(s) sans R connu, exclus des moyennes"
        )

    return SimilarTradesResponse(
        sample_size=len(trades),
        win_rate=(Decimal(len(wins)) / len(decided)) if decided else None,
        expectancy_r=_mean(with_r),
        avg_r=_mean(with_r),
        max_drawdown_sample=max_drawdown_r(with_r),
        common_failure_modes=[
            FailureMode(label=label, occurrences=count)
            for label, count in sorted(failure_modes, key=lambda item: -item[1])
        ],
        validated_lessons=list(validated_lessons),
        warnings=warnings,
    )


def matches(trade: TradeFeatures, query: object) -> bool:
    """Filtre structure (PLAN section 106), applique en memoire ou en SQL.

    Un critere absent de la requete ne filtre rien ; un critere present et
    absent du trade exclut le trade — on ne devine pas une correspondance.
    """
    checks: list[bool] = []
    for field in (
        "pair",
        "direction",
        "setup_type",
        "technical_regime",
        "volatility_state",
        "fundamental_regime",
    ):
        wanted = getattr(query, field, None)
        if wanted is None:
            continue
        checks.append(getattr(trade, field, None) == wanted)

    wanted_score = getattr(query, "fundamental_score", None)
    if wanted_score is not None:
        tolerance = getattr(query, "fundamental_score_tolerance", 0)
        actual = trade.fundamental_score
        checks.append(actual is not None and abs(actual - wanted_score) <= tolerance)

    return all(checks)


__all__ = ["matches", "max_drawdown_r", "summarize"]
