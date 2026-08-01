"""Classifieur de risque par trade (PLAN section 49, sheet sections 7-9).

Sortie autorisee : 0,5 / 0,75 / 1,0 (%) ou None (= NO_TRADE qualite).
Le moteur ne doit **jamais** inventer un pourcentage intermediaire (RISK-003).

Logique initiale (configurable, a valider par backtest — sheet §9) :

1. bande de base par score de qualite :
       score < 60  -> NO_TRADE
       60 - 74     -> 0,5 %
       75 - 89     -> 0,75 %
       90 - 100    -> jusqu'a 1 %
2. plafonds (sheet §8 : le R/R n'est pas le seul critere) :
   - volatilite HIGH -> max 0,75 % ; EXTREME -> max 0,5 % (configurable) ;
   - le niveau 1 % exige un R/R proche de 2 (sheet §7.3), sinon 0,75 % ;
   - evenement critique imminent en politique CAP_MIN -> 0,5 %
     (en politique REJECT, le refus a lieu avant le classifieur).

Un score absent n'est jamais devine : sans `quality_score` ni les deux
scores fondamental/technique, la reponse est None (refus en amont).
"""

from decimal import ROUND_HALF_UP, Decimal

from domain.models import TradeProposal
from engines.risk.config import RiskEngineConfig


def combined_quality_score(proposal: TradeProposal, *, config: RiskEngineConfig) -> int | None:
    """Score combine : `quality_score` prioritaire, sinon agregation f/t."""
    if proposal.quality_score is not None:
        return proposal.quality_score
    if proposal.fundamental_score is None or proposal.technical_score is None:
        return None
    if config.quality_aggregation == "min":
        return min(proposal.fundamental_score, proposal.technical_score)
    mean = (Decimal(proposal.fundamental_score) + Decimal(proposal.technical_score)) / 2
    return int(mean.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def classify_risk_pct(
    proposal: TradeProposal,
    *,
    computed_rr: Decimal,
    config: RiskEngineConfig,
) -> Decimal | None:
    """Niveau de risque autorise pour ce setup, ou None (NO_TRADE qualite)."""
    score = combined_quality_score(proposal, config=config)
    if score is None or score < config.quality_no_trade_below:
        return None

    if score >= config.quality_max_from:
        level = config.trade_risk_max_pct
    elif score >= config.quality_default_from:
        level = config.trade_risk_default_pct
    else:
        level = config.trade_risk_min_pct

    # Le niveau maximal exige un R/R proche de l'objectif (sheet §7.3).
    if level == config.trade_risk_max_pct and computed_rr < config.rr_required_for_max_risk:
        level = config.trade_risk_default_pct

    # Plafond par etat de volatilite (sheet §7.1, §8).
    if proposal.volatility_state is not None:
        cap = config.volatility_caps.get(proposal.volatility_state)
        if cap is not None:
            level = min(level, cap)

    # Evenement imminent en politique de reduction (sheet §33).
    if proposal.imminent_high_impact_event and config.event_risk_policy == "CAP_MIN":
        level = config.trade_risk_min_pct

    if level not in config.allowed_risk_levels:  # pragma: no cover - garde-fou
        msg = f"niveau de risque invalide produit par le classifieur : {level}"
        raise RuntimeError(msg)
    return level
