# Skill — forex-technical-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Évaluer l'état technique d'une paire et qualifier un setup :
`TRADE_CANDIDATE`, `WAIT` ou `INVALID` (TECH-001 à TECH-045).

## Entrées

Paire, biais fondamental courant, setup suivi le cas échéant, déclencheur.

## Procédure

1. Charger le biais fondamental (gate 1, TECH-031).
2. Demander le snapshot technique multi-timeframes (`get_technical_snapshot`).
3. Inspecter Dow (TECH-003, TECH-032), puis les zones W1/D1/H4/H1 (TECH-033).
4. Inspecter les indicateurs — EMA, ATR, RSI, Bollinger — à leur place :
   jamais au-dessus de la structure (TECH-014 à TECH-019).
5. Inspecter figure et bougie de confirmation (TECH-024, TECH-026).
6. Valider l'espace jusqu'au TP avec `evaluate_setup_metrics` (TECH-012, TECH-013).
7. Construire le candidat : entrée, stop structurel (TECH-027), TP crédible
   (TECH-028), R/R calculé (TECH-030), les onze gates passés en revue.

## Outils

`technical-analysis.*`, `market-data.*` (lecture seule).

## Sortie

`TechnicalAnalysis` (`schemas/technical_analysis.schema.json`).

## Conditions d'arrêt

Verdict rendu ; ou donnée manquante → `INVALID` motivé (TECH-045).

## Actions interdites

Recalculer un indicateur hors des outils (PLAN §84) ; compenser un gate par
un score (TECH-042) ; produire une décision TRADE (SYSTEM-001).

## Version de stratégie

`strategy_versions.technical` — document `strategie_analyse_technique_forex_hermes.md`.
