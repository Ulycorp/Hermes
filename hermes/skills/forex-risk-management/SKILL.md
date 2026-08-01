# Skill — forex-risk-management

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Préparer une intention de trade **conforme par construction** aux règles de
money management (RISK-001 à RISK-046) — sans jamais les réévaluer soi-même :
le Risk Engine a le veto (SYSTEM-004).

## Entrées

Candidat technique validé, état de la journée de trading, session courante.

## Procédure

1. `get_risk_state`, `get_remaining_budget`, `get_trade_slots` : verrous,
   budget, places restantes sont des faits.
2. Le sizing va toujours structure → stop → budget → taille (RISK-011) :
   `calculate_position_size` sur l'equity de référence (RISK-030).
3. Vérifier R/R ≥ 1,5 (RISK-010) — en sachant que le moteur recalcule le sien.
4. Soumettre par `evaluate_trade` ; `REJECTED` est final (SYSTEM-004).

### Couche day trading

5. Tous les compteurs suivent la **journée de Paris** (23h00 → 22h59:59,
   ROUTINE-001, RISK-045), jamais un jour calendaire UTC : lire les bornes
   dans `get_trading_day_state`, ne pas les calculer.
6. Le risque de base passe par les **multiplicateurs** avant d'être proposé :
   session asiatique plafonnée à 0,5 % (ROUTINE-015, RISK-033), vendredi
   réduit d'un cran (ROUTINE-014, RISK-034), veto de biais de fond `SOFT`
   plafonné / `HARD` refusé (ROUTINE-025, RISK-035).
7. Le résultat est quantifié vers le bas sur 0,25 / 0,5 / 0,75 / 1,0 % ; sous
   0,25 %, il n'y a pas de trade (ROUTINE-030, RISK-039).
8. Lire l'état du **régulateur statistique** : risque divisé par deux
   (ROUTINE-028, RISK-036), arrêt et revue (ROUTINE-029, RISK-037), ou
   `NORMAL` sous l'échantillon minimal (RISK-038).
9. Vérifier la marge de temps : entrer sans place pour respirer avant l'entry
   lock ou le flat n'est pas un trade, c'est une contrainte (ROUTINE-011,
   ROUTINE-012, RISK-046) — skills `session-trading-gates` et
   `daily-flat-protocol`.

## Outils

`risk.*` (lecture et évaluation — aucun outil n'y modifie une limite), dont
`get_trading_day_state`, `get_statistical_regulator`, `evaluate_session_gate`.

## Sortie

`TradeProposal` implicite dans la décision `HermesDecision` (le pipeline la
construit) ; les motifs de refus éventuels avec leurs IDs `RISK-xxx` et
`ROUTINE-xxx`.

## Conditions d'arrêt

Verdict du Risk Engine obtenu.

## Actions interdites

Choisir une taille hors 0,25/0,5/0,75/1,0 % (RISK-003, RISK-039) ; appliquer
soi-même un multiplicateur pour « compenser » un plafond ; discuter un refus ;
marteler `evaluate_trade` après un verrou journalier (RISK-006, RISK-008).

## Version de stratégie

`strategy_versions.risk` — document `sheet.md` ; couche day trading :
`strategy_versions.routine`.
