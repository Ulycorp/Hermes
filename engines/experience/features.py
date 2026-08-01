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

Le contexte de journee (plan section 16.1) n'est pas dans le snapshot : il
appartient a la routine, pas au dossier de cloture. Il s'ajoute donc en
seconde passe, par `with_routine_context`, et seulement avec ce que
l'appelant sait reellement — un argument omis laisse le champ inchange.
"""

from typing import Any
from uuid import UUID

from domain.enums import (
    DowRegime,
    DriverType,
    PostNewsState,
    TimeStopVerdict,
    TradingPhase,
    TradingSession,
    VolatilityState,
)
from domain.models import TradeClosureSnapshot, TradeFeatures
from domain.models.experience import AsiaRangeContext, PdhPdlContext, VwapContext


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


def with_routine_context(
    features: TradeFeatures,
    *,
    trading_day_id: UUID | None = None,
    session: TradingSession | None = None,
    trading_phase: TradingPhase | None = None,
    day_of_week: int | None = None,
    driver_of_day: DriverType | None = None,
    watchlist_rank: int | None = None,
    setup_type: str | None = None,
    entry_window: str | None = None,
    time_to_flat: int | None = None,
    blackout_distance: int | None = None,
    vwap_context: VwapContext | None = None,
    pdh_pdl_context: PdhPdlContext | None = None,
    asia_range_context: AsiaRangeContext | None = None,
    post_news_context: PostNewsState | None = None,
    time_stop_result: TimeStopVerdict | None = None,
) -> TradeFeatures:
    """Ajoute les quinze champs de contexte de journee (plan section 16.1).

    Un argument omis **n'ecrase rien** : appeler la fonction avec la moitie du
    contexte enrichit cette moitie et laisse le reste tel quel. C'est ce qui
    permet d'enrichir en plusieurs temps (routine, carte intraday, time stop)
    sans qu'un appelant partiel efface le travail d'un autre.

    Corollaire : cette fonction ne sait pas effacer un champ. C'est voulu — la
    seule facon d'obtenir un `None` est de n'avoir jamais rien su, et ce
    `None`-la se lit « trade anterieur a l'enrichissement ».

    `entry_window` doit venir du calendrier (`TradingCalendarService`) : le
    modele refuse toute chaine qui ne ressemble pas a `08:00-12:00`, mais il ne
    peut pas verifier que les heures sont celles de la place.
    """
    candidates: dict[str, Any] = {
        "trading_day_id": trading_day_id,
        "session": session,
        "trading_phase": trading_phase,
        "day_of_week": day_of_week,
        "driver_of_day": driver_of_day,
        "watchlist_rank": watchlist_rank,
        "setup_type": setup_type,
        "entry_window": entry_window,
        "time_to_flat": time_to_flat,
        "blackout_distance": blackout_distance,
        "vwap_context": vwap_context,
        "pdh_pdl_context": pdh_pdl_context,
        "asia_range_context": asia_range_context,
        "post_news_context": post_news_context,
        "time_stop_result": time_stop_result,
    }
    known = {name: value for name, value in candidates.items() if value is not None}
    # Revalidation complete plutot que `model_copy` : les bornes (rang de
    # watchlist, jour de semaine, motif de fenetre) doivent refuser a
    # l'enrichissement comme elles refusent a la construction.
    return TradeFeatures.model_validate({**features.model_dump(), **known})


def _as_decimal(value: Any) -> Any | None:
    """Convertit en Decimal si possible ; `None` sinon, jamais d'exception."""
    from decimal import Decimal, InvalidOperation

    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


__all__ = ["extract_features", "with_routine_context"]
