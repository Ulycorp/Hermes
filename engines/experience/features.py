"""Extraction du vecteur de caracteristiques (PLAN section 105).

Derive `TradeFeatures` du dossier fige a la cloture. Fonction pure et
**tolerante** : chaque champ absent reste `None` plutot que d'etre devine.
Un trade dont on ignore le regime macro reste comparable sur ses autres axes,
et un `None` se filtre explicitement — alors qu'une valeur inventee
contaminerait toutes les statistiques bati sur elle.

L'extraction lit exclusivement le **snapshot fige** : jamais l'etat courant.
C'est SYSTEM-020 applique au retrieval — les caracteristiques doivent
decrire le trade tel qu'il a ete decide, pas tel qu'il apparaitrait
aujourd'hui.
"""

from typing import Any

from domain.enums import DowRegime, VolatilityState
from domain.models import TradeClosureSnapshot, TradeFeatures


def _report(snapshot: TradeClosureSnapshot, agent: str) -> dict[str, Any] | None:
    for report in snapshot.analyses:
        if report.get("agent") == agent:
            return report
    return None


def _enum(value: Any, enum: type) -> Any | None:
    if not isinstance(value, str):
        return None
    try:
        return enum(value)
    except ValueError:
        return None


def extract_features(
    snapshot: TradeClosureSnapshot, *, decision_quality: int | None = None
) -> TradeFeatures:
    """Construit le vecteur indexable d'un trade clos."""
    fundamental = _report(snapshot, "fundamental") or {}
    technical = _report(snapshot, "technical") or {}

    planned_rr = technical.get("rr")
    atr_percentile = technical.get("atr_percentile")

    return TradeFeatures(
        source="experience",
        position_id=snapshot.position_id,
        pair=snapshot.pair,
        direction=snapshot.direction,
        closed_at=snapshot.closed_at,
        correlation_id=snapshot.correlation_id,
        fundamental_regime=(
            fundamental.get("regime") if isinstance(fundamental.get("regime"), str) else None
        ),
        fundamental_score=(
            fundamental.get("score") if isinstance(fundamental.get("score"), int) else None
        ),
        technical_regime=_enum(technical.get("technical_regime"), DowRegime),
        setup_type=(
            technical.get("setup_type") if isinstance(technical.get("setup_type"), str) else None
        ),
        timeframes=["W1", "D1", "H4", "H1"],
        atr_percentile=_as_decimal(atr_percentile),
        volatility_state=_enum(technical.get("volatility_state"), VolatilityState),
        planned_rr=_as_decimal(planned_rr),
        nearest_obstacle_atr=_as_decimal(technical.get("nearest_obstacle_atr")),
        session=snapshot.timeline.first("FILL") and None,
        macro_proximity_minutes=None,
        outcome=snapshot.outcome,
        realized_r=snapshot.price_path.realized_r,
        decision_quality=decision_quality,
    )


def _as_decimal(value: Any) -> Any | None:
    """Convertit en Decimal si possible ; `None` sinon, jamais d'exception."""
    from decimal import Decimal, InvalidOperation

    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


__all__ = ["extract_features"]
