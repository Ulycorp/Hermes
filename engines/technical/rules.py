"""Registre des regles techniques (phase 0, etape 0.2 — section TECH).

Meme dispositif que `engines/risk/rules.py` et `gateways/execution/rules.py` :
chaque regle du document de strategie technique porte un identifiant stable,
reutilisable dans les logs, les refus, les tests, les audits et le dashboard
(PLAN section 7).

Particularite de ce domaine : contrairement a RISK et EXEC, une partie de ces
regles n'est pas evaluee par du code mais **interpretee par Hermes**. Le
Technical Engine calcule (structure, zones, R/R, obstacles) ; l'arbitrage des
onze hard gates appartient a Hermes, avec veto du Risk Engine. Le registre
sert donc autant a citer une regle dans un raisonnement qu'a motiver un refus
automatique.

Les `enforced_by` disent qui applique reellement quoi, sans le maquiller.
La vue documentaire est `docs/architecture/business-rules-matrix.md`, tenue
synchronisee par test.
"""

from dataclasses import dataclass
from typing import Final, Literal

RuleKind = Literal["HARD_GATE", "PRINCIPLE", "PROHIBITION", "CONFIGURABLE"]

#: Qui applique la regle. `HERMES` signale une regle interpretee, pas calculee
#: — c'est une information de securite : elle ne beneficie d'aucune garantie
#: deterministe et doit etre doublee d'un controle en aval quand elle porte
#: sur le risque.
Enforcer = Literal["ENGINE", "HERMES", "RISK_ENGINE", "GATEWAY"]


@dataclass(frozen=True)
class TechnicalRule:
    rule_id: str
    statement: str
    kind: RuleKind
    enforced_by: Enforcer
    source: str


_RULES: Final[tuple[TechnicalRule, ...]] = (
    # -- Cadre general -----------------------------------------------------
    TechnicalRule(
        "TECH-001",
        "Les timeframes de reference sont Weekly, Daily, H4 et H1",
        "PRINCIPLE",
        "ENGINE",
        "technique §3",
    ),
    TechnicalRule(
        "TECH-002",
        "Un timeframe inferieur ne sert qu'a ameliorer l'execution, jamais a modifier la these",
        "PRINCIPLE",
        "HERMES",
        "technique §3",
    ),
    TechnicalRule(
        "TECH-003",
        "La structure du prix est prioritaire sur les indicateurs (Dow > zones > EMA)",
        "PRINCIPLE",
        "HERMES",
        "technique §4, §8",
    ),
    # -- Dow et swings -----------------------------------------------------
    TechnicalRule(
        "TECH-004",
        "Un swing est detecte par une regle deterministe : extremum sur N bougies avant et apres",
        "PRINCIPLE",
        "ENGINE",
        "technique §4",
    ),
    TechnicalRule(
        "TECH-005",
        "Un swing ne peut pas etre utilise avant son confirmed_at",
        "HARD_GATE",
        "ENGINE",
        "technique §4 ; MASTER §34",
    ),
    TechnicalRule(
        "TECH-006",
        "HH+HL = structure haussiere, LH+LL = baissiere, absence de progression = range",
        "PRINCIPLE",
        "ENGINE",
        "technique §4",
    ),
    # -- Zones -------------------------------------------------------------
    TechnicalRule(
        "TECH-007",
        "Une zone est un intervalle de prix, jamais une ligne exacte",
        "PRINCIPLE",
        "ENGINE",
        "technique §5",
    ),
    TechnicalRule(
        "TECH-008",
        "La largeur d'une zone est normalisee par l'ATR du timeframe",
        "CONFIGURABLE",
        "ENGINE",
        "technique §5",
    ),
    TechnicalRule(
        "TECH-009",
        "Hierarchie des zones : Weekly > Daily > H4 > H1",
        "PRINCIPLE",
        "ENGINE",
        "technique §5",
    ),
    TechnicalRule(
        "TECH-010",
        "Une zone Weekly peut bloquer un objectif pourtant valide en Daily ou H4",
        "PRINCIPLE",
        "HERMES",
        "technique §5, §6",
    ),
    TechnicalRule(
        "TECH-011",
        "Une cassure de zone se definit sur la cloture, jamais sur une meche",
        "PRINCIPLE",
        "ENGINE",
        "technique §14.2",
    ),
    # -- Espace jusqu'au TP ------------------------------------------------
    TechnicalRule(
        "TECH-012",
        "Avant toute prise de position, verifier s'il existe une zone majeure "
        "entre entree et objectif",
        "HARD_GATE",
        "HERMES",
        "technique §6",
    ),
    TechnicalRule(
        "TECH-013",
        "Une zone bloquante impose : TP reduit, attente de cassure, WAIT, ou "
        "NO_TRADE si le R/R devient insuffisant",
        "HARD_GATE",
        "HERMES",
        "technique §6",
    ),
    # -- Indicateurs -------------------------------------------------------
    TechnicalRule(
        "TECH-014",
        "Les EMA ne remplacent jamais Dow",
        "PRINCIPLE",
        "HERMES",
        "technique §7",
    ),
    TechnicalRule(
        "TECH-015",
        "L'ATR mesure la volatilite et ne donne jamais la direction",
        "PRINCIPLE",
        "HERMES",
        "technique §7, §9",
    ),
    TechnicalRule(
        "TECH-016",
        "Le RSI n'est pas une strategie autonome : filtre secondaire uniquement",
        "PRINCIPLE",
        "HERMES",
        "technique §7",
    ),
    TechnicalRule(
        "TECH-017",
        "Les regles « RSI<30 = BUY » et « RSI>70 = SELL » sont interdites comme logique autonome",
        "PROHIBITION",
        "HERMES",
        "technique §7",
    ),
    TechnicalRule(
        "TECH-018",
        "Une divergence RSI seule ne peut pas inverser une these fondamentale "
        "et structurelle forte",
        "PROHIBITION",
        "HERMES",
        "technique §7",
    ),
    TechnicalRule(
        "TECH-019",
        "Les bandes de Bollinger sont un filtre contextuel optionnel, jamais obligatoire",
        "PRINCIPLE",
        "HERMES",
        "technique §7, §11",
    ),
    TechnicalRule(
        "TECH-020",
        "Le MACD est secondaire et doit etre supprime si les tests d'ablation "
        "le montrent redondant",
        "CONFIGURABLE",
        "ENGINE",
        "technique §7",
    ),
    TechnicalRule(
        "TECH-021",
        "Le tick volume ne peut pas devenir un hard gate sans validation prealable",
        "PROHIBITION",
        "HERMES",
        "technique §7",
    ),
    # -- Chandeliers et confirmation ---------------------------------------
    TechnicalRule(
        "TECH-022",
        "Les figures de chandelier sont une couche d'execution, jamais une these",
        "PRINCIPLE",
        "HERMES",
        "technique §12",
    ),
    TechnicalRule(
        "TECH-023",
        "Une figure sur une zone pertinente vaut davantage qu'une figure isolee",
        "PRINCIPLE",
        "HERMES",
        "technique §12",
    ),
    TechnicalRule(
        "TECH-024",
        "Une figure ne declenche jamais un trade seule : une bougie de confirmation est exigee",
        "HARD_GATE",
        "ENGINE",
        "technique §13",
    ),
    TechnicalRule(
        "TECH-025",
        "Si la bougie suivante detruit la figure : WAIT ou NO_TRADE selon le contexte",
        "HARD_GATE",
        "HERMES",
        "technique §13",
    ),
    TechnicalRule(
        "TECH-026",
        "La confirmation n'utilise que des bougies cloturees",
        "HARD_GATE",
        "ENGINE",
        "technique §13 ; MASTER §34",
    ),
    # -- Stop, TP, R/R -----------------------------------------------------
    TechnicalRule(
        "TECH-027",
        "Le stop repond a « ou le scenario devient-il faux » : invalidation "
        "structurelle + buffer ATR",
        "HARD_GATE",
        "HERMES",
        "technique §17",
    ),
    TechnicalRule(
        "TECH-028",
        "Le TP s'appuie sur les zones structurelles et l'espace disponible, "
        "jamais sur un chiffre arbitraire",
        "HARD_GATE",
        "HERMES",
        "technique §18",
    ),
    TechnicalRule(
        "TECH-029",
        "Un TP n'est normalement pas place derriere une grosse zone Weekly si "
        "elle est le premier obstacle serieux",
        "PRINCIPLE",
        "HERMES",
        "technique §18",
    ),
    TechnicalRule(
        "TECH-030",
        "R/R = distance entree->TP / distance entree->stop ; le minimum de 1,5 est absolu",
        "HARD_GATE",
        "RISK_ENGINE",
        "technique §8, §16 ; sheet §21",
    ),
    # -- Les onze hard gates (technique §15) -------------------------------
    TechnicalRule(
        "TECH-031",
        "Gate 1 — Fondamental : le biais fondamental est toujours valide",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-032",
        "Gate 2 — Structure : Dow n'est pas clairement contraire au scenario",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-033",
        "Gate 3 — Zones : les zones Weekly, Daily, H4 et H1 pertinentes ont ete verifiees",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-034",
        "Gate 4 — Espace : aucune zone majeure ne rend le TP irrealiste",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-035",
        "Gate 5 — Setup : un setup reconnu existe reellement",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-036",
        "Gate 6 — Stop : le stop correspond a une invalidation structurelle",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-037",
        "Gate 7 — TP : le TP correspond a un niveau techniquement credible",
        "HARD_GATE",
        "HERMES",
        "technique §15",
    ),
    TechnicalRule(
        "TECH-038",
        "Gate 8 — R/R : R/R >= 1,5 obligatoire",
        "HARD_GATE",
        "RISK_ENGINE",
        "technique §15 ; sheet §21",
    ),
    TechnicalRule(
        "TECH-039",
        "Gate 9 — Evenement macro : pas d'evenement critique imminent incompatible",
        "HARD_GATE",
        "RISK_ENGINE",
        "technique §15 ; sheet §31",
    ),
    TechnicalRule(
        "TECH-040",
        "Gate 10 — Liquidite : spread et liquidite acceptables",
        "HARD_GATE",
        "RISK_ENGINE",
        "technique §15 ; sheet §31",
    ),
    TechnicalRule(
        "TECH-041",
        "Gate 11 — Portefeuille : exposition totale et correlations acceptables",
        "HARD_GATE",
        "RISK_ENGINE",
        "technique §15 ; sheet §28",
    ),
    # -- Decision ----------------------------------------------------------
    TechnicalRule(
        "TECH-042",
        "Un hard gate ne peut jamais etre compense par un score de qualite eleve",
        "HARD_GATE",
        "HERMES",
        "technique §15, §21",
    ),
    TechnicalRule(
        "TECH-043",
        "TRADE exige que toutes les conditions bloquantes soient validees et le signal confirme",
        "HARD_GATE",
        "HERMES",
        "technique §20",
    ),
    TechnicalRule(
        "TECH-044",
        "WAIT signifie these valide mais condition manquante ; c'est un etat actif, pas un echec",
        "PRINCIPLE",
        "HERMES",
        "technique §20 ; MASTER §1.4",
    ),
    TechnicalRule(
        "TECH-045",
        "Donnees insuffisantes -> NO_TRADE, jamais une estimation",
        "HARD_GATE",
        "HERMES",
        "technique §20 ; PLAN §151",
    ),
)

RULES: Final[dict[str, TechnicalRule]] = {rule.rule_id: rule for rule in _RULES}

#: Les onze hard gates de la strategie technique §15, dans l'ordre du document.
HARD_GATES: Final[tuple[str, ...]] = tuple(f"TECH-{index:03d}" for index in range(31, 42))


def rule(rule_id: str) -> TechnicalRule:
    """Regle par ID ; KeyError si inconnue (une faute de frappe doit casser)."""
    return RULES[rule_id]
