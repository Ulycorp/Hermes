"""Gestion autonome des positions (phase 10 — PLAN sections 93-98).

Critere de sortie (MASTER section 45) : « cycle complet d'une position sans
intervention humaine ». Deux volets testes ici : le suivi (mesures, MAE/MFE)
et les re-evaluations Risk des modifications et clotures.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from apps.position_monitor import InMemoryExcursionStore, PositionMonitor
from domain.enums import Direction
from domain.models import (
    CloseProposal,
    ModificationProposal,
    PositionExcursion,
    Price,
)
from engines.portfolio import (
    proximity,
    r_multiple,
    signed_move,
    unrealized_pnl,
    update_excursion,
)
from engines.risk import evaluate_closure, evaluate_modification
from infrastructure.events import InMemoryEventRepository
from infrastructure.monitoring import InMemorySnapshotRepository, time_in_trade
from tests.fixtures.execution import NOW
from tests.fixtures.execution import Harness as ExecutionHarness
from tests.fixtures.mcp import make_position

D = Decimal
ENTRY = Price(D("1.0800"))
STOP = Price(D("1.0750"))
TARGET = Price(D("1.0900"))


class TestExcursionMath:
    def test_a_long_move_up_is_favorable(self) -> None:
        assert signed_move(ENTRY, Price(D("1.0850")), Direction.LONG) == D("0.0050")

    def test_a_short_move_up_is_adverse(self) -> None:
        assert signed_move(ENTRY, Price(D("1.0850")), Direction.SHORT) == D("-0.0050")

    def test_the_r_multiple_uses_the_initial_risk(self) -> None:
        # Risque = 50 pips ; le prix a parcouru 100 pips en faveur -> 2R.
        assert r_multiple(ENTRY, Price(D("1.0900")), STOP, Direction.LONG) == 2

    def test_without_a_stop_there_is_no_r(self) -> None:
        """Approximer R sans stop serait inventer le risque initial."""
        assert r_multiple(ENTRY, Price(D("1.0900")), None, Direction.LONG) is None

    def test_mae_and_mfe_accumulate_and_never_shrink(self) -> None:
        excursion = PositionExcursion()
        excursion = update_excursion(
            excursion,
            entry=ENTRY,
            mark=Price(D("1.0770")),
            stop=STOP,
            direction=Direction.LONG,
            at=NOW,
        )
        excursion = update_excursion(
            excursion,
            entry=ENTRY,
            mark=Price(D("1.0880")),
            stop=STOP,
            direction=Direction.LONG,
            at=NOW + timedelta(hours=1),
        )
        # Un retour vers l'entree ne doit rien effacer.
        excursion = update_excursion(
            excursion,
            entry=ENTRY,
            mark=ENTRY,
            stop=STOP,
            direction=Direction.LONG,
            at=NOW + timedelta(hours=2),
        )

        assert excursion.mae == D("0.0030")
        assert excursion.mfe == D("0.0080")
        assert excursion.mae_at == NOW
        assert excursion.mfe_at == NOW + timedelta(hours=1)

    def test_excursions_are_expressed_in_r_when_a_stop_exists(self) -> None:
        excursion = update_excursion(
            PositionExcursion(),
            entry=ENTRY,
            mark=Price(D("1.0900")),
            stop=STOP,
            direction=Direction.LONG,
            at=NOW,
        )

        assert excursion.mfe_r == 2

    @given(
        moves=st.lists(
            st.decimals(min_value=D("1.05"), max_value=D("1.11"), places=4),
            min_size=1,
            max_size=20,
        )
    )
    def test_excursions_are_monotonic_whatever_the_order(self, moves: list[Decimal]) -> None:
        """Propriete : l'ordre d'arrivee n'influence pas les extremes."""
        forward = PositionExcursion()
        backward = PositionExcursion()
        for index, value in enumerate(moves):
            forward = update_excursion(
                forward,
                entry=ENTRY,
                mark=Price(value),
                stop=STOP,
                direction=Direction.LONG,
                at=NOW + timedelta(minutes=index),
            )
        for index, value in enumerate(reversed(moves)):
            backward = update_excursion(
                backward,
                entry=ENTRY,
                mark=Price(value),
                stop=STOP,
                direction=Direction.LONG,
                at=NOW + timedelta(minutes=index),
            )

        assert forward.mae == backward.mae
        assert forward.mfe == backward.mfe

    def test_proximity_is_zero_when_moving_away_from_the_level(self) -> None:
        # Long : le prix monte, il s'eloigne du stop qui est en dessous.
        assert proximity(ENTRY, Price(D("1.0850")), STOP) == 0

    def test_proximity_reaches_one_at_the_level(self) -> None:
        assert proximity(ENTRY, STOP, STOP) == 1

    def test_unrealized_pnl_is_in_quote_currency(self) -> None:
        assert unrealized_pnl(ENTRY, Price(D("1.0850")), D(100000), Direction.LONG) == D("500.00")

    def test_time_in_trade_never_goes_negative(self) -> None:
        assert time_in_trade(NOW, NOW - timedelta(hours=1)) == 0


class TestPositionMonitor:
    async def test_a_snapshot_is_recorded_for_each_open_position(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        snapshots = InMemorySnapshotRepository()

        from tests.fixtures.mcp import build_harness

        mcp = await build_harness()
        monitor = PositionMonitor(
            harness.repository, mcp.candles, InMemoryEventRepository(), snapshots=snapshots
        )

        report = await monitor.run_once(now=NOW)

        assert report.positions == 1
        assert report.snapshots_written == 1
        assert len(snapshots) == 1

    async def test_a_position_without_price_is_declared_not_invented(self) -> None:
        """Sans prix, on ne produit pas un instantane approximatif."""
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)

        class EmptyCandles:
            async def fetch_latest(self, pair, timeframe, *, as_of, limit):
                return []

        monitor = PositionMonitor(
            harness.repository,
            EmptyCandles(),
            InMemoryEventRepository(),  # type: ignore[arg-type]
        )

        report = await monitor.run_once(now=NOW)

        assert report.snapshots_written == 0
        assert len(report.unpriced) == 1

    async def test_the_monitor_publishes_no_event(self) -> None:
        """PLAN section 95 : « approche du stop » n'est pas un declencheur.

        Le catalogue d'evenements de MASTER section 14 est ferme ; en inventer
        un ajouterait un reveil que la strategie n'a pas demande.
        """
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        events = InMemoryEventRepository()

        from tests.fixtures.mcp import build_harness

        mcp = await build_harness()
        monitor = PositionMonitor(harness.repository, mcp.candles, events)

        await monitor.run_once(now=NOW)

        assert len(events) == 0

    async def test_excursions_persist_across_cycles(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        store = InMemoryExcursionStore()

        from tests.fixtures.mcp import build_harness

        mcp = await build_harness()
        monitor = PositionMonitor(
            harness.repository, mcp.candles, InMemoryEventRepository(), excursions=store
        )

        first = await monitor.run_once(now=NOW)
        second = await monitor.run_once(now=NOW + timedelta(hours=1))

        assert first.health[0].excursion is not None
        # Le second tour repart de l'excursion accumulee, pas de zero.
        assert second.health[0].excursion.mfe >= first.health[0].excursion.mfe

    async def test_a_position_without_stop_is_flagged(self) -> None:
        harness = ExecutionHarness()
        position = make_position().model_copy(update={"stop": None, "target": None})
        await harness.repository.insert_position(position)

        from tests.fixtures.mcp import build_harness

        mcp = await build_harness()
        monitor = PositionMonitor(harness.repository, mcp.candles, InMemoryEventRepository())

        report = await monitor.run_once(now=NOW)

        assert "POSITION_WITHOUT_STOP" in report.health[0].warnings


class TestModificationEvaluation:
    def test_tightening_a_stop_is_allowed(self) -> None:
        position = make_position()
        proposal = ModificationProposal(position_id=position.id, new_stop=Price(D("1.0780")))

        verdict = evaluate_modification(proposal, position)

        assert verdict.approved is True

    def test_widening_a_stop_is_refused(self) -> None:
        """RISK-014 : jamais dans le sens qui augmente le risque initial."""
        position = make_position()  # LONG, stop 1.0700
        proposal = ModificationProposal(position_id=position.id, new_stop=Price(D("1.0600")))

        verdict = evaluate_modification(proposal, position)

        assert verdict.approved is False
        assert verdict.failed_rules == ["RISK-014"]

    def test_a_short_position_mirrors_the_rule(self) -> None:
        position = make_position(direction=Direction.SHORT).model_copy(
            update={"stop": Price(D("1.0900")), "filled_entry": Price(D("1.0800"))}
        )
        proposal = ModificationProposal(position_id=position.id, new_stop=Price(D("1.1000")))

        verdict = evaluate_modification(proposal, position)

        assert verdict.approved is False

    def test_an_unknown_position_is_refused(self) -> None:
        proposal = ModificationProposal(position_id=uuid4(), new_stop=Price(D("1.08")))

        verdict = evaluate_modification(proposal, None)

        assert verdict.approved is False
        assert verdict.failed_rules == ["RISK-031"]

    def test_a_closed_position_cannot_be_modified(self) -> None:
        position = make_position(closed=True, realized=D(100))
        proposal = ModificationProposal(position_id=position.id, new_stop=Price(D("1.0780")))

        verdict = evaluate_modification(proposal, position)

        assert verdict.approved is False
        assert "RISK-031" in verdict.failed_rules

    def test_a_target_on_the_wrong_side_is_refused(self) -> None:
        """RISK-010 : un objectif derriere l'entree garantit une perte."""
        position = make_position()  # LONG, entree 1.0800
        proposal = ModificationProposal(position_id=position.id, new_target=Price(D("1.0700")))

        verdict = evaluate_modification(proposal, position)

        assert verdict.approved is False
        assert "RISK-010" in verdict.failed_rules

    def test_an_empty_proposal_is_impossible_to_build(self) -> None:
        with pytest.raises(ValueError, match="proposition vide"):
            ModificationProposal(position_id=uuid4())

    def test_no_quantity_field_exists(self) -> None:
        """RISK-013 : le pyramidage n'est pas exprimable dans le contrat."""
        assert "quantity" not in ModificationProposal.model_fields
        assert "size" not in ModificationProposal.model_fields


class TestClosureEvaluation:
    def test_closing_an_open_position_is_allowed(self) -> None:
        """Fermer reduit toujours le risque : aucune contrainte de budget."""
        position = make_position()
        verdict = evaluate_closure(CloseProposal(position_id=position.id), position)

        assert verdict.approved is True

    def test_closing_twice_is_refused(self) -> None:
        """PLAN section 98 : « aucune duplication »."""
        position = make_position(closed=True, realized=D(100))

        verdict = evaluate_closure(CloseProposal(position_id=position.id), position)

        assert verdict.approved is False
        assert "RISK-031" in verdict.failed_rules

    def test_an_unknown_position_is_refused(self) -> None:
        verdict = evaluate_closure(CloseProposal(position_id=uuid4()), None)

        assert verdict.approved is False

    def test_a_zero_quantity_position_is_refused(self) -> None:
        """PLAN section 98 : « quantity coherente »."""
        position = make_position(quantity=D(0))

        verdict = evaluate_closure(CloseProposal(position_id=position.id), position)

        assert verdict.approved is False
        assert "RISK-032" in verdict.failed_rules

    def test_a_locked_day_does_not_prevent_closing(self) -> None:
        """Un verrou journalier bloque les ouvertures, jamais les sorties."""
        position = make_position()

        verdict = evaluate_closure(CloseProposal(position_id=position.id), position)

        assert verdict.approved is True
