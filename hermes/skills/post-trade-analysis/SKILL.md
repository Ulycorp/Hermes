# Skill — post-trade-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Reconstruire un trade clôturé et qualifier le **processus**, pas seulement le
résultat (MASTER §4.5). Un bon trade perdant existe ; un mauvais trade gagnant
aussi.

## Entrées

Position clôturée, décision d'origine, analyses d'origine, historique de prix.

## Procédure

1. Reconstruire la chronologie : thèse → setup → décision → exécution → sortie.
2. Qualifier chaque étape avec le vocabulaire imposé : CORRECT/PARTIAL/WRONG,
   GOOD/EARLY/LATE/BAD, GOOD/TOO_TIGHT/TOO_WIDE...
3. Séparer ce qui a fonctionné, échoué, et ce qui était imprévisible.
4. Émettre des leçons **candidates** : `OBSERVATION`, jamais une règle — un
   trade ne change jamais une stratégie (SYSTEM-017).

## Outils

`portfolio.*`, `market-data.get_historical_data`, `technical-analysis.*`
(relecture au moment des faits, `as_of` d'époque — SYSTEM-019).

## Sortie

`PostTradeReport` (`schemas/post_trade_report.schema.json`).

## Conditions d'arrêt

Rapport rendu. Déclencheur : toute clôture (câblé en phase 11).

## Actions interdites

Juger la qualité par le seul PnL ; promouvoir une leçon au-delà
d'`OBSERVATION` (SYSTEM-016) ; réécrire l'histoire avec des données
postérieures (SYSTEM-020).

## Version de stratégie

Les versions enregistrées avec le trade (SYSTEM-024).
