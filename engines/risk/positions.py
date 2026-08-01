"""Evaluation Risk d'une modification ou d'une cloture (PLAN sections 97-98).

    « ModificationProposal -> Risk re-evaluation -> Gateway » (section 97)
    « Le Risk Engine peut autoriser la fermeture sans restriction de risque
      similaire a une ouverture, mais doit verifier : position existe,
      quantity coherente, aucune duplication. » (section 98)

Fonctions pures, sans etat, sans horloge : `(proposition, position) ->
verdict`. Le Gateway conserve **ses propres** controles (EXEC-014, EXEC-016) :
la meme regle est verifiee deux fois, a deux endroits independants. Ce n'est
pas de la redondance inutile — c'est la meme logique que les deux couches de
permissions MCP : une erreur dans l'une est rattrapee par l'autre.

Asymetrie voulue entre les deux evaluations : une modification peut
**augmenter** le risque (stop eloigne) et doit donc etre gardee strictement ;
une cloture ne peut que le reduire, et n'est refusee que si elle est
impossible ou dupliquee.
"""

from decimal import Decimal

from domain.enums import PositionState
from domain.models import (
    CloseProposal,
    ModificationProposal,
    Position,
    PositionVerdict,
)
from engines.risk.sizing import stop_modification_allowed
from engines.risk.versions import RISK_ENGINE_VERSION

APPROVED_MODIFICATION = "MODIFICATION_ALLOWED"
APPROVED_CLOSURE = "CLOSURE_ALLOWED"

#: code de refus -> regle metier violee.
CODE_TO_RULE: dict[str, str] = {
    "POSITION_NOT_FOUND": "RISK-031",
    "POSITION_NOT_OPEN": "RISK-031",
    "STOP_WIDENING_REFUSED": "RISK-014",
    "INVALID_QUANTITY": "RISK-032",
    "TARGET_CROSSES_ENTRY": "RISK-010",
}


def _refuse(proposal_id: object, position_id: object, codes: list[str]) -> PositionVerdict:
    return PositionVerdict(
        proposal_id=proposal_id,
        position_id=position_id,
        approved=False,
        reason=codes[0],
        rejected_codes=codes,
        failed_rules=sorted({CODE_TO_RULE[code] for code in codes if code in CODE_TO_RULE}),
        engine_version=RISK_ENGINE_VERSION,
    )


def evaluate_modification(
    proposal: ModificationProposal, position: Position | None
) -> PositionVerdict:
    """Autorise ou refuse une modification de stop / objectif.

    Le controle central est RISK-014 : « un stop ne peut jamais etre deplace
    dans le sens qui augmente le risque initial ». Rapprocher, mettre a
    break-even ou suivre le prix restent permis.
    """
    codes: list[str] = []

    if position is None:
        return _refuse(proposal.proposal_id, proposal.position_id, ["POSITION_NOT_FOUND"])
    if position.state is not PositionState.OPEN:
        codes.append("POSITION_NOT_OPEN")

    if proposal.new_stop is not None and position.stop is not None:
        allowed = stop_modification_allowed(
            direction=position.direction,
            initial_stop=position.stop,
            new_stop=proposal.new_stop,
        )
        if not allowed:
            codes.append("STOP_WIDENING_REFUSED")

    # Un objectif place du mauvais cote de l'entree transformerait le trade
    # en perte garantie : la geometrie reste verifiee (RISK-010).
    if proposal.new_target is not None and position.filled_entry is not None:
        entry = position.filled_entry.value
        target = proposal.new_target.value
        crosses = target <= entry if position.direction.value == "LONG" else target >= entry
        if crosses:
            codes.append("TARGET_CROSSES_ENTRY")

    if codes:
        return _refuse(proposal.proposal_id, proposal.position_id, codes)
    return PositionVerdict(
        proposal_id=proposal.proposal_id,
        position_id=proposal.position_id,
        approved=True,
        reason=APPROVED_MODIFICATION,
        engine_version=RISK_ENGINE_VERSION,
    )


def evaluate_closure(proposal: CloseProposal, position: Position | None) -> PositionVerdict:
    """Autorise ou refuse une cloture (PLAN section 98).

    Aucune contrainte de budget : fermer reduit toujours le risque. Les trois
    verifications du document sont structurelles — existence, quantite
    coherente, absence de duplication.
    """
    if position is None:
        return _refuse(proposal.proposal_id, proposal.position_id, ["POSITION_NOT_FOUND"])

    codes: list[str] = []
    if position.state is not PositionState.OPEN:
        # Couvre la duplication : une position deja cloturee ou en cours de
        # cloture ne se referme pas.
        codes.append("POSITION_NOT_OPEN")
    if position.quantity <= Decimal(0):
        codes.append("INVALID_QUANTITY")

    if codes:
        return _refuse(proposal.proposal_id, proposal.position_id, codes)
    return PositionVerdict(
        proposal_id=proposal.proposal_id,
        position_id=proposal.position_id,
        approved=True,
        reason=APPROVED_CLOSURE,
        engine_version=RISK_ENGINE_VERSION,
    )


__all__ = [
    "APPROVED_CLOSURE",
    "APPROVED_MODIFICATION",
    "CODE_TO_RULE",
    "evaluate_closure",
    "evaluate_modification",
]
