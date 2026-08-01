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

La journee de trading n'est plus calculee ici (plan enrichissement §11.2) :
elle est demandee au calendrier, seule source d'horaires du systeme. Les
signatures publiques n'ont pas bouge — seul l'ancrage a change, d'une heure
UTC fixe a la journee logique 23h00 Europe/Paris.
"""

from datetime import date, datetime
from decimal import Decimal

from domain.enums import RiskLockState
from domain.models import Money, RiskState
from engines.calendar import (
    TradingCalendarConfig,
    flat_deadline_at,
    trading_day_bounds,
    trading_day_id,
)
from engines.risk.config import RiskEngineConfig

_HUNDRED = Decimal(100)

#: Motif rendu par `check_flat_compliance` ; engage le kill switch (RISK-040).
FLAT_VIOLATION = "FLAT_VIOLATION"


def business_date_for(now: datetime, *, config: RiskEngineConfig) -> date:
    """Journee de trading contenant `now` (RISK-028, RISK-045).

    Delegue au calendrier : la journee logique court de 23h00 Europe/Paris a
    22h59:59 le lendemain, et elle respire avec l'heure d'ete. Recalculer ce
    decoupage ici ferait diverger les compteurs de risque du reste du systeme
    deux fois par an, pendant une heure, sans que rien ne le signale.
    """
    return trading_day_id(now, config=config.calendar)


def reset_instant_for(business_date: date, *, config: RiskEngineConfig) -> datetime:
    """Instant exact du reset ouvrant cette journee de trading."""
    start, _end = trading_day_bounds(business_date, config=config.calendar)
    return start


def check_flat_compliance(
    *,
    at: datetime,
    trading_date: date,
    open_positions: int,
    calendar: TradingCalendarConfig,
) -> str | None:
    """Verifie qu'aucune position ne survit au flat (plan §11.8, RISK-040).

    « A 23h00 : open_positions == 0. Sinon FLAT_VIOLATION, KILL_SWITCH. »

    Rend le motif a passer a `engage_kill_switch`, ou `None` si tout est
    conforme. **Seule implementation de la regle** : le controle existait en
    trois exemplaires — ici, au demarrage, et au reset — qui divergeaient sur
    les trois axes qui comptent.

    Le **seuil** est l'echeance du flat, pas la fin de la journee logique. Les
    deux different de quinze minutes (22h45 contre 23h00 heure de Paris), et
    cet ecart etait un angle mort : une position ouverte a 22h50 violait le
    flat obligatoire tout en passant le controle.

    L'**ancrage** est la journee dont on verifie le flat, et elle est demandee
    explicitement parce qu'aucun defaut n'est correct pour les deux appelants.
    Au demarrage, c'est la journee de `at` : a 10h00, le flat du soir n'est pas
    encore du. Au reset de 23h00, c'est la journee **qui vient de finir** —
    `at` appartient deja a la suivante, et deduire la journee de l'instant
    ferait verifier une echeance situee vingt-trois heures dans le futur,
    c'est-a-dire ne rien verifier du tout.

    La **source** du comptage appartient a l'appelant, qui sait lesquelles il a
    pu lire. Le compteur du Risk Engine et le depot d'execution peuvent
    diverger, et c'est justement l'un des cas que le flat doit attraper : passer
    le maximum des deux est le bon reflexe.

    Le controle ne juge pas la cause : une position heritee d'un incident
    technique produit la meme violation, et c'est voulu — la lever appartient
    a la levee explicite du kill switch, pas a une exception automatique.
    """
    if at < flat_deadline_at(trading_date, config=calendar):
        return None
    if open_positions == 0:
        return None
    return FLAT_VIOLATION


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

    Le niveau reserve est valide contre l'ensemble des risques **finaux
    atteignables** (RISK-039), pas contre les trois paliers de base : un trade
    approuve a 0,375 % apres cran du vendredi et reduction du regulateur doit
    pouvoir reserver ce qu'il risque reellement, sinon le budget journalier
    serait surestime a chaque reduction.

    L'ensemble reste fini et derive de la configuration : une valeur libre
    comme 0,6 % ne vient d'aucune combinaison legitime, et la refuser conserve
    l'esprit de RISK-003 sans imposer d'arrondi.
    """
    if order_id in state.registered_trade_ids:
        return state
    if risk_pct not in config.achievable_final_risk_levels:
        msg = (
            f"niveau de risque inatteignable par la chaine de risque : {risk_pct} "
            "[RISK-003, RISK-039]"
        )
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
