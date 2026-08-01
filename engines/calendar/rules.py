"""Registre des regles de routine day trading (`ROUTINE-xxx`).

Sixieme domaine de `docs/architecture/business-rules-matrix.md`, apres FUND,
TECH, RISK, EXEC et SYSTEM. Il existe pour une raison precise : les regles de
la routine ne sont ni fondamentales, ni techniques, ni des plafonds de risque
— ce sont des contraintes **d'horloge et de discipline**, et les ranger dans
un domaine existant les rendrait introuvables.

La source de verite reste `docs/strategie/routine_quotidienne_daytrading.md`
et `docs/strategie/ameliorations_daytrading.md` ; ce registre en est l'index
executable, synchronise avec la matrice par test.

`kind` reprend la convention du registre RISK :
- HARD_GATE    : jamais compensable, meme par un setup parfait ;
- CONFIGURABLE : le mecanisme est impose, la valeur initiale est a calibrer ;
- PENDING      : regle imposee dont la valeur doit etre fixee avant le reel.
"""

from dataclasses import dataclass
from typing import Final, Literal

RuleKind = Literal["HARD_GATE", "CONFIGURABLE", "PENDING"]


@dataclass(frozen=True)
class RoutineRule:
    rule_id: str
    statement: str
    kind: RuleKind
    source: str


_RULES: Final[tuple[RoutineRule, ...]] = (
    RoutineRule(
        "ROUTINE-001",
        "La journee de trading court de 23h00 Europe/Paris a 22h59:59 le lendemain",
        "HARD_GATE",
        "routine §23h00 ; plan §3.4",
    ),
    RoutineRule(
        "ROUTINE-002",
        "Les horaires se calculent avec le fuseau Europe/Paris, jamais un offset UTC fixe",
        "HARD_GATE",
        "plan §3.8",
    ),
    RoutineRule(
        "ROUTINE-003",
        "Une anomalie constatee au reset de 23h00 place la journee suivante en NO_TRADE par defaut",
        "HARD_GATE",
        "routine §23h00",
    ),
    RoutineRule(
        "ROUTINE-004",
        "Le Morning Brief est produit entre 07h00 et 08h00 et valide par Hermes avant Londres",
        "HARD_GATE",
        "routine §07h00 ; plan §7.2",
    ),
    RoutineRule(
        "ROUTINE-005",
        "La watchlist du jour contient 3 a 6 paires maximum",
        "HARD_GATE",
        "routine §07h00 point 7 ; plan §4.6",
    ),
    RoutineRule(
        "ROUTINE-006",
        "La watchlist ne change en journee que si un evenement majeur change le driver du jour",
        "HARD_GATE",
        "routine §07h00 ; plan §7.6",
    ),
    RoutineRule(
        "ROUTINE-007",
        "Toute entree posterieure a 08h00 cite son morning_brief_id, watchlist_entry_id "
        "et conditional_plan_id",
        "HARD_GATE",
        "plan §7.8",
    ),
    RoutineRule(
        "ROUTINE-008",
        "Aucune entree entre 08h00 et 09h00 : le premier mouvement de l'open est un piege",
        "HARD_GATE",
        "routine §08h00 ; plan §3.6",
    ),
    RoutineRule(
        "ROUTINE-009",
        "Fenetres d'entree EUR/GBP/CHF 09h00-17h30, USD/CAD 14h00-21h30, "
        "JPY/AUD/NZD 01h00-09h00 puis 09h00-17h00",
        "HARD_GATE",
        "ameliorations §II.5 ; plan §3.7",
    ),
    RoutineRule(
        "ROUTINE-010",
        "Une paire n'est tradable que dans l'intersection des fenetres de ses deux devises, "
        "plus l'overlap 14h30-17h30",
        "HARD_GATE",
        "plan §3.7",
    ),
    RoutineRule(
        "ROUTINE-011",
        "Aucune nouvelle entree apres 21h30 (entry lock global)",
        "HARD_GATE",
        "routine §21h30 ; plan §12.13",
    ),
    RoutineRule(
        "ROUTINE-012",
        "Flat obligatoire a 22h45 : toutes positions et ordres en attente fermes, sans exception",
        "HARD_GATE",
        "routine §21h30-22h45 ; plan §12.14",
    ),
    RoutineRule(
        "ROUTINE-013",
        "Le vendredi, entry lock a 17h00 et flat a 21h00",
        "HARD_GATE",
        "routine §regles transversales ; plan §12.16",
    ),
    RoutineRule(
        "ROUTINE-014",
        "Le vendredi, le risque de base est reduit d'un cran (1,0 -> 0,75 -> 0,5 -> 0,5)",
        "HARD_GATE",
        "plan §11.4",
    ),
    RoutineRule(
        "ROUTINE-015",
        "Session asiatique : risque plafonne a 0,5 % et setups de qualite maximale uniquement",
        "HARD_GATE",
        "ameliorations §I.4 ; plan §11.3",
    ),
    RoutineRule(
        "ROUTINE-016",
        "Blackout autour de chaque publication : aucune entree sur les devises concernees, "
        "meme sur un setup parfait",
        "HARD_GATE",
        "ameliorations §I.2 ; plan §10.3",
    ),
    RoutineRule(
        "ROUTINE-017",
        "Le blackout se calcule depuis le timestamp reel du calendrier, jamais un horaire typique",
        "HARD_GATE",
        "plan §5.3, §10.2",
    ),
    RoutineRule(
        "ROUTINE-018",
        "Hermes ne trade jamais le spike : l'entree post-news se fait sur pullback ou retest",
        "HARD_GATE",
        "ameliorations §I.2 ; plan §10.1",
    ),
    RoutineRule(
        "ROUTINE-019",
        "Un jour de FOMC, aucune nouvelle entree USD apres 19h00 et aucune execution le soir meme",
        "CONFIGURABLE",
        "routine §20h00-21h30 ; plan §10.7",
    ),
    RoutineRule(
        "ROUTINE-020",
        "Time stop : echeance = min(ouverture + 6-8 h, fin de session du setup, flat obligatoire)",
        "CONFIGURABLE",
        "ameliorations §II.6 ; plan §14.1",
    ),
    RoutineRule(
        "ROUTINE-021",
        "Aucune prolongation d'une position au-dela du flat obligatoire",
        "HARD_GATE",
        "plan §14.2",
    ),
    RoutineRule(
        "ROUTINE-022",
        "A 23h00, open_positions doit valoir 0 ; sinon FLAT_VIOLATION et kill switch",
        "HARD_GATE",
        "plan §11.8",
    ),
    RoutineRule(
        "ROUTINE-023",
        "Les exotiques (tier 3) sont exclues : seuls les tiers 1 et 2 sont tradables",
        "HARD_GATE",
        "ameliorations §I.5a ; plan §6.12",
    ),
    RoutineRule(
        "ROUTINE-024",
        "Une croix incoherente avec ses deux jambes produit un warning fort ou un NO_TRADE",
        "HARD_GATE",
        "ameliorations §I.5b ; plan §6.11",
    ),
    RoutineRule(
        "ROUTINE-025",
        "Le biais de fond ne declenche jamais un trade : veto SOFT plafonne a 0,5 %, "
        "veto HARD refuse",
        "HARD_GATE",
        "ameliorations §I.3 ; plan §6.3",
    ),
    RoutineRule(
        "ROUTINE-026",
        "Le biais de fond est mis a jour hebdomadairement, jamais en cours de semaine",
        "HARD_GATE",
        "ameliorations §I.3 ; plan §17.5",
    ),
    RoutineRule(
        "ROUTINE-027",
        "Ecart de pricing sous le seuil (~10 pb) : NO_EDGE, score plafonne ou NO_TRADE",
        "CONFIGURABLE",
        "ameliorations §I.6 ; plan §6.6",
    ),
    RoutineRule(
        "ROUTINE-028",
        "Regulateur statistique : esperance sur 30 trades significativement negative "
        "-> risque divise par 2",
        "CONFIGURABLE",
        "ameliorations §III.2 ; plan §17.2",
    ),
    RoutineRule(
        "ROUTINE-029",
        "Regulateur statistique : esperance sur 40 trades toujours negative -> arret et revue",
        "CONFIGURABLE",
        "ameliorations §III.2 ; plan §17.2",
    ),
    RoutineRule(
        "ROUTINE-030",
        "Le risque final peut descendre a 0,25 % apres application des multiplicateurs",
        "HARD_GATE",
        "plan §11.6",
    ),
    RoutineRule(
        "ROUTINE-031",
        "Tout refus d'entree est journalise avec son code (NO_TRADE journalise)",
        "HARD_GATE",
        "routine §22h45 ; plan §4.9, §16.2",
    ),
    RoutineRule(
        "ROUTINE-032",
        "La revue hebdomadaire du vendredi met a jour le biais de fond et les "
        "statistiques segmentees",
        "HARD_GATE",
        "routine §variation hebdo ; plan §17.5",
    ),
    RoutineRule(
        "ROUTINE-033",
        "Une session ou une paire n'est coupee qu'apres un echantillon suffisant",
        "PENDING",
        "plan §17.4",
    ),
    RoutineRule(
        "ROUTINE-034",
        "Le range asiatique se calcule de 01h00 a 08h00 Paris et se finalise a 08h00",
        "HARD_GATE",
        "ameliorations §II.2 ; plan §9.3",
    ),
    RoutineRule(
        "ROUTINE-035",
        "Le PDH/PDL se calcule sur la journee ouvree precedente, week-end saute",
        "HARD_GATE",
        "ameliorations §II.2 ; plan §9.2",
    ),
    RoutineRule(
        "ROUTINE-036",
        "Une donnee critique absente produit ANALYSIS_DEGRADED, jamais une valeur plausible",
        "HARD_GATE",
        "plan §5.6",
    ),
)

#: Index par identifiant.
ROUTINE_RULES: Final[dict[str, RoutineRule]] = {rule.rule_id: rule for rule in _RULES}


def routine_rule(rule_id: str) -> RoutineRule:
    """Regle par identifiant. Leve `KeyError` si l'ID n'existe pas."""
    return ROUTINE_RULES[rule_id]


__all__ = ["ROUTINE_RULES", "RoutineRule", "RuleKind", "routine_rule"]
