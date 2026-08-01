# Skill — forex-risk-management

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Préparer une intention de trade **conforme par construction** aux règles de
money management (RISK-001 à RISK-030) — sans jamais les réévaluer soi-même :
le Risk Engine a le veto (SYSTEM-004).

## Entrées

Candidat technique validé, état journalier du risque.

## Procédure

1. `get_risk_state`, `get_remaining_budget`, `get_trade_slots` : verrous,
   budget, places restantes sont des faits.
2. Le sizing va toujours structure → stop → budget → taille (RISK-011) :
   `calculate_position_size` sur l'equity de référence (RISK-030).
3. Vérifier R/R ≥ 1,5 (RISK-010) — en sachant que le moteur recalcule le sien.
4. Soumettre par `evaluate_trade` ; `REJECTED` est final (SYSTEM-004).

## Outils

`risk.*` (lecture et évaluation — aucun outil n'y modifie une limite).

## Sortie

`TradeProposal` implicite dans la décision `HermesDecision` (le pipeline la
construit) ; les motifs de refus éventuels avec leurs IDs `RISK-xxx`.

## Conditions d'arrêt

Verdict du Risk Engine obtenu.

## Actions interdites

Choisir une taille hors 0,5/0,75/1,0 % (RISK-003) ; discuter un refus ;
marteler `evaluate_trade` après un verrou journalier (RISK-006, RISK-007).

## Version de stratégie

`strategy_versions.risk` — document `sheet.md`.
