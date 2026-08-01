"""Evaluation d'une proposition de trade (sheet sections 39-40, 50-51).

Fonction pure : (etat, proposition, contexte, config, as_of) -> RiskEvaluation.
Elle ne reserve rien et ne mute rien : la reservation a lieu au placement de
l'ordre (sheet §30), applique par les transitions de `state.py`.

Ordre de priorite des motifs (sheet §39, complete par les gardes du PLAN) :

     0. coherence de l'etat (sheet §57)          -> STATE_MISMATCH
     1. verrous de journee (win / pertes / kill) -> DAILY_LOCKED_*
     2. nombre de nouveaux trades                -> MAX_NEW_TRADES_REACHED
     3. positions ouvertes                       -> MAX_OPEN_POSITIONS_REACHED
     4. budget journalier restant                -> DAILY_RISK_BUDGET_EXHAUSTED
     5. risque portefeuille global (si configure)-> PORTFOLIO_RISK_EXCEEDED
     6. exposition par devise (si configuree)    -> CURRENCY_EXPOSURE_EXCEEDED
     7. evenement macro imminent                 -> EVENT_RISK_IMMINENT
     8. spread                                   -> SPREAD_TOO_HIGH
     9. validite (peremption, fraicheur)         -> PROPOSAL_EXPIRED / STALE_DATA
    10. geometrie + R/R recalcule                -> INVALID_GEOMETRY / RR_BELOW_MINIMUM
    11. qualite du setup                         -> QUALITY_*
    12. sizing                                   -> SIZE_BELOW_MINIMUM / ...
    13. autorisation finale

Toutes les verifications sont evaluees et rapportees (audit complet) ; le
motif principal est le premier echec dans cet ordre. Le R/R declare par la
proposition n'est **jamais lu** : le moteur recalcule le sien (RISK-010).
"""

from datetime import datetime
from decimal import Decimal

from domain.enums import Direction, RiskLockState
from domain.models import (
    InstrumentMetadata,
    Money,
    PortfolioContext,
    PositionSize,
    RiskEvaluation,
    RiskState,
    TradeProposal,
)
from engines.portfolio import ExposureLeg, net_currency_exposure
from engines.risk.classifier import classify_risk_pct, combined_quality_score
from engines.risk.config import RiskEngineConfig
from engines.risk.sizing import calculate_position_size
from engines.risk.state import remaining_budget_pct, resolve_lock
from engines.risk.versions import RISK_ENGINE_VERSION, algorithm_version
from engines.technical.metrics import reward_risk_ratio

_VERSION = algorithm_version("evaluation")
_HUNDRED = Decimal(100)

APPROVED_REASON = "APPROVED_WITHIN_LIMITS"

#: code de refus -> regle metier violee (registre RISK-xxx).
CODE_TO_RULE: dict[str, str] = {
    "STATE_MISMATCH": "RISK-027",
    "KILL_SWITCH_ENGAGED": "RISK-021",
    "DAILY_LOCKED_WIN": "RISK-006",
    "DAILY_LOCKED_TWO_LOSSES": "RISK-008",
    "MAX_NEW_TRADES_REACHED": "RISK-004",
    "MAX_OPEN_POSITIONS_REACHED": "RISK-005",
    "DAILY_RISK_BUDGET_EXHAUSTED": "RISK-009",
    "PORTFOLIO_RISK_EXCEEDED": "RISK-019",
    "CURRENCY_EXPOSURE_EXCEEDED": "RISK-018",
    "EVENT_RISK_IMMINENT": "RISK-015",
    "SPREAD_TOO_HIGH": "RISK-016",
    "PROPOSAL_EXPIRED": "RISK-025",
    "STALE_DATA": "RISK-026",
    "INVALID_GEOMETRY": "RISK-010",
    "RR_BELOW_MINIMUM": "RISK-010",
    "QUALITY_INPUT_MISSING": "RISK-022",
    "QUALITY_BELOW_MINIMUM": "RISK-022",
    "INSTRUMENT_METADATA_MISSING": "RISK-011",
    "SIZING_FAILED": "RISK-011",
}


def _currency_exposures(
    portfolio: PortfolioContext, proposal: TradeProposal, proposed_pct: Decimal
) -> dict[str, Decimal]:
    """Exposition nette par devise : LONG A/B = A + risque, B - risque (§28).

    La regle d'agregation vit dans `engines/portfolio` : le Risk Engine et le
    Portfolio MCP doivent lire la meme exposition, pas deux implementations
    qui derivent.
    """
    legs = [
        ExposureLeg(pair=risk.pair, direction=risk.direction, weight=risk.risk_pct)
        for risk in portfolio.open_position_risks
    ]
    legs.append(ExposureLeg(pair=proposal.pair, direction=proposal.direction, weight=proposed_pct))
    return net_currency_exposure(legs)


def _floor_to_allowed(remaining_pct: Decimal, config: RiskEngineConfig) -> Decimal | None:
    """Plus grand niveau autorise tenant dans le budget restant (sheet §20)."""
    for level in sorted(config.allowed_risk_levels, reverse=True):
        if level <= remaining_pct:
            return level
    return None


def evaluate_trade(
    state: RiskState,
    proposal: TradeProposal,
    *,
    config: RiskEngineConfig,
    as_of: datetime,
    portfolio: PortfolioContext | None = None,
    instrument: InstrumentMetadata | None = None,
) -> RiskEvaluation:
    """Evalue une proposition et rend APPROVED/REJECTED avec l'audit complet."""
    checks: dict[str, bool | None] = {}
    failures: list[str] = []

    def check(name: str, ok: bool | None, code: str | None = None) -> None:
        checks[name] = ok
        if ok is False and code is not None:
            failures.append(code)

    # ------------------------------------------------------------------ 0-1
    if portfolio is not None:
        check(
            "state_consistent",
            portfolio.open_positions == state.open_positions,
            "STATE_MISMATCH",
        )
    else:
        check("state_consistent", None)

    lock = resolve_lock(state, config=config)
    if lock is RiskLockState.KILL_SWITCH:
        check("daily_lock", False, "KILL_SWITCH_ENGAGED")
    elif lock is RiskLockState.LOCKED_WIN:
        check("daily_lock", False, "DAILY_LOCKED_WIN")
    elif lock is RiskLockState.LOCKED_TWO_LOSSES:
        check("daily_lock", False, "DAILY_LOCKED_TWO_LOSSES")
    else:
        check("daily_lock", True)

    # ------------------------------------------------------------------ 2-4
    check(
        "trade_slots",
        state.new_trades_today < config.max_new_trades_per_day,
        "MAX_NEW_TRADES_REACHED",
    )
    check(
        "position_slots",
        state.open_positions < config.max_open_positions,
        "MAX_OPEN_POSITIONS_REACHED",
    )
    remaining_pct = remaining_budget_pct(state)
    check(
        "budget_available",
        remaining_pct >= config.trade_risk_min_pct,
        "DAILY_RISK_BUDGET_EXHAUSTED",
    )

    # ---------------------------------------------------------------- 9-10
    # Geometrie et R/R recalcules avant les plafonds qui en dependent.
    geometry_valid: bool
    computed_rr: Decimal | None = None
    try:
        computed_rr = reward_risk_ratio(
            proposal.entry.value, proposal.stop.value, proposal.target.value
        )
        long_ok = (
            proposal.direction is Direction.LONG
            and proposal.stop.value < proposal.entry.value < proposal.target.value
        )
        short_ok = (
            proposal.direction is Direction.SHORT
            and proposal.target.value < proposal.entry.value < proposal.stop.value
        )
        geometry_valid = long_ok or short_ok
    except ValueError:
        geometry_valid = False

    # --- niveau de risque candidat (etape 11) ---------------------------
    quality = combined_quality_score(proposal, config=config)
    classified: Decimal | None = None
    if geometry_valid and computed_rr is not None:
        classified = classify_risk_pct(proposal, computed_rr=computed_rr, config=config)
    budget_ceiling = _floor_to_allowed(remaining_pct, config)
    final_pct: Decimal | None = None
    if classified is not None and budget_ceiling is not None:
        # Le budget restant plafonne le niveau, sans jamais creer de niveau
        # intermediaire (sheet §20 : « maximum 1 % »).
        final_pct = min(classified, budget_ceiling)

    # ------------------------------------------------------------------ 5-6
    if config.max_portfolio_risk_pct is None or portfolio is None:
        check("portfolio_risk", None)
    else:
        current_total = sum((risk.risk_pct for risk in portfolio.open_position_risks), Decimal(0))
        proposed = final_pct if final_pct is not None else config.trade_risk_min_pct
        check(
            "portfolio_risk",
            current_total + proposed <= config.max_portfolio_risk_pct,
            "PORTFOLIO_RISK_EXCEEDED",
        )

    if config.max_currency_risk_pct is None or portfolio is None:
        check("currency_exposure", None)
    else:
        proposed = final_pct if final_pct is not None else config.trade_risk_min_pct
        exposures = _currency_exposures(portfolio, proposal, proposed)
        check(
            "currency_exposure",
            all(abs(net) <= config.max_currency_risk_pct for net in exposures.values()),
            "CURRENCY_EXPOSURE_EXCEEDED",
        )

    # ------------------------------------------------------------------ 7-8
    if proposal.imminent_high_impact_event and config.event_risk_policy == "REJECT":
        check("event_risk", False, "EVENT_RISK_IMMINENT")
    else:
        check("event_risk", True)

    spread_limit = config.spread_limit_for(str(proposal.pair))
    if proposal.spread is None or spread_limit is None:
        check("spread", None)
    else:
        check("spread", proposal.spread <= spread_limit, "SPREAD_TOO_HIGH")

    # -------------------------------------------------------------------- 9
    if proposal.expires_at is not None:
        check("proposal_fresh", as_of <= proposal.expires_at, "PROPOSAL_EXPIRED")
    else:
        check("proposal_fresh", None)

    if config.max_data_age_seconds is None or proposal.data_as_of is None:
        check("data_fresh", None)
    else:
        age = (as_of - proposal.data_as_of).total_seconds()
        check("data_fresh", age <= config.max_data_age_seconds, "STALE_DATA")

    # ------------------------------------------------------------------- 10
    check("geometry_valid", geometry_valid, "INVALID_GEOMETRY")
    if geometry_valid and computed_rr is not None:
        check("rr_min", computed_rr >= config.min_reward_risk_ratio, "RR_BELOW_MINIMUM")
    else:
        check("rr_min", None)

    # ------------------------------------------------------------------- 11
    if quality is None:
        check("quality", False, "QUALITY_INPUT_MISSING")
    elif geometry_valid and classified is None:
        check("quality", False, "QUALITY_BELOW_MINIMUM")
    elif geometry_valid:
        check("quality", True)
    else:
        check("quality", None)

    # ------------------------------------------------------------------- 12
    sizing: PositionSize | None = None
    rejected = _ordered(failures)
    if not rejected:
        if instrument is None:
            check("sizing", False, "INSTRUMENT_METADATA_MISSING")
            rejected = ["INSTRUMENT_METADATA_MISSING"]
        elif final_pct is None:  # pragma: no cover - exclu par les checks amont
            msg = "etat interne incoherent : approbation sans niveau de risque"
            raise RuntimeError(msg)
        else:
            try:
                sizing = calculate_position_size(
                    equity=state.reference_equity,
                    risk_pct=final_pct,
                    entry=proposal.entry,
                    stop=proposal.stop,
                    instrument=instrument,
                    slippage_buffer_ratio=config.slippage_buffer_ratio,
                )
                check("sizing", True)
            except ValueError:
                check("sizing", False, "SIZING_FAILED")
                rejected = ["SIZING_FAILED"]
    else:
        check("sizing", None)

    approved = not rejected and sizing is not None and final_pct is not None
    reason = APPROVED_REASON if approved else rejected[0]

    daily_after: Decimal | None = None
    risk_amount: Money | None = None
    if approved and final_pct is not None:
        used_pct = (
            (state.daily_risk_reserved.amount + state.daily_realized_loss.amount)
            / state.reference_equity.amount
            * _HUNDRED
        )
        daily_after = used_pct + final_pct
        risk_amount = sizing.risk_amount if sizing is not None else None

    return RiskEvaluation(
        source="risk-engine",
        correlation_id=proposal.correlation_id,
        proposal=proposal,
        business_date=state.business_date,
        approved=approved,
        risk_pct=final_pct if approved else None,
        risk_amount=risk_amount,
        position_size=sizing.units if approved and sizing is not None else None,
        computed_rr=computed_rr,
        daily_risk_after_trade_pct=daily_after,
        open_positions_after_trade=state.open_positions + 1 if approved else None,
        reason=reason,
        rejected_codes=rejected,
        failed_rules=sorted({CODE_TO_RULE[code] for code in rejected}),
        checks=checks,
        lock_state_before=state.lock_state,
        sizing=sizing,
        config_fingerprint=config.fingerprint(),
        engine_version=RISK_ENGINE_VERSION,
    )


#: Ordre de priorite des motifs (sheet §39 + gardes PLAN).
_PRIORITY = [
    "STATE_MISMATCH",
    "KILL_SWITCH_ENGAGED",
    "DAILY_LOCKED_WIN",
    "DAILY_LOCKED_TWO_LOSSES",
    "MAX_NEW_TRADES_REACHED",
    "MAX_OPEN_POSITIONS_REACHED",
    "DAILY_RISK_BUDGET_EXHAUSTED",
    "PORTFOLIO_RISK_EXCEEDED",
    "CURRENCY_EXPOSURE_EXCEEDED",
    "EVENT_RISK_IMMINENT",
    "SPREAD_TOO_HIGH",
    "PROPOSAL_EXPIRED",
    "STALE_DATA",
    "INVALID_GEOMETRY",
    "RR_BELOW_MINIMUM",
    "QUALITY_INPUT_MISSING",
    "QUALITY_BELOW_MINIMUM",
    "INSTRUMENT_METADATA_MISSING",
    "SIZING_FAILED",
]
_PRIORITY_INDEX = {code: index for index, code in enumerate(_PRIORITY)}


def _ordered(codes: list[str]) -> list[str]:
    return sorted(set(codes), key=lambda code: _PRIORITY_INDEX[code])
