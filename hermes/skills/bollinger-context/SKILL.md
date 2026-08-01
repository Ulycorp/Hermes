# Skill — bollinger-context

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Utiliser les bandes de Bollinger comme contexte — compression, pullback,
excès — jamais comme signal autonome (TECH-019).

## Entrées

Paire, timeframe, scénario en cours.

## Procédure

1. `get_bollinger` : bandes, largeur, percentile, squeeze.
2. Un squeeze signale une consolidation propice à la continuation (setup
   14.4 du document) ; un excès hors bande invite à ne pas courir le prix.
3. Toujours subordonner cette lecture à Dow et aux zones (TECH-003).

## Outils

`technical-analysis.get_bollinger`, `technical-analysis.get_atr`.

## Sortie

Contribution aux `interpretations` d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Contexte qualifié ; `None` pendant le warmup est une réponse valide.

## Actions interdites

Trader à contre-courant sur le seul contact d'une bande ; faire de Bollinger
un hard gate — il est optionnel (TECH-019).

## Version de stratégie

`strategy_versions.technical`, §11 du document technique.
