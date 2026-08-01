# Skill — trade-review

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Soumettre le dossier complet au contradicteur avant tout TRADE autonome
(PLAN §86, MASTER §4.4).

## Entrées

Dossier : analyses fondamentale, technique, portefeuille, décision envisagée,
Morning Brief et plan conditionnel du jour.

## Procédure

1. Déléguer au Review Agent avec le dossier complet.
2. Lire chaque objection avec sa sévérité — BLOCKING / WARNING / INFO.
3. Réexaminer la décision à la lumière du rapport : maintenir, amender ou
   retirer. Le rapport revient à Hermes ; Hermes décide (SYSTEM-001).

### Couche day trading

4. Le dossier transmis contient de quoi vérifier les contrôles de routine :
   appartenance à la watchlist (ROUTINE-005, RISK-042), fenêtre d'entrée
   (ROUTINE-009, ROUTINE-010), blackout (ROUTINE-016), temps avant le flat
   (ROUTINE-012), driver du jour, veto de biais (ROUTINE-025), triangulation
   des croix (ROUTINE-024), tier de liquidité (ROUTINE-023), spread
   (TECH-040), régulateur (ROUTINE-028) et setup intraday.
5. Une objection de routine est **BLOCKING par nature** : un hard gate ne se
   compense pas (TECH-042). Si le reviewer signale une fenêtre fermée ou un
   blackout, l'issue est `WAIT` avec la condition de réouverture, ou
   `NO_TRADE` journalisé (ROUTINE-031).
6. La revue prend du temps : la lancer assez tôt pour que la confirmation et
   l'entry lock soient encore devant (ROUTINE-011).

## Outils

Via le Review Agent : lecture large (marché, macro, technique, portefeuille,
risk, broker-read), dont `risk.evaluate_session_gate`.

## Sortie

`ReviewReport` (`schemas/review_report.schema.json`), joint au dossier de
décision.

## Conditions d'arrêt

Rapport reçu. Review Agent en échec → analyse incomplète → jamais TRADE
(SYSTEM-026).

## Actions interdites

Sauter la revue avant un TRADE autonome (PLAN §86) ; demander au reviewer
d'approuver — il objecte, il n'approuve pas ; requalifier en WARNING une
objection portant sur un hard gate de routine (TECH-042).

## Version de stratégie

Les versions du dossier (`strategy_versions.*`), routine comprise.
