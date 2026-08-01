"""Registre des regles d'execution (phase 0, etape 0.2 — section EXEC).

Meme dispositif qu'en phase 4 pour les regles RISK : chaque refus du Gateway
porte un identifiant stable, reutilise dans les logs, les tests et l'audit.
La vue documentaire est `docs/architecture/business-rules-matrix.md`, tenue
synchronisee par test.
"""

from dataclasses import dataclass
from typing import Final, Literal

RuleKind = Literal["HARD_GATE", "CONFIGURABLE"]


@dataclass(frozen=True)
class ExecutionRule:
    rule_id: str
    statement: str
    kind: RuleKind
    source: str


_RULES: Final[tuple[ExecutionRule, ...]] = (
    ExecutionRule(
        "EXEC-001",
        "Aucune execution sans jeton d'approbation valide et signe",
        "HARD_GATE",
        "MASTER §9 ; PLAN §62",
    ),
    ExecutionRule(
        "EXEC-002",
        "Le jeton lie decision, paire, direction, entree, stop, target, taille max, expiration",
        "HARD_GATE",
        "MASTER §9 ; PLAN §62",
    ),
    ExecutionRule("EXEC-003", "Jeton expire -> refus", "HARD_GATE", "MASTER §9 ; PLAN §156"),
    ExecutionRule(
        "EXEC-004",
        "Jeton a usage unique : une approbation ne finance qu'un seul ordre",
        "HARD_GATE",
        "MASTER §9 ; PLAN §64",
    ),
    ExecutionRule(
        "EXEC-005",
        "Quantite demandee superieure a la taille maximale approuvee -> refus",
        "HARD_GATE",
        "PLAN §62",
    ),
    ExecutionRule(
        "EXEC-006", "Prix d'entree hors des contraintes du jeton -> refus", "HARD_GATE", "PLAN §62"
    ),
    ExecutionRule(
        "EXEC-007",
        "execution_request_id unique : un rejeu ne cree jamais un second ordre",
        "HARD_GATE",
        "PLAN §64 ; MASTER §30",
    ),
    ExecutionRule(
        "EXEC-008",
        "client_order_id unique, transmis au broker pour idempotence de bout en bout",
        "HARD_GATE",
        "PLAN §64",
    ),
    ExecutionRule(
        "EXEC-009",
        "Seul l'Execution Gateway appelle les outils broker d'ecriture",
        "HARD_GATE",
        "MASTER §22 ; §8.6",
    ),
    ExecutionRule(
        "EXEC-010",
        "Aucune ecriture broker si le mode operationnel ne l'autorise pas (OBSERVE, SHADOW)",
        "HARD_GATE",
        "FONCTIONNEMENT §42",
    ),
    ExecutionRule(
        "EXEC-011",
        "En DEMO_MANUAL_APPROVAL, une confirmation humaine explicite est exigee",
        "HARD_GATE",
        "FONCTIONNEMENT §42 ; PLAN §132",
    ),
    ExecutionRule(
        "EXEC-012",
        "Reponse broker perdue : aucun rejeu, marquage pour reconciliation",
        "HARD_GATE",
        "PLAN §64-65",
    ),
    ExecutionRule(
        "EXEC-013",
        "Incoherence local/broker a la reconciliation -> kill switch",
        "HARD_GATE",
        "PLAN §65, §136 ; MASTER §24",
    ),
    ExecutionRule(
        "EXEC-014",
        "Un stop ne peut jamais etre eloigne via une modification",
        "HARD_GATE",
        "sheet §34 (RISK-014) ; PLAN §97",
    ),
    ExecutionRule(
        "EXEC-015",
        "Aucune augmentation de taille : pas de pyramiding via le Gateway",
        "HARD_GATE",
        "sheet §35 (RISK-013)",
    ),
    ExecutionRule(
        "EXEC-016", "Cloture idempotente : aucune double cloture", "HARD_GATE", "PLAN §98"
    ),
    ExecutionRule(
        "EXEC-017",
        "Slippage au-dela de la bande approuvee -> kill switch",
        "HARD_GATE",
        "MASTER §24 ; sheet §31",
    ),
    ExecutionRule(
        "EXEC-018",
        "Cle de signature absente -> aucune execution possible",
        "HARD_GATE",
        "MASTER §9, §23",
    ),
    ExecutionRule(
        "EXEC-019",
        "Broker en environnement non DEMO -> aucune execution",
        "HARD_GATE",
        "MASTER §1.5 ; PLAN §150",
    ),
    ExecutionRule(
        "EXEC-020",
        "Toute execution et tout refus sont journalises et persistes",
        "HARD_GATE",
        "MASTER §25, §30",
    ),
)

RULES: Final[dict[str, ExecutionRule]] = {rule.rule_id: rule for rule in _RULES}


def rule(rule_id: str) -> ExecutionRule:
    """Regle par ID ; KeyError si inconnue (une faute de frappe doit casser)."""
    return RULES[rule_id]
