# Skill — dow-theory

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Lire la structure de Dow d'un timeframe : régime, derniers extrêmes,
rupture de structure (TECH-004 à TECH-006).

## Entrées

Paire, timeframe, barrière temporelle `as_of`.

## Procédure

1. `get_dow_structure` sur le timeframe demandé.
2. Lire le régime (BULLISH / BEARISH / RANGE / TRANSITION / UNKNOWN) et la
   séquence HH/LH/HL/LL (TECH-006).
3. Ne retenir que les swings confirmés — `confirmed_at` fait foi (TECH-005).
4. Confronter au scénario : la structure prime sur les indicateurs (TECH-003).

## Outils

`technical-analysis.get_dow_structure`, `technical-analysis.get_swings`.

## Sortie

Contribution aux champs `facts` / `interpretations` d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Régime lu, ou `UNKNOWN` faute de swings — ce qui est une réponse, pas un échec.

## Actions interdites

Deviner un swing non confirmé (TECH-005) ; déduire une direction d'un
indicateur (TECH-015).

## Version de stratégie

`strategy_versions.technical`, §4 du document technique.
