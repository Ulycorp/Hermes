"""Types de base du domaine (PLAN sections 4 et 16)."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from domain.models.common import Money, Pair, Price, UtcDatetime


class _Stamped(BaseModel):
    at: UtcDatetime


class TestPair:
    def test_canonical_form(self) -> None:
        pair = Pair("EUR_USD")

        assert pair.base == "EUR"
        assert pair.quote == "USD"
        assert str(pair) == "EUR_USD"

    @pytest.mark.parametrize("raw", ["eur/usd", "EUR-USD", " eur_usd "])
    def test_accepted_input_forms_are_normalised(self, raw: str) -> None:
        assert Pair(raw) == Pair("EUR_USD")

    @pytest.mark.parametrize("raw", ["EURUSD", "EUR_US", "EUR_USDX", ""])
    def test_invalid_forms_are_refused(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            Pair(raw)

    def test_identical_currencies_refused(self) -> None:
        with pytest.raises(ValidationError):
            Pair("EUR_EUR")

    def test_is_hashable_and_serialises_as_string(self) -> None:
        pair = Pair.of("gbp", "jpy")

        assert {pair: 1}[Pair("GBP_JPY")] == 1
        assert pair.model_dump_json() == '"GBP_JPY"'


class TestPrice:
    def test_uses_decimal_not_float(self) -> None:
        price = Price(Decimal("1.08205"))

        assert isinstance(price.value, Decimal)
        assert price.value == Decimal("1.08205")

    @pytest.mark.parametrize("raw", ["0", "-1.0"])
    def test_non_positive_refused(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            Price(Decimal(raw))

    def test_non_finite_refused(self) -> None:
        with pytest.raises(ValidationError):
            Price(Decimal("NaN"))

    def test_distance_is_exact(self) -> None:
        entry = Price(Decimal("1.0820"))
        stop = Price(Decimal("1.0770"))

        # Une soustraction en float donnerait 0.004999999999999893.
        assert entry.distance_to(stop) == Decimal("0.0050")


class TestMoney:
    def test_addition_requires_same_currency(self) -> None:
        with pytest.raises(ValueError, match="devises incompatibles"):
            Money.of(Decimal(10), "EUR") + Money.of(Decimal(10), "USD")

    def test_arithmetic_is_exact(self) -> None:
        total = Money.of("0.1", "EUR") + Money.of("0.2", "EUR")

        assert total.amount == Decimal("0.3")

    def test_negative_amount_allowed_for_realised_loss(self) -> None:
        assert Money.of("-750.00", "EUR").amount < 0

    @pytest.mark.parametrize("currency", ["eur", "EURO", "E"])
    def test_currency_must_be_iso4217(self, currency: str) -> None:
        with pytest.raises(ValidationError):
            Money.of(Decimal(1), currency)


class TestUtcDatetime:
    def test_naive_datetime_refused(self) -> None:
        with pytest.raises(ValidationError):
            _Stamped(at=datetime(2026, 8, 1, 15, 0))  # noqa: DTZ001

    def test_offset_datetime_is_normalised_to_utc(self) -> None:
        paris = timezone(timedelta(hours=2))

        stamped = _Stamped(at=datetime(2026, 8, 1, 17, 0, tzinfo=paris))

        assert stamped.at == datetime(2026, 8, 1, 15, 0, tzinfo=UTC)
        assert stamped.at.tzinfo == UTC
