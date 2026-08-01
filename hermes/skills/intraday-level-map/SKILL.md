# Skill — intraday-level-map

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Lire la **carte des niveaux intraday** d'une paire : PDH/PDL, extrêmes du
range asiatique, high/low de session, zones H4 traversées pendant la nuit,
VWAP de session, niveaux post-news. Elle situe l'entrée, le stop et les
obstacles avant l'objectif.

## Entrées

Paire, `as_of`, session en cours, scénario envisagé (direction, entrée, TP).

## Procédure

1. `technical-analysis.get_intraday_map` : niveaux calculés par le moteur,
   typés (`IntradayLevelType`). Le PDH/PDL porte sur la **journée ouvrée**
   précédente, week-end sauté (ROUTINE-035).
2. Lire le sort des zones H4 de la nuit (`OvernightZoneStatus`) : une zone
   `BROKEN` n'est plus un support, une zone `REJECTED` en est un meilleur —
   la cassure se juge en clôture (TECH-011).
3. Superposer à la carte structurelle W1/D1/H4/H1 (skill
   `multitimeframe-zones`) : la hiérarchie des zones reste TECH-009, les
   niveaux intraday ne la remplacent pas (TECH-003).
4. Vérifier l'espace jusqu'au TP avec `evaluate_setup_metrics` (TECH-012) :
   un niveau intraday majeur entre l'entrée et l'objectif impose un TP réduit,
   `WAIT`, ou l'abandon si le R/R descend sous le minimum (TECH-013, TECH-034).
5. Situer le stop : invalidation structurelle **au-delà** du niveau, plus le
   buffer ATR (TECH-027) — jamais collé au niveau lui-même.

## Outils

`technical-analysis.get_intraday_map`, `technical-analysis.get_asia_range`,
`technical-analysis.get_session_vwap`, `technical-analysis.evaluate_setup_metrics`,
`market-data.get_session_levels` (lecture seule).

## Sortie

`IntradayMap` (liste d'`IntradayLevel`), contribution aux `facts` et aux
`gates_checked` (gates 3 et 4) d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Carte lue et obstacle qualifié ; ou niveau indispensable indisponible →
`ANALYSIS_DEGRADED` et verdict `INVALID` motivé (ROUTINE-036, TECH-045).

## Actions interdites

Placer un niveau de mémoire ou « à l'œil » — les niveaux viennent du moteur
(PLAN §84) ; réutiliser un range asiatique non finalisé (ROUTINE-034) ;
ignorer un obstacle au motif d'un bon score (TECH-042).

## Version de stratégie

`strategy_versions.technical` et `strategy_versions.routine` —
`ameliorations_daytrading.md` §II.2.
