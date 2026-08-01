"""Reconstruction deterministe d'un trade (PLAN sections 100-101).

Deux calculs purs, sans LLM (invariant 3) :

- **la chronologie** : les jalons de la vie du trade, dans l'ordre, avec les
  latences qui en decoulent ;
- **le chemin de prix** : MAE, MFE, temps jusqu'a chacun, duree du trade et
  resultat en multiples de R.

Regle qui gouverne les deux : **ce qui manque reste `None`**, avec un
avertissement. Interpoler un MAE a partir de deux instantanes espaces d'une
heure produirait un chiffre credible et faux, sur lequel un agent
construirait un jugement de processus.

Ces fonctions travaillent sur des donnees **d'epoque** (instantanes persistes
au fil du trade), jamais sur un recalcul a partir de bougies actuelles :
c'est l'application de SYSTEM-020 au post-trade.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from domain.enums import Direction, TradeOutcome
from domain.models import (
    HermesDecision,
    Money,
    Position,
    PositionSnapshot,
    PricePath,
    TimelineEvent,
    TradeTimeline,
)
from domain.models.analysis import AnalystReport


def _seconds_between(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds()))


def build_timeline(
    position: Position,
    *,
    decision: HermesDecision | None = None,
    analyses: Sequence[AnalystReport] = (),
    risk_evaluated_at: datetime | None = None,
    market_events: Sequence[tuple[str, datetime, str]] = (),
) -> TradeTimeline:
    """Reconstitue la chronologie du trade (PLAN section 100).

    Les jalons demandes par le document : analyse fondamentale, analyse
    technique, decision, evaluation risk, ordre, fill, evenements majeurs,
    sortie.
    """
    events: list[TimelineEvent] = []
    warnings: list[str] = []

    for report in analyses:
        kind = {
            "fundamental": "FUNDAMENTAL_ANALYSIS",
            "technical": "TECHNICAL_ANALYSIS",
            "portfolio": "PORTFOLIO_ANALYSIS",
            "review": "REVIEW",
        }.get(report.agent, "ANALYSIS")
        events.append(
            TimelineEvent(
                kind=kind,
                at=report.as_of,
                detail=report.summary[:200],
                reference_id=str(report.report_id),
            )
        )

    if decision is not None:
        events.append(
            TimelineEvent(
                kind="DECISION",
                at=decision.created_at,
                detail=f"{decision.decision.value}: {decision.summary or 'sans resume'}"[:200],
                reference_id=str(decision.id),
            )
        )
    else:
        warnings.append("DECISION_MISSING")

    if risk_evaluated_at is not None:
        events.append(
            TimelineEvent(
                kind="RISK_EVALUATION", at=risk_evaluated_at, detail="verdict du Risk Engine"
            )
        )

    events.append(
        TimelineEvent(
            kind="ORDER",
            at=position.created_at,
            detail=f"ordre enregistre ({position.client_order_id or 'sans client_order_id'})",
            reference_id=str(position.id),
        )
    )
    if position.opened_at is not None:
        events.append(
            TimelineEvent(
                kind="FILL",
                at=position.opened_at,
                detail=f"execute a {position.filled_entry}"
                + (f", slippage {position.slippage}" if position.slippage is not None else ""),
            )
        )
    else:
        warnings.append("FILL_TIME_MISSING")

    for kind, at, detail in market_events:
        events.append(TimelineEvent(kind=kind, at=at, detail=detail[:200]))

    if position.closed_at is not None:
        events.append(
            TimelineEvent(
                kind="EXIT",
                at=position.closed_at,
                detail=f"cloture, PnL realise {position.realized_pnl}",
            )
        )
    else:
        warnings.append("EXIT_TIME_MISSING")

    events.sort(key=lambda event: event.at)

    analysis_time = min((report.as_of for report in analyses), default=None)
    decision_time = decision.created_at if decision is not None else None

    return TradeTimeline(
        events=events,
        decision_to_fill_seconds=_seconds_between(decision_time, position.opened_at),
        analysis_to_decision_seconds=_seconds_between(analysis_time, decision_time),
        warnings=warnings,
    )


def build_price_path(
    position: Position,
    snapshots: Sequence[PositionSnapshot],
) -> PricePath:
    """Calcule MAE, MFE et leurs temps a partir des instantanes persistes.

    Sans instantane, tout reste `None` : reconstruire un chemin de prix
    depuis des bougies actuelles violerait le point-in-time (SYSTEM-020) et
    donnerait un MAE que la position n'a peut-etre jamais connu.
    """
    warnings: list[str] = []
    time_in_trade = _seconds_between(position.opened_at, position.closed_at)

    if not snapshots:
        warnings.append("NO_SNAPSHOTS: chemin de prix indisponible")
        return PricePath(
            time_in_trade_seconds=time_in_trade,
            realized_r=_realized_r(position),
            sample_size=0,
            warnings=warnings,
        )

    entry = position.filled_entry
    if entry is None:
        warnings.append("NO_FILLED_ENTRY")
        return PricePath(
            time_in_trade_seconds=time_in_trade, sample_size=len(snapshots), warnings=warnings
        )

    sign = Decimal(1) if position.direction is Direction.LONG else Decimal(-1)
    risk = (
        abs(entry.value - position.stop.value)
        if position.stop is not None and position.stop.value != entry.value
        else None
    )

    mae = mfe = Decimal(0)
    mae_at = mfe_at = None
    for snapshot in sorted(snapshots, key=lambda s: s.at):
        move = sign * (snapshot.mark.value - entry.value)
        if -move > mae:
            mae, mae_at = -move, snapshot.mark_time
        if move > mfe:
            mfe, mfe_at = move, snapshot.mark_time

    if risk is None:
        warnings.append("NO_INITIAL_RISK: MAE et MFE non exprimables en R")

    return PricePath(
        mae=mae,
        mfe=mfe,
        mae_r=mae / risk if risk else None,
        mfe_r=mfe / risk if risk else None,
        time_to_mae_seconds=_seconds_between(position.opened_at, mae_at),
        time_to_mfe_seconds=_seconds_between(position.opened_at, mfe_at),
        time_in_trade_seconds=time_in_trade,
        realized_r=_realized_r(position),
        sample_size=len(snapshots),
        warnings=warnings,
    )


def _realized_r(position: Position) -> Decimal | None:
    """Resultat en multiples de R, depuis le prix de sortie s'il est connu."""
    entry = position.filled_entry
    if entry is None or position.stop is None:
        return None
    risk = abs(entry.value - position.stop.value)
    if risk == 0:
        return None
    # Le prix de sortie n'est pas stocke sur la position ; on le derive du
    # PnL realise, qui l'est. Sans PnL ni quantite, pas de R : on ne devine pas.
    if position.realized_pnl is None or position.quantity <= 0:
        return None
    move_per_unit = position.realized_pnl.amount / position.quantity
    return move_per_unit / risk


def classify_outcome(realized_pnl: Money | None) -> TradeOutcome:
    """WIN / LOSS / FLAT depuis le PnL realise (sheet sections 14-17)."""
    if realized_pnl is None or realized_pnl.amount == 0:
        return TradeOutcome.FLAT
    return TradeOutcome.WIN if realized_pnl.amount > 0 else TradeOutcome.LOSS


__all__ = ["build_price_path", "build_timeline", "classify_outcome"]
