"""Registre des regles metier du Risk Engine (phase 0, etape 0.2).

Chaque regle porte un ID stable `RISK-xxx`, reutilise dans les refus, les
logs, les tests et le futur dashboard. La source de verite reste
`docs/strategie/sheet.md` ; ce registre n'en est que l'index executable, et
`docs/architecture/business-rules-matrix.md` la vue documentaire (un test
verifie que les deux restent synchronises).

`kind` :
- HARD_GATE   : jamais compensable, jamais configurable au-dela des bornes ;
- CONFIGURABLE: le mecanisme est impose, la valeur initiale est a calibrer ;
- PENDING     : regle imposee mais dont la valeur doit etre fixee avant le
  reel (le moteur l'applique seulement si elle est configuree).
"""

from dataclasses import dataclass
from typing import Final, Literal

RuleKind = Literal["HARD_GATE", "CONFIGURABLE", "PENDING"]


@dataclass(frozen=True)
class RiskRule:
    rule_id: str
    statement: str
    kind: RuleKind
    source: str


_RULES: Final[tuple[RiskRule, ...]] = (
    RiskRule(
        "RISK-001",
        "Risque journalier maximal = 2 % de l'equity de reference",
        "HARD_GATE",
        "sheet.md §2, §5",
    ),
    RiskRule(
        "RISK-002", "Risque par trade entre 0,5 % et 1,0 % maximum", "HARD_GATE", "sheet.md §2, §6"
    ),
    RiskRule(
        "RISK-003",
        "Trois niveaux de risque seulement : 0,5 / 0,75 / 1,0 % — aucun intermediaire",
        "HARD_GATE",
        "sheet.md §7 ; PLAN §49",
    ),
    RiskRule(
        "RISK-004",
        "Maximum 2 nouveaux trades inities par jour, independamment du budget restant",
        "HARD_GATE",
        "sheet.md §2, §12, §23",
    ),
    RiskRule(
        "RISK-005",
        "Maximum 3 positions ouvertes simultanement, positions heritees comprises",
        "HARD_GATE",
        "sheet.md §2, §13, §25",
    ),
    RiskRule(
        "RISK-006",
        "Tout trade clôture gagnant verrouille la journee (aucune nouvelle position)",
        "HARD_GATE",
        "sheet.md §2, §14-15, §24",
    ),
    RiskRule(
        "RISK-007",
        "Apres un premier stop-loss, un second trade reste possible",
        "HARD_GATE",
        "sheet.md §16",
    ),
    RiskRule(
        "RISK-008",
        "Deux pertes clôturees dans la journee verrouillent la journee",
        "HARD_GATE",
        "sheet.md §2, §17",
    ),
    RiskRule(
        "RISK-009",
        "Budget restant < risque minimal (0,5 %) -> aucun nouveau trade",
        "HARD_GATE",
        "sheet.md §21, §46",
    ),
    RiskRule(
        "RISK-010",
        "R/R recalcule par le moteur ; < 1,5 -> refus immediat ; geometrie incoherente -> refus",
        "HARD_GATE",
        "sheet.md §40 ; PLAN §51",
    ),
    RiskRule(
        "RISK-011",
        "Le stop determine la taille, jamais l'inverse ; taille arrondie vers le bas",
        "HARD_GATE",
        "sheet.md §11 ; MASTER §10",
    ),
    RiskRule(
        "RISK-012",
        "Sizing depuis l'equity de reference du debut de journee, fixe jusqu'au reset",
        "HARD_GATE",
        "sheet.md §3",
    ),
    RiskRule(
        "RISK-013",
        "Ni martingale, ni averaging down, ni pyramiding, ni revenge sizing",
        "HARD_GATE",
        "sheet.md §35-37",
    ),
    RiskRule(
        "RISK-014",
        "Un stop ne peut jamais etre deplace dans le sens d'une augmentation du risque initial",
        "HARD_GATE",
        "sheet.md §34",
    ),
    RiskRule(
        "RISK-015",
        "Evenement macro critique imminent -> refus ou reduction, selon politique configuree",
        "CONFIGURABLE",
        "sheet.md §33",
    ),
    RiskRule(
        "RISK-016",
        "Spread superieur au seuil configure de la paire -> refus",
        "CONFIGURABLE",
        "sheet.md §32",
    ),
    RiskRule(
        "RISK-017",
        "Marge de securite de slippage integree au sizing",
        "CONFIGURABLE",
        "sheet.md §31",
    ),
    RiskRule(
        "RISK-018",
        "Exposition agregee par devise ; concentration excessive -> refus",
        "PENDING",
        "sheet.md §28-29 ; PLAN §57",
    ),
    RiskRule(
        "RISK-019",
        "Plafond de risque portefeuille global, distinct du budget journalier",
        "PENDING",
        "sheet.md §27",
    ),
    RiskRule(
        "RISK-020",
        "Un ordre pending reserve son risque des le placement ; l'annulation le libere",
        "HARD_GATE",
        "sheet.md §30",
    ),
    RiskRule(
        "RISK-021",
        "Kill switch engage -> aucun nouveau trade jusqu'a validation explicite",
        "HARD_GATE",
        "sheet.md §57",
    ),
    RiskRule(
        "RISK-022",
        "Score de qualite -> NO_TRADE / 0,5 / 0,75 / 1,0 selon bandes configurables",
        "CONFIGURABLE",
        "sheet.md §9",
    ),
    RiskRule(
        "RISK-023",
        "Aucun endpoint ni option de contournement des limites (override interdit)",
        "HARD_GATE",
        "sheet.md §1, §48, §58.20 ; PLAN §58",
    ),
    RiskRule(
        "RISK-024",
        "Evenements dupliques ignores : compteurs et budget idempotents",
        "HARD_GATE",
        "PLAN §59 ; MASTER §30",
    ),
    RiskRule("RISK-025", "Proposition expiree refusee", "HARD_GATE", "PLAN §156"),
    RiskRule(
        "RISK-026",
        "Donnees d'analyse trop anciennes refusees lorsque l'age maximal est configure",
        "CONFIGURABLE",
        "PLAN §157",
    ),
    RiskRule(
        "RISK-027",
        "Incoherence entre l'etat du moteur et le portefeuille declare -> refus et kill switch",
        "HARD_GATE",
        "sheet.md §57 ; PLAN §59",
    ),
    RiskRule(
        "RISK-028",
        "Reset journalier deterministe a heure fixe UTC ; positions ouvertes preservees",
        "CONFIGURABLE",
        "sheet.md §4",
    ),
    RiskRule(
        "RISK-029",
        "Toute clôture en gain compte pour le verrou, y compris une position heritee",
        "HARD_GATE",
        "sheet.md §14-15",
    ),
    RiskRule(
        "RISK-030",
        "Le budget journalier n'augmente jamais en cours de journee (gains latents ignores)",
        "HARD_GATE",
        "sheet.md §3",
    ),
    RiskRule(
        "RISK-031",
        "Une modification ou une cloture ne porte que sur une position existante et ouverte",
        "HARD_GATE",
        "PLAN §97-98",
    ),
    RiskRule(
        "RISK-032",
        "Une position de quantite incoherente ne peut etre ni modifiee ni cloturee",
        "HARD_GATE",
        "PLAN §98",
    ),
)

RULES: Final[dict[str, RiskRule]] = {rule.rule_id: rule for rule in _RULES}


def rule(rule_id: str) -> RiskRule:
    """Regle par ID ; KeyError si inconnue (une faute de frappe doit casser)."""
    return RULES[rule_id]
