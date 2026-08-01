# Skill — event-risk

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Vérifier le gate 9 : aucun événement macro critique imminent incompatible
avec le scénario (TECH-039).

## Entrées

Paire, horizon du trade envisagé.

## Procédure

1. `get_economic_calendar` sur la fenêtre à venir pour les deux devises.
2. Qualifier l'importance des publications et leur proximité.
3. Événement critique imminent → recommander WAIT (le passer) ou NO_TRADE ;
   le Risk Engine re-vérifie ce gate de son côté (RISK-015).

## Outils

`macro-data.get_economic_calendar`, `macro-data.get_release`.

## Sortie

Contribution aux `risks` et au champ `imminent_high_impact_event` de la
proposition.

## Conditions d'arrêt

Fenêtre balayée. Si le calendrier répond `SOURCE_UNAVAILABLE`, le dire :
l'absence de calendrier n'est pas l'absence d'événement (SYSTEM-007).

## Actions interdites

Supposer qu'aucun événement n'existe faute de source ; trader « à travers »
une publication critique.

## Version de stratégie

`strategy_versions.fundamentale`, §10 ; `sheet.md` §31 pour le gate.
