# Skill — forex-technical-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Évaluer l'état technique d'une paire et qualifier un setup :
`TRADE_CANDIDATE`, `WAIT` ou `INVALID` (TECH-001 à TECH-045), dans la journée
et la session en cours.

## Entrées

Paire, biais fondamental et driver du jour, setup suivi le cas échéant,
déclencheur, session courante et temps restant avant le flat.

## Procédure

1. Charger le biais fondamental et le driver du jour (gate 1, TECH-031).
2. Demander le snapshot technique multi-timeframes (`get_technical_snapshot`).
3. Inspecter Dow (TECH-003, TECH-032), puis les zones W1/D1/H4/H1 (TECH-033).
4. Inspecter les indicateurs — EMA, ATR, RSI, Bollinger — à leur place :
   jamais au-dessus de la structure (TECH-014 à TECH-019).
5. Inspecter figure et bougie de confirmation (TECH-024, TECH-026).
6. Valider l'espace jusqu'au TP avec `evaluate_setup_metrics` (TECH-012, TECH-013).
7. Construire le candidat : entrée, stop structurel (TECH-027), TP crédible
   (TECH-028), R/R calculé (TECH-030), les onze gates passés en revue.

### Couche day trading

8. La chaîne d'échelles est **contexte Daily → structure H4 → setup H1 →
   confirmation M15**. La confirmation M15 ne remplace jamais la structure
   (TECH-003) et n'utilise que des bougies clôturées (TECH-026).
9. Le stop se dimensionne sur l'**ATR H1** : trop serré au regard du bruit
   horaire, le setup est refusé plutôt que rétréci (TECH-027, TECH-036).
10. Superposer la carte des niveaux intraday — PDH/PDL, range asiatique,
    high/low de session, VWAP (skills `intraday-level-map`, `session-vwap`,
    `asia-range-setups`) : ils comptent comme obstacles avant le TP
    (TECH-012, TECH-034).
11. Situer le candidat dans le temps : session, fenêtre d'entrée de la paire
    (ROUTINE-009, ROUTINE-010) et **temps restant avant l'entry lock et le
    flat** (ROUTINE-011, ROUTINE-012). Un objectif qui exige plus de temps que
    la journée n'en offre n'est pas un objectif crédible (TECH-028).

## Outils

`technical-analysis.*`, `market-data.*` (lecture seule), dont
`get_intraday_map`, `get_asia_range`, `get_session_vwap`,
`evaluate_intraday_setup`, `get_post_news_levels`.

## Sortie

`TechnicalAnalysis` (`schemas/technical_analysis.schema.json`), enrichie de
l'`IntradayMap`, du `SessionVwap` et de l'`IntradaySetupCandidate` retenus.

## Conditions d'arrêt

Verdict rendu ; ou donnée manquante → `INVALID` motivé (TECH-045,
ROUTINE-036).

## Actions interdites

Recalculer un indicateur hors des outils (PLAN §84) ; compenser un gate ou une
fenêtre fermée par un score (TECH-042) ; viser un TP qui ne tient pas dans la
journée (ROUTINE-021) ; produire une décision TRADE (SYSTEM-001).

## Version de stratégie

`strategy_versions.technical` — document `strategie_analyse_technique_forex_hermes.md` ;
couche day trading : `strategy_versions.routine`.
