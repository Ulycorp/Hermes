"""Portfolio Engine : agregation d'exposition (sheet section 28, regle 19).

    « LONG EUR/USD = EUR +, USD - »

Le MVP n'a pas de matrice de correlation : il agrege l'exposition par devise.
Ces tests fixent la regle et les proprietes qui en decoulent.
"""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domain.enums import Direction
from domain.models import Pair
from engines.portfolio import (
    ExposureLeg,
    ExposureRelation,
    NotionalLeg,
    gross_currency_exposure,
    leg_exposure,
    net_currency_exposure,
    notional_exposure,
    relation_between,
    shared_currencies,
)

D = Decimal
EUR_USD = Pair("EUR_USD")
GBP_USD = Pair("GBP_USD")
EUR_GBP = Pair("EUR_GBP")
USD_JPY = Pair("USD_JPY")


def leg(pair: Pair, direction: Direction, weight: str = "1.0") -> ExposureLeg:
    return ExposureLeg(pair=pair, direction=direction, weight=D(weight))


class TestSignConvention:
    def test_long_buys_the_base_and_sells_the_quote(self) -> None:
        assert leg_exposure(leg(EUR_USD, Direction.LONG, "0.5")) == {
            "EUR": D("0.5"),
            "USD": D("-0.5"),
        }

    def test_short_is_the_exact_mirror(self) -> None:
        assert leg_exposure(leg(EUR_USD, Direction.SHORT, "0.5")) == {
            "EUR": D("-0.5"),
            "USD": D("0.5"),
        }


class TestAggregation:
    def test_a_shared_currency_accumulates(self) -> None:
        """LONG EUR/USD + LONG GBP/USD = un short USD double."""
        exposures = net_currency_exposure(
            [leg(EUR_USD, Direction.LONG), leg(GBP_USD, Direction.LONG)]
        )

        assert exposures == {"EUR": D(1), "GBP": D(1), "USD": D(-2)}

    def test_opposite_legs_cancel(self) -> None:
        exposures = net_currency_exposure(
            [leg(EUR_USD, Direction.LONG), leg(EUR_USD, Direction.SHORT)]
        )

        assert exposures == {"EUR": D(0), "USD": D(0)}

    def test_gross_exposure_never_cancels(self) -> None:
        """Le net peut etre nul alors que le portefeuille est bien engage."""
        legs = [leg(EUR_USD, Direction.LONG), leg(EUR_USD, Direction.SHORT)]

        assert gross_currency_exposure(legs) == {"EUR": D(2), "USD": D(2)}

    def test_currencies_are_sorted_for_reproducibility(self) -> None:
        exposures = net_currency_exposure(
            [leg(USD_JPY, Direction.LONG), leg(EUR_GBP, Direction.LONG)]
        )

        assert list(exposures) == ["EUR", "GBP", "JPY", "USD"]

    def test_an_empty_portfolio_has_no_exposure(self) -> None:
        assert net_currency_exposure([]) == {}

    @given(
        weight=st.decimals(min_value=D("0.1"), max_value=D(1000), places=2),
        direction=st.sampled_from(list(Direction)),
    )
    def test_a_single_leg_is_always_balanced(self, weight: Decimal, direction: Direction) -> None:
        """Propriete : une jambe seule n'expose jamais net le portefeuille."""
        exposures = net_currency_exposure([ExposureLeg(EUR_USD, direction, weight)])

        assert sum(exposures.values()) == 0


class TestNotional:
    def test_the_quote_leg_uses_the_price(self) -> None:
        """Acheter 100 000 EUR/USD a 1,08 = long 100 000 EUR, short 108 000 USD."""
        exposures = notional_exposure([NotionalLeg(EUR_USD, Direction.LONG, D(100000), D("1.08"))])

        assert exposures == {"EUR": D(100000), "USD": D(-108000)}

    def test_an_invalid_price_is_refused(self) -> None:
        with pytest.raises(ValueError, match="prix invalide"):
            notional_exposure([NotionalLeg(EUR_USD, Direction.LONG, D(1), D(0))])


class TestRelations:
    def test_two_pairs_sharing_a_currency_in_the_same_sense_reinforce(self) -> None:
        relation = relation_between(leg(EUR_USD, Direction.LONG), leg(GBP_USD, Direction.LONG))

        assert relation is ExposureRelation.REINFORCING

    def test_the_same_pairs_in_opposite_senses_offset(self) -> None:
        relation = relation_between(leg(EUR_USD, Direction.LONG), leg(GBP_USD, Direction.SHORT))

        assert relation is ExposureRelation.OFFSETTING

    def test_pairs_without_a_common_currency_are_independent(self) -> None:
        relation = relation_between(
            leg(EUR_USD, Direction.LONG), leg(Pair("AUD_NZD"), Direction.LONG)
        )

        assert relation is ExposureRelation.INDEPENDENT

    def test_two_shared_currencies_of_opposite_signs_are_mixed(self) -> None:
        """LONG EUR/USD et LONG EUR/GBP partagent EUR (meme sens)... et pas USD."""
        relation = relation_between(leg(EUR_USD, Direction.LONG), leg(EUR_GBP, Direction.SHORT))

        assert relation is ExposureRelation.OFFSETTING

    def test_shared_currencies_are_sorted(self) -> None:
        assert shared_currencies(EUR_USD, GBP_USD) == ("USD",)
        assert shared_currencies(EUR_USD, EUR_USD) == ("EUR", "USD")

    def test_a_zero_weight_says_nothing_about_direction(self) -> None:
        relation = relation_between(leg(EUR_USD, Direction.LONG, "0"), leg(GBP_USD, Direction.LONG))

        assert relation is ExposureRelation.INDEPENDENT


class TestRiskEngineSharesTheRule:
    def test_the_risk_engine_reads_the_same_exposure(self) -> None:
        """Une seule implementation de sheet section 28, pas deux qui derivent."""
        from uuid import uuid4

        from domain.models import (
            OpenPositionRisk,
            PortfolioContext,
            Price,
            StrategyVersionSet,
            TradeProposal,
        )
        from engines.risk.evaluate import _currency_exposures

        portfolio = PortfolioContext(
            open_positions=1,
            open_position_risks=[
                OpenPositionRisk(
                    position_id="p1",
                    pair=GBP_USD,
                    direction=Direction.LONG,
                    risk_pct=D("0.75"),
                )
            ],
        )
        proposal = TradeProposal(
            decision_id=uuid4(),
            pair=EUR_USD,
            direction=Direction.LONG,
            entry=Price(D("1.0820")),
            stop=Price(D("1.0770")),
            target=Price(D("1.0920")),
            strategy_versions=StrategyVersionSet(
                fundamental="1.0.0", technical="1.0.0", risk="1.0.0"
            ),
        )

        from_risk = _currency_exposures(portfolio, proposal, D("1.0"))
        from_engine = net_currency_exposure(
            [leg(GBP_USD, Direction.LONG, "0.75"), leg(EUR_USD, Direction.LONG, "1.0")]
        )

        assert from_risk == from_engine
        assert from_risk["USD"] == D("-1.75")
