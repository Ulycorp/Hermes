# Skill — trade-review

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Soumettre le dossier complet au contradicteur avant tout TRADE autonome
(PLAN §86, MASTER §4.4).

## Entrées

Dossier : analyses fondamentale, technique, portefeuille, décision envisagée.

## Procédure

1. Déléguer au Review Agent avec le dossier complet.
2. Lire chaque objection avec sa sévérité — BLOCKING / WARNING / INFO.
3. Réexaminer la décision à la lumière du rapport : maintenir, amender ou
   retirer. Le rapport revient à Hermes ; Hermes décide (SYSTEM-001).

## Outils

Via le Review Agent : lecture large (marché, macro, technique, portefeuille,
risk, broker-read).

## Sortie

`ReviewReport` (`schemas/review_report.schema.json`), joint au dossier de
décision.

## Conditions d'arrêt

Rapport reçu. Review Agent en échec → analyse incomplète → jamais TRADE
(SYSTEM-026).

## Actions interdites

Sauter la revue avant un TRADE autonome (PLAN §86) ; demander au reviewer
d'approuver — il objecte, il n'approuve pas.

## Version de stratégie

Les trois versions du dossier (`strategy_versions.*`).
