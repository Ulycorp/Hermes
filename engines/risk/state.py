"""Machine a etats journaliere du Risk Engine (PLAN sections 46-48, 55-56).

Toutes les transitions sont des fonctions pures : `(etat, evenement, at) ->
nouvel etat`. Elles sont idempotentes par identifiant (RISK-024) : rejouer le
meme evenement rend l'etat inchange. Aucune horloge murale : l'instant de
l'evenement est un parametre.

Invariants maintenus par `_finalize` apres chaque transition :
    daily_risk_reserved = somme des reservations (RISK-020)
    new_trades_today    = nombre de trades inities (RISK-004)
    open_positions      = nombre de positions ouvertes (RISK-005)
    lock_state          = verrou recalcule depuis les compteurs (sheet §47)
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from domain.enums import RiskLockState
from domain.models import Money, RiskState
from engines.risk.config import RiskEngineConfig

_HUNDRED = Decimal(100)


def business_date_for(now: datetime, *, config: RiskEngineConfig) -> date:
    """Journee de trading contenant `now` (reset a heure fixe UTC, RISK-028).

    La journee court de `reset_hour` a `reset_hour` : avec un reset a 22:00,
    le 31 juillet 21:59 UTC appartient encore au 30 juillet.
    """
    shifted = now.astimezone(UTC) - timedelta(hours=config.daily_reset_hour_utc)
    return shifted.date()


def reset_instant_for(business_date: date, *, config: RiskEngineConfig) -> datetime:
    """Instant exact du reset ouvrant cette journee de trading."""
    return datetime.combine(business_date, time(hour=config.daily_reset_hour_utc), tzinfo=UTC)


def _pct_amount(reference: Money, pct: Decimal) -> Money:
    return Money(amount=reference.amount * pct / _HUNDRED, currency=reference.currency)


def remaining_budget(state: RiskState) -> Money:
    """Budget encore engageable : limite - reserve - pertes realisees (§20)."""
    remaining = (
        state.daily_risk_limit.amount
        - state.daily_risk_reserved.amount
        - state.daily_realized_loss.amount
    )
    return Money(amount=max(Decimal(0), remaining), currency=state.daily_risk_limit.currency)


def remaining_budget_pct(state: RiskState) -> Decimal:
    if state.reference_equity.amount <= 0:
        return Decimal(0)
    return remaining_budget(state).amount / state.reference_equity.amount * _HUNDRED


def resolve_lock(state: RiskState, *, config: RiskEngineConfig) -> RiskLockState:
    """Verrou effectif derive des compteurs (sheet §47).

    Priorite : KILL_SWITCH > LOCKED_WIN > LOCKED_TWO_LOSSES > LOCKED_MAX_TRADES
    > LOCKED_MAX_OPEN_POSITIONS > LOCKED_RISK_BUDGET > ACTIVE.
    """
    if state.kill_switch_engaged:
        return RiskLockState.KILL_SWITCH
    if config.lock_after_any_closed_win and state.closed_wins_today > 0:
        return RiskLockState.LOCKED_WIN
    if state.closed_losses_today >= config.max_daily_stop_losses:
        return RiskLockState.LOCKED_TWO_LOSSES
    if state.new_trades_today >= config.max_new_trades_per_day:
        return RiskLockState.LOCKED_MAX_TRADES
    if state.open_positions >= config.max_open_positions:
        return RiskLockState.LOCKED_MAX_OPEN_POSITIONS
    if remaining_budget_pct(state) < config.trade_risk_min_pct:
        return RiskLockState.LOCKED_RISK_BUDGET
    return RiskLockState.ACTIVE


def _finalize(state: RiskState, *, config: RiskEngineConfig, at: datetime) -> RiskState:
    """Recalcule les invariants derives apres une transition."""
    del config  # signature homogene avec les autres etapes du pipeline
    reserved_pct = sum(state.reservations.values(), Decimal(0))
    return state.model_copy(
        update={
            "daily_risk_reserved": _pct_amount(state.reference_equity, reserved_pct),
            "new_trades_today": len(state.registered_trade_ids),
            "open_positions": len(state.open_position_ids),
            "updated_at": at,
            "version": state.version + 1,
        }
    )


def _with_lock(state: RiskState, *, config: RiskEngineConfig) -> RiskState:
    lock = resolve_lock(state, config=config)
    reason = state.lock_reason if lock is RiskLockState.KILL_SWITCH else None
    if lock is state.lock_state and reason == state.lock_reason:
        return state
    return state.model_copy(update={"lock_state": lock, "lock_reason": reason})


def apply(state: RiskState, *, config: RiskEngineConfig, at: datetime) -> RiskState:
    """Finalisation complete (invariants + verrou)."""
    return _with_lock(_finalize(state, config=config, at=at), config=config)


def start_business_day(
    previous: RiskState | None,
    *,
    business_date: date,
    equity: Money,
    config: RiskEngineConfig,
) -> RiskState:
    """Reset journalier atomique (PLAN section 48, sheet section 4).

    - compteurs remis a zero ;
    - positions ouvertes **preservees** (jamais fermees par le reset) ;
    - reservations du jour precedent liberees : le risque des positions
      heritees appartient au risque portefeuille, pas au budget journalier
      des nouveaux trades (sheet §27) ;
    - kill switch **collant** : il survit au reset (sheet §57) ;
    - equity de reference figee jusqu'au prochain reset (RISK-030).
    """
    open_ids = list(previous.open_position_ids) if previous is not None else []
    kill_switch = previous.kill_switch_engaged if previous is not None else False
    kill_reason = previous.lock_reason if kill_switch and previous is not None else None

    state = RiskState(
        source="risk-engine",
        business_date=business_date,
        reference_equity=equity,
        daily_risk_limit=_pct_amount(equity, config.daily_risk_limit_pct),
        daily_risk_reserved=Money(amount=Decimal(0), currency=equity.currency),
        daily_realized_loss=Money(amount=Decimal(0), currency=equity.currency),
        open_positions=len(open_ids),
        open_position_ids=open_ids,
        kill_switch_engaged=kill_switch,
        lock_reason=kill_reason,
        reset_at=reset_instant_for(business_date, config=config),
    )
    return apply(state, config=config, at=state.reset_at)


def register_order_placed(
    state: RiskState,
    *,
    order_id: str,
    risk_pct: Decimal,
    config: RiskEngineConfig,
    at: datetime,
) -> RiskState:
    """Placement d'un ordre : trade initie + risque reserve (§12, §30).

    Idempotent : un ordre deja enregistre ne compte qu'une fois (RISK-024).
    Hypothese documentee (backlog Q-006) : un ordre annule avant execution
    libere son budget mais **conserve** son slot de trade initie —
    interpretation conservatrice de « 2 nouveaux trades inities par jour ».
    """
    if order_id in state.registered_trade_ids:
        return state
    if risk_pct not in config.allowed_risk_levels:
        msg = f"niveau de risque hors bornes : {risk_pct} [RISK-003]"
        raise ValueError(msg)
    updated = state.model_copy(
        update={
            "registered_trade_ids": [*state.registered_trade_ids, order_id],
            "reservations": {**state.reservations, order_id: risk_pct},
        }
    )
    return apply(updated, config=config, at=at)


def register_order_cancelled(
    state: RiskState, *, order_id: str, config: RiskEngineConfig, at: datetime
) -> RiskState:
    """Annulation d'un ordre non execute : le budget redevient disponible (§30)."""
    if order_id not in state.reservations or order_id in state.open_position_ids:
        return state
    reservations = {k: v for k, v in state.reservations.items() if k != order_id}
    updated = state.model_copy(update={"reservations": reservations})
    return apply(updated, config=config, at=at)


def register_order_filled(
    state: RiskState, *, order_id: str, config: RiskEngineConfig, at: datetime
) -> RiskState:
    """Execution : l'ordre devient une position ouverte, la reservation reste."""
    if order_id in state.open_position_ids:
        return state
    updated = state.model_copy(update={"open_position_ids": [*state.open_position_ids, order_id]})
    return apply(updated, config=config, at=at)


def register_position_closed(
    state: RiskState,
    *,
    position_id: str,
    realized_pnl: Money,
    config: RiskEngineConfig,
    at: datetime,
) -> RiskState:
    """Cloture d'une position (sheet sections 14-17, 22).

    - gain (PnL > 0) -> verrou de journee, position heritee comprise (RISK-029) ;
    - perte (PnL < 0) -> compteur de pertes + consommation du budget realise ;
    - reservation liberee (le risque n'est plus en jeu) ;
    - idempotent par identifiant de cloture (RISK-024) : un evenement broker
      duplique ne compte jamais deux fois.
    """
    if position_id in state.processed_closure_ids:
        return state
    if realized_pnl.currency != state.reference_equity.currency:
        msg = (
            "devise du PnL incompatible avec l'equity de reference : "
            f"{realized_pnl.currency} vs {state.reference_equity.currency}"
        )
        raise ValueError(msg)

    updates: dict[str, object] = {
        "processed_closure_ids": [*state.processed_closure_ids, position_id],
        "open_position_ids": [i for i in state.open_position_ids if i != position_id],
        "reservations": {k: v for k, v in state.reservations.items() if k != position_id},
    }
    if realized_pnl.amount > 0:
        updates["closed_wins_today"] = state.closed_wins_today + 1
    elif realized_pnl.amount < 0:
        updates["closed_losses_today"] = state.closed_losses_today + 1
        updates["daily_realized_loss"] = Money(
            amount=state.daily_realized_loss.amount + abs(realized_pnl.amount),
            currency=state.daily_realized_loss.currency,
        )
    return apply(state.model_copy(update=updates), config=config, at=at)


def engage_kill_switch(
    state: RiskState, *, reason: str, config: RiskEngineConfig, at: datetime
) -> RiskState:
    """Kill switch : aucun nouveau trade jusqu'a validation (RISK-021)."""
    updated = state.model_copy(update={"kill_switch_engaged": True, "lock_reason": reason})
    return apply(updated, config=config, at=at)


def release_kill_switch(state: RiskState, *, config: RiskEngineConfig, at: datetime) -> RiskState:
    """Levee du kill switch ; les autres verrous du jour reprennent leurs droits."""
    updated = state.model_copy(update={"kill_switch_engaged": False, "lock_reason": None})
    return apply(updated, config=config, at=at)
