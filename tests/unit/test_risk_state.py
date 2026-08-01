"""Machine a etats journaliere (PLAN sections 46-48, 55-56 ; sheet §4, §14-25)."""

from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest

from domain.enums import RiskLockState
from domain.models import Money
from engines.calendar import TradingCalendarConfig
from engines.risk import (
    RiskEngineConfig,
    business_date_for,
    engage_kill_switch,
    register_order_cancelled,
    register_order_filled,
    register_order_placed,
    register_position_closed,
    release_kill_switch,
    remaining_budget,
    remaining_budget_pct,
    resolve_lock,
    start_business_day,
)

D = Decimal
CONFIG = RiskEngineConfig()
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
EQUITY = Money.of(D(100000), "EUR")


def fresh_state():  # type: ignore[no-untyped-def]
    return start_business_day(None, business_date=date(2026, 8, 3), equity=EQUITY, config=CONFIG)


def money(amount: str | int) -> Money:
    return Money.of(D(amount), "EUR")


class TestBusinessDate:
    """La journee court de 23h00 a 23h00 **heure de Paris** (ROUTINE-001).

    C'est le changement le plus structurant de l'enrichissement day trading :
    les compteurs ne suivent plus la date UTC mais la journee du trader, celle
    qui se termine a la cloture de New York.
    """

    def test_the_day_runs_from_paris_eleven_pm(self) -> None:
        # 3 aout, ete : 23h00 Paris = 21:00 UTC.
        assert business_date_for(datetime(2026, 8, 3, 20, 59, tzinfo=UTC), config=CONFIG) == date(
            2026, 8, 3
        )
        assert business_date_for(datetime(2026, 8, 3, 21, 0, tzinfo=UTC), config=CONFIG) == date(
            2026, 8, 4
        )

    def test_the_boundary_follows_daylight_saving(self) -> None:
        """Le meme instant UTC ne tombe pas dans la meme journee selon la saison.

        22:00 UTC ouvre la journee suivante en hiver (23h00 Paris) mais
        appartient encore a la journee en cours en ete (minuit passe). Un
        offset UTC fixe se tromperait de journee la moitie de l'annee.
        """
        assert business_date_for(datetime(2026, 1, 15, 22, 0, tzinfo=UTC), config=CONFIG) == date(
            2026, 1, 16
        )
        assert business_date_for(datetime(2026, 7, 15, 22, 0, tzinfo=UTC), config=CONFIG) == date(
            2026, 7, 16
        )
        # 21:00 UTC : deja le lendemain en ete, encore la veille en hiver.
        assert business_date_for(datetime(2026, 7, 15, 21, 0, tzinfo=UTC), config=CONFIG) == date(
            2026, 7, 16
        )
        assert business_date_for(datetime(2026, 1, 15, 21, 0, tzinfo=UTC), config=CONFIG) == date(
            2026, 1, 15
        )

    def test_the_reset_hour_comes_from_the_calendar(self) -> None:
        """Le Risk Engine ne calcule plus aucun horaire lui-meme (section 3.10)."""
        # Le calendrier refuse un reset deplace seul : les jalons de fin de
        # journee doivent rester ordonnes. On decale la journee entiere.
        config = RiskEngineConfig(
            calendar=TradingCalendarConfig(
                trading_day_reset=time(20, 0),
                global_entry_lock=time(17, 0),
                pre_flat_reconciliation=time(18, 30),
                mandatory_flat=time(19, 0),
                flat_verification=time(19, 5),
                journal_start=time(19, 0),
                friday_entry_lock=time(15, 0),
                friday_pre_flat_reconciliation=time(17, 30),
                friday_flat=time(18, 0),
            )
        )

        # 20h00 Paris en ete = 18:00 UTC.
        assert business_date_for(datetime(2026, 8, 3, 17, 59, tzinfo=UTC), config=config) == date(
            2026, 8, 3
        )
        assert business_date_for(datetime(2026, 8, 3, 18, 0, tzinfo=UTC), config=config) == date(
            2026, 8, 4
        )


class TestReset:
    def test_budget_is_two_percent_of_reference_equity(self) -> None:
        state = fresh_state()

        assert state.daily_risk_limit == money(2000)
        assert state.reference_equity == money(100000)
        assert state.lock_state is RiskLockState.ACTIVE

    def test_reset_preserves_open_positions_and_clears_counters(self) -> None:
        """sheet §4 et §25 : positions heritees conservees, compteurs a zero."""
        day1 = fresh_state()
        day1 = register_order_placed(day1, order_id="a", risk_pct=D("1.0"), config=CONFIG, at=NOW)
        day1 = register_order_filled(day1, order_id="a", config=CONFIG, at=NOW)
        day1 = register_position_closed(
            day1, position_id="x", realized_pnl=money(-500), config=CONFIG, at=NOW
        )

        day2 = start_business_day(
            day1, business_date=date(2026, 8, 4), equity=EQUITY, config=CONFIG
        )

        assert day2.open_positions == 1
        assert day2.open_position_ids == ["a"]
        assert day2.new_trades_today == 0
        assert day2.closed_losses_today == 0
        assert day2.daily_realized_loss == money(0)
        # Le risque des positions heritees appartient au risque portefeuille,
        # pas au budget journalier des nouveaux trades (sheet §27).
        assert day2.daily_risk_reserved == money(0)

    def test_kill_switch_survives_the_reset(self) -> None:
        day1 = engage_kill_switch(fresh_state(), reason="incident", config=CONFIG, at=NOW)

        day2 = start_business_day(
            day1, business_date=date(2026, 8, 4), equity=EQUITY, config=CONFIG
        )

        assert day2.kill_switch_engaged is True
        assert day2.lock_state is RiskLockState.KILL_SWITCH

    def test_win_lock_does_not_survive_the_reset(self) -> None:
        day1 = register_position_closed(
            fresh_state(), position_id="w", realized_pnl=money(1500), config=CONFIG, at=NOW
        )
        assert day1.lock_state is RiskLockState.LOCKED_WIN

        day2 = start_business_day(
            day1, business_date=date(2026, 8, 4), equity=EQUITY, config=CONFIG
        )

        assert day2.lock_state is RiskLockState.ACTIVE


class TestReservations:
    def test_order_placed_reserves_risk(self) -> None:
        """sheet §30 : reservation des le placement (option stricte)."""
        state = register_order_placed(
            fresh_state(), order_id="o1", risk_pct=D("0.75"), config=CONFIG, at=NOW
        )

        assert state.daily_risk_reserved == money(750)
        assert state.new_trades_today == 1
        assert remaining_budget(state) == money(1250)

    def test_cancellation_frees_the_budget_but_keeps_the_slot(self) -> None:
        """Hypothese Q-006 : budget libere, slot de trade conserve."""
        state = register_order_placed(
            fresh_state(), order_id="o1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_cancelled(state, order_id="o1", config=CONFIG, at=NOW)

        assert state.daily_risk_reserved == money(0)
        assert state.new_trades_today == 1

    def test_filled_position_cannot_be_cancelled(self) -> None:
        state = register_order_placed(
            fresh_state(), order_id="o1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="o1", config=CONFIG, at=NOW)
        state = register_order_cancelled(state, order_id="o1", config=CONFIG, at=NOW)

        assert state.daily_risk_reserved == money(1000)
        assert state.open_positions == 1

    def test_intermediate_risk_level_is_refused(self) -> None:
        """RISK-003 : aucun pourcentage intermediaire, meme via les transitions."""
        with pytest.raises(ValueError, match="RISK-003"):
            register_order_placed(
                fresh_state(), order_id="o1", risk_pct=D("0.6"), config=CONFIG, at=NOW
            )


class TestIdempotence:
    """RISK-024 / PLAN §59 : les evenements dupliques ne comptent qu'une fois."""

    def test_duplicate_order_placement_is_ignored(self) -> None:
        state = register_order_placed(
            fresh_state(), order_id="o1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        replayed = register_order_placed(
            state, order_id="o1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )

        assert replayed == state
        assert replayed.new_trades_today == 1

    def test_duplicate_close_event_is_ignored(self) -> None:
        """Cas obligatoire « duplicate close event » (PLAN §59)."""
        state = register_order_placed(
            fresh_state(), order_id="p1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="p1", config=CONFIG, at=NOW)
        closed = register_position_closed(
            state, position_id="p1", realized_pnl=money(-1000), config=CONFIG, at=NOW
        )
        replayed = register_position_closed(
            closed, position_id="p1", realized_pnl=money(-1000), config=CONFIG, at=NOW
        )

        assert replayed == closed
        assert replayed.closed_losses_today == 1
        assert replayed.daily_realized_loss == money(1000)

    def test_duplicate_fill_is_ignored(self) -> None:
        state = register_order_placed(
            fresh_state(), order_id="p1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="p1", config=CONFIG, at=NOW)
        replayed = register_order_filled(state, order_id="p1", config=CONFIG, at=NOW)

        assert replayed == state
        assert replayed.open_positions == 1


class TestLocks:
    def test_any_closed_win_locks_the_day(self) -> None:
        """sheet §14-15 : tout gain clôture verrouille, TP atteint ou non."""
        state = register_position_closed(
            fresh_state(), position_id="w", realized_pnl=money(1), config=CONFIG, at=NOW
        )

        assert state.closed_wins_today == 1
        assert state.lock_state is RiskLockState.LOCKED_WIN

    def test_inherited_position_win_also_locks(self) -> None:
        """RISK-029 : une position heritee clôturee en gain verrouille aussi."""
        day1 = register_order_placed(
            fresh_state(), order_id="a", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        day1 = register_order_filled(day1, order_id="a", config=CONFIG, at=NOW)
        day2 = start_business_day(
            day1, business_date=date(2026, 8, 4), equity=EQUITY, config=CONFIG
        )

        day2 = register_position_closed(
            day2, position_id="a", realized_pnl=money(300), config=CONFIG, at=NOW
        )

        assert day2.lock_state is RiskLockState.LOCKED_WIN
        assert day2.open_positions == 0

    def test_first_loss_keeps_the_day_active(self) -> None:
        """sheet §16 : un premier SL laisse une seconde tentative."""
        state = register_position_closed(
            fresh_state(), position_id="l1", realized_pnl=money(-500), config=CONFIG, at=NOW
        )

        assert state.closed_losses_today == 1
        assert state.lock_state is RiskLockState.ACTIVE

    def test_second_loss_locks_the_day(self) -> None:
        state = fresh_state()
        for index in range(2):
            state = register_position_closed(
                state,
                position_id=f"l{index}",
                realized_pnl=money(-500),
                config=CONFIG,
                at=NOW,
            )

        assert state.lock_state is RiskLockState.LOCKED_TWO_LOSSES

    def test_flat_close_neither_wins_nor_loses(self) -> None:
        state = register_position_closed(
            fresh_state(), position_id="f", realized_pnl=money(0), config=CONFIG, at=NOW
        )

        assert state.closed_wins_today == 0
        assert state.closed_losses_today == 0
        assert state.lock_state is RiskLockState.ACTIVE

    def test_two_trades_lock_max_trades(self) -> None:
        state = fresh_state()
        for order in ("o1", "o2"):
            state = register_order_placed(
                state, order_id=order, risk_pct=D("0.5"), config=CONFIG, at=NOW
            )

        assert state.lock_state is RiskLockState.LOCKED_MAX_TRADES

    def test_three_open_positions_lock(self) -> None:
        state = fresh_state()
        for order in ("a", "b", "c"):
            # Positions heritees simulees : remplies sans compter comme
            # nouveaux trades (via fill direct).
            state = register_order_filled(state, order_id=order, config=CONFIG, at=NOW)

        assert state.open_positions == 3
        assert state.lock_state is RiskLockState.LOCKED_MAX_OPEN_POSITIONS

    def test_budget_below_minimum_locks(self) -> None:
        """sheet §21 : reste 0,25 % < 0,5 % -> verrou budget.

        Construit avec un seul trade initie (1 % reserve) plus une perte
        realisee de 0,75 % : les verrous de compteurs ne s'appliquent pas et
        c'est bien le budget qui verrouille.
        """
        state = register_order_placed(
            fresh_state(), order_id="a", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_position_closed(
            state, position_id="old", realized_pnl=money(-750), config=CONFIG, at=NOW
        )

        assert remaining_budget_pct(state) == D("0.25")
        assert state.lock_state is RiskLockState.LOCKED_RISK_BUDGET

    def test_two_reservations_hit_the_trade_count_lock_first(self) -> None:
        """sheet §47 : avec 2 trades inities, LOCKED_MAX_TRADES prime sur le budget."""
        state = register_order_placed(
            fresh_state(), order_id="a", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_placed(
            state, order_id="b", risk_pct=D("0.75"), config=CONFIG, at=NOW
        )

        assert remaining_budget_pct(state) == D("0.25")
        assert state.lock_state is RiskLockState.LOCKED_MAX_TRADES

    def test_kill_switch_release_restores_counter_locks(self) -> None:
        state = register_position_closed(
            fresh_state(), position_id="w", realized_pnl=money(100), config=CONFIG, at=NOW
        )
        state = engage_kill_switch(state, reason="test", config=CONFIG, at=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

        released = release_kill_switch(state, config=CONFIG, at=NOW)

        # Le verrou gagnant du jour reprend ses droits.
        assert released.lock_state is RiskLockState.LOCKED_WIN

    def test_lock_priority_kill_switch_first(self) -> None:
        state = fresh_state()
        state = register_position_closed(
            state, position_id="w", realized_pnl=money(100), config=CONFIG, at=NOW
        )
        state = engage_kill_switch(state, reason="incident", config=CONFIG, at=NOW)

        assert resolve_lock(state, config=CONFIG) is RiskLockState.KILL_SWITCH


class TestBudgetArithmetic:
    def test_realized_loss_consumes_budget(self) -> None:
        """sheet §22 : apres un SL a 1 %, il reste 1 000 EUR."""
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(-1000), config=CONFIG, at=NOW
        )

        assert state.daily_risk_reserved == money(0)
        assert state.daily_realized_loss == money(1000)
        assert remaining_budget(state) == money(1000)

    def test_win_does_not_increase_the_budget(self) -> None:
        """RISK-030 : un gain ne restaure ni n'augmente le budget du jour."""
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(2000), config=CONFIG, at=NOW
        )

        assert remaining_budget(state) == money(2000)
        assert state.daily_risk_limit == money(2000)

    def test_currency_mismatch_refused(self) -> None:
        with pytest.raises(ValueError, match="devise du PnL"):
            register_position_closed(
                fresh_state(),
                position_id="x",
                realized_pnl=Money.of(D(-100), "USD"),
                config=CONFIG,
                at=NOW,
            )
