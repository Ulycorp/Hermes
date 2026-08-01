"""Jetons d'approbation signes (PLAN section 62, MASTER section 9).

    « Une requete d'execution sans `approval_token` valide doit etre
      refusee. »

Le jeton est emis par le Risk Engine apres approbation, et verifie par
l'Execution Gateway. La signature est un HMAC-SHA256 sur une chaine
canonique explicite : Hermes ne peut ni forger un jeton, ni modifier un seul
de ses champs sans invalider la signature.

La chaine canonique est construite champ par champ, dans un ordre fige — pas
par serialisation automatique : un changement d'ordre de champs Pydantic ne
doit jamais changer silencieusement ce qui est signe.
"""

import hashlib
import hmac
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from pydantic import SecretStr

from domain.enums import Direction
from domain.models import ApprovalToken, ExecutionRequest, Pair, Price

#: Version du format signe. Toute evolution de la chaine canonique doit
#: l'incrementer : deux versions ne produisent pas la meme signature.
SIGNATURE_FORMAT = "v1"


class ApprovalError(Exception):
    """Jeton invalide, expire, deja utilise ou non concordant."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _canonical_payload(
    *,
    approval_id: UUID,
    decision_id: UUID,
    evaluation_id: UUID,
    pair: Pair,
    direction: Direction,
    max_quantity: Decimal,
    entry_min: Price,
    entry_max: Price,
    stop: Price,
    target: Price,
    risk_pct: Decimal,
    issued_at: datetime,
    expires_at: datetime,
) -> str:
    """Chaine signee, ordre fige et explicite."""
    return "|".join(
        [
            SIGNATURE_FORMAT,
            str(approval_id),
            str(decision_id),
            str(evaluation_id),
            str(pair),
            direction.value,
            str(max_quantity),
            str(entry_min.value),
            str(entry_max.value),
            str(stop.value),
            str(target.value),
            str(risk_pct),
            issued_at.isoformat(),
            expires_at.isoformat(),
        ]
    )


def sign_payload(payload: str, secret: SecretStr) -> str:
    """HMAC-SHA256 hexadecimal de la chaine canonique."""
    return hmac.new(
        secret.get_secret_value().encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def issue_approval(
    *,
    decision_id: UUID,
    evaluation_id: UUID,
    pair: Pair,
    direction: Direction,
    max_quantity: Decimal,
    entry: Price,
    stop: Price,
    target: Price,
    risk_pct: Decimal,
    issued_at: datetime,
    ttl_seconds: int,
    entry_tolerance: Decimal,
    secret: SecretStr,
) -> ApprovalToken:
    """Emet un jeton signe (appele par le Risk Engine apres approbation).

    `entry_tolerance` borne la bande d'entree autour du prix approuve : un
    fill trop eloigne change le R/R et le risque reellement pris, donc
    l'autorisation ne le couvre pas (MASTER section 9 : « une modification
    importante impose une nouvelle validation »).
    """
    approval_id = uuid4()
    expires_at = issued_at + timedelta(seconds=ttl_seconds)
    entry_min = Price(entry.value - entry_tolerance)
    entry_max = Price(entry.value + entry_tolerance)

    payload = _canonical_payload(
        approval_id=approval_id,
        decision_id=decision_id,
        evaluation_id=evaluation_id,
        pair=pair,
        direction=direction,
        max_quantity=max_quantity,
        entry_min=entry_min,
        entry_max=entry_max,
        stop=stop,
        target=target,
        risk_pct=risk_pct,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    return ApprovalToken(
        approval_id=approval_id,
        decision_id=decision_id,
        evaluation_id=evaluation_id,
        pair=pair,
        direction=direction,
        max_quantity=max_quantity,
        entry_min=entry_min,
        entry_max=entry_max,
        stop=stop,
        target=target,
        risk_pct=risk_pct,
        issued_at=issued_at,
        expires_at=expires_at,
        signature=sign_payload(payload, secret),
    )


def verify_signature(token: ApprovalToken, secret: SecretStr) -> None:
    """Verifie la signature en temps constant.

    Raises:
        ApprovalError: `APPROVAL_SIGNATURE_INVALID` si le jeton a ete forge
            ou modifie apres emission.
    """
    expected = sign_payload(
        _canonical_payload(
            approval_id=token.approval_id,
            decision_id=token.decision_id,
            evaluation_id=token.evaluation_id,
            pair=token.pair,
            direction=token.direction,
            max_quantity=token.max_quantity,
            entry_min=token.entry_min,
            entry_max=token.entry_max,
            stop=token.stop,
            target=token.target,
            risk_pct=token.risk_pct,
            issued_at=token.issued_at,
            expires_at=token.expires_at,
        ),
        secret,
    )
    if not hmac.compare_digest(expected, token.signature):
        raise ApprovalError("APPROVAL_SIGNATURE_INVALID", "signature du jeton non concordante")


def verify_not_expired(token: ApprovalToken, *, now: datetime) -> None:
    """Raises: ApprovalError `APPROVAL_EXPIRED`."""
    if now > token.expires_at:
        raise ApprovalError(
            "APPROVAL_EXPIRED",
            f"jeton expire depuis {token.expires_at.isoformat()}",
        )


def verify_binding(token: ApprovalToken, request: ExecutionRequest) -> None:
    """Verifie que la requete correspond exactement a ce qui a ete approuve.

    Raises:
        ApprovalError: `APPROVAL_MISMATCH`, `QUANTITY_ABOVE_APPROVED` ou
            `ENTRY_OUT_OF_BOUNDS` selon le premier ecart constate.
    """
    expected_direction = Direction.LONG if request.side.value == "BUY" else Direction.SHORT
    mismatches: list[str] = []
    if token.decision_id != request.decision_id:
        mismatches.append("decision_id")
    if token.approval_id != request.approval.approval_id:
        mismatches.append("approval_id")
    if token.pair != request.pair:
        mismatches.append("pair")
    if token.direction is not expected_direction:
        mismatches.append("direction")
    if token.stop.value != request.stop.value:
        mismatches.append("stop")
    if token.target.value != request.target.value:
        mismatches.append("target")
    if mismatches:
        raise ApprovalError(
            "APPROVAL_MISMATCH",
            "champs non concordants : " + ", ".join(mismatches),
        )

    if request.quantity > token.max_quantity:
        raise ApprovalError(
            "QUANTITY_ABOVE_APPROVED",
            f"quantite {request.quantity} superieure au maximum approuve {token.max_quantity}",
        )

    if not token.accepts_entry(request.requested_price):
        raise ApprovalError(
            "ENTRY_OUT_OF_BOUNDS",
            f"entree {request.requested_price} hors de la bande approuvee "
            f"[{token.entry_min}, {token.entry_max}]",
        )


def verify_approval(request: ExecutionRequest, *, secret: SecretStr, now: datetime) -> None:
    """Verification complete : signature, expiration, concordance.

    L'usage unique est garanti par la base (contrainte d'unicite sur
    `approval_id`), pas ici : seule la base peut trancher une course entre
    deux requetes concurrentes.
    """
    verify_signature(request.approval, secret)
    verify_not_expired(request.approval, now=now)
    verify_binding(request.approval, request)
