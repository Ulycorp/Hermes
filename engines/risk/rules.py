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
        "Reset journalier deterministe sur la journee logique du calendrier ; "
        "positions ouvertes preservees",
        "CONFIGURABLE",
        "sheet.md §4 ; PLAN-ENRICHISSEMENT §11.2",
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
    RiskRule(
        "RISK-033",
        "Session asiatique : risque plafonne a 0,5 %",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.3",
    ),
    RiskRule(
        "RISK-034",
        "Vendredi : risque de base reduit d'un cran (1,0 -> 0,75 -> 0,5 -> 0,5)",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.4",
    ),
    RiskRule(
        "RISK-035",
        "Biais de fond oppose : veto SOFT plafonne a 0,5 %, veto HARD refuse le trade",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.5, §6.3",
    ),
    RiskRule(
        "RISK-036",
        "Regulateur : 30 trades et borne superieure de l'IC bootstrap < 0 -> risque divise par 2",
        "CONFIGURABLE",
        "PLAN-ENRICHISSEMENT §11.6, §17.2",
    ),
    RiskRule(
        "RISK-037",
        "Regulateur : 40 trades et borne superieure toujours < 0 -> arret et revue",
        "CONFIGURABLE",
        "PLAN-ENRICHISSEMENT §11.6, §17.2",
    ),
    RiskRule(
        "RISK-038",
        "Sous l'echantillon minimal, le regulateur reste NORMAL : aucune conclusion "
        "sur trop peu de trades",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §17.2",
    ),
    RiskRule(
        "RISK-039",
        "Le risque final garde sa valeur exacte (0,75 x 0,5 = 0,375 %) ; seule la "
        "taille de position est arrondie aux contraintes du broker",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.6",
    ),
    RiskRule(
        "RISK-040",
        "A l'instant du reset, open_positions doit valoir 0 ; sinon FLAT_VIOLATION et kill switch",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.8",
    ),
    RiskRule(
        "RISK-041",
        "Onze controles de session evalues avant approbation ; tous les motifs de refus "
        "sont rendus, pas seulement le premier",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.7",
    ),
    RiskRule(
        "RISK-042",
        "Toute entree posterieure au Morning Brief cite morning_brief_id, watchlist_entry_id "
        "et conditional_plan_id ; seule exception, un evenement critique asiatique avant le brief",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §7.8",
    ),
    RiskRule(
        "RISK-043",
        "Tier de liquidite 3 exclu ; un tier inconnu est traite comme non tradable",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §6.12",
    ),
    RiskRule(
        "RISK-044",
        "Croix incoherente avec ses deux jambes -> refus",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §6.11",
    ),
    RiskRule(
        "RISK-045",
        "Tous les compteurs journaliers utilisent la journee logique du calendrier "
        "(23h00 Europe/Paris), jamais une heure UTC propre au moteur",
        "HARD_GATE",
        "PLAN-ENRICHISSEMENT §11.2",
    ),
    RiskRule(
        "RISK-046",
        "Marge minimale exigee avant l'entry lock et avant le flat obligatoire",
        "PENDING",
        "PLAN-ENRICHISSEMENT §11.7, §14.1",
    ),
)

RULES: Final[dict[str, RiskRule]] = {rule.rule_id: rule for rule in _RULES}


def rule(rule_id: str) -> RiskRule:
    """Regle par ID ; KeyError si inconnue (une faute de frappe doit casser)."""
    return RULES[rule_id]
