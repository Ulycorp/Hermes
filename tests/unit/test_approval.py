"""Jetons d'approbation (PLAN section 62, MASTER section 9).

Le jeton est la frontiere de securite entre Hermes et le broker : ces tests
verifient qu'aucun champ ne peut etre modifie apres emission.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from domain.enums import Direction, OrderSide
from domain.models import ApprovalToken, Price
from domain.services.approval import (
    ApprovalError,
    verify_approval,
    verify_binding,
    verify_not_expired,
    verify_signature,
)
from tests.fixtures.execution import (
    ENTRY,
    NOW,
    OTHER_KEY,
    SIGNING_KEY,
    STOP,
    TARGET,
    make_approval,
    make_request,
)

D = Decimal


class TestSignature:
    def test_freshly_issued_token_verifies(self) -> None:
        verify_signature(make_approval(), SIGNING_KEY)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("max_quantity", D(999999)),
            ("stop", Price(D("1.0500"))),
            ("target", Price(D("1.5000"))),
            ("risk_pct", D("5.0")),
            ("entry_max", Price(D("1.2000"))),
            ("direction", Direction.SHORT),
        ],
    )
    def test_any_field_change_breaks_the_signature(self, field: str, value: object) -> None:
        """Aucun champ de liaison n'est modifiable apres emission."""
        tampered = make_approval().model_copy(update={field: value})

        with pytest.raises(ApprovalError) as excinfo:
            verify_signature(tampered, SIGNING_KEY)

        assert excinfo.value.code == "APPROVAL_SIGNATURE_INVALID"

    def test_another_key_cannot_validate(self) -> None:
        with pytest.raises(ApprovalError, match="APPROVAL_SIGNATURE_INVALID"):
            verify_signature(make_approval(secret=OTHER_KEY), SIGNING_KEY)

    def test_signature_is_deterministic_for_the_same_inputs(self) -> None:
        first = make_approval()
        second = first.model_copy()

        verify_signature(second, SIGNING_KEY)
        assert first.signature == second.signature


class TestExpiry:
    def test_valid_inside_the_window(self) -> None:
        verify_not_expired(make_approval(ttl_seconds=300), now=NOW + timedelta(seconds=299))

    def test_refused_after_expiry(self) -> None:
        token = make_approval(ttl_seconds=300)

        with pytest.raises(ApprovalError) as excinfo:
            verify_not_expired(token, now=NOW + timedelta(seconds=301))

        assert excinfo.value.code == "APPROVAL_EXPIRED"

    def test_expiry_must_follow_issuance(self) -> None:
        """Le contrat refuse une fenetre de validite vide ou inversee."""
        from pydantic import ValidationError

        payload = make_approval().model_dump()
        payload["expires_at"] = NOW - timedelta(seconds=1)

        with pytest.raises(ValidationError, match="expires_at"):
            ApprovalToken.model_validate(payload)


class TestBinding:
    def test_matching_request_passes(self) -> None:
        approval = make_approval()

        verify_binding(approval, make_request(approval))

    def test_wrong_decision_id_refused(self) -> None:
        from uuid import uuid4

        approval = make_approval()
        request = make_request(approval, decision_id=uuid4())

        with pytest.raises(ApprovalError) as excinfo:
            verify_binding(approval, request)

        assert excinfo.value.code == "APPROVAL_MISMATCH"
        assert "decision_id" in excinfo.value.detail

    def test_wrong_direction_refused(self) -> None:
        approval = make_approval()
        request = make_request(approval, side=OrderSide.SELL)

        with pytest.raises(ApprovalError, match="direction"):
            verify_binding(approval, request)

    def test_altered_stop_refused(self) -> None:
        approval = make_approval()
        request = make_request(approval, stop=Price(D("1.0700")))

        with pytest.raises(ApprovalError, match="stop"):
            verify_binding(approval, request)

    def test_quantity_above_approved_refused(self) -> None:
        approval = make_approval(max_quantity=D(100000))
        request = make_request(approval, quantity=D(100001))

        with pytest.raises(ApprovalError) as excinfo:
            verify_binding(approval, request)

        assert excinfo.value.code == "QUANTITY_ABOVE_APPROVED"

    def test_smaller_quantity_is_allowed(self) -> None:
        approval = make_approval(max_quantity=D(100000))

        verify_binding(approval, make_request(approval, quantity=D(50000)))

    def test_entry_outside_the_band_refused(self) -> None:
        approval = make_approval(entry_tolerance=D("0.0010"))
        far = Price(ENTRY.value + D("0.0020"))

        with pytest.raises(ApprovalError) as excinfo:
            verify_binding(approval, make_request(approval, requested_price=far))

        assert excinfo.value.code == "ENTRY_OUT_OF_BOUNDS"

    def test_entry_at_the_band_edge_is_accepted(self) -> None:
        approval = make_approval(entry_tolerance=D("0.0010"))
        edge = Price(ENTRY.value + D("0.0010"))

        verify_binding(approval, make_request(approval, requested_price=edge))


class TestFullVerification:
    def test_happy_path(self) -> None:
        approval = make_approval()

        verify_approval(make_request(approval), secret=SIGNING_KEY, now=NOW)

    def test_signature_checked_before_binding(self) -> None:
        """Un jeton forge est rejete meme si la requete lui correspond."""
        forged = make_approval(secret=OTHER_KEY)

        with pytest.raises(ApprovalError) as excinfo:
            verify_approval(make_request(forged), secret=SIGNING_KEY, now=NOW)

        assert excinfo.value.code == "APPROVAL_SIGNATURE_INVALID"


class TestIssuance:
    def test_entry_band_is_centred_on_the_approved_entry(self) -> None:
        token = make_approval(entry_tolerance=D("0.0010"))

        assert token.entry_min.value == ENTRY.value - D("0.0010")
        assert token.entry_max.value == ENTRY.value + D("0.0010")
        assert token.accepts_entry(ENTRY)

    def test_token_carries_the_full_binding(self) -> None:
        token = make_approval()

        assert token.pair.root == "EUR_USD"
        assert token.direction is Direction.LONG
        assert token.stop == STOP
        assert token.target == TARGET
        assert token.expires_at > token.issued_at
