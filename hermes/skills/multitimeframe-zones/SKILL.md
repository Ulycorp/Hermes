# Skill — multitimeframe-zones

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Lire la carte des zones W1/D1/H4/H1 et son incidence sur entrée et objectif
(TECH-007 à TECH-013).

## Entrées

Paire, `as_of`, scénario envisagé (direction, entrée, TP), session en cours.

## Procédure

1. `get_zones` : carte complète, confluence et scores calculés par le moteur.
2. Hiérarchiser : Weekly > Daily > H4 > H1 (TECH-009) ; une zone Weekly peut
   bloquer un TP valide ailleurs (TECH-010).
3. Vérifier l'espace jusqu'au TP via `evaluate_setup_metrics` (TECH-012) ;
   zone bloquante → TP réduit, attente de cassure, WAIT ou abandon (TECH-013).
4. Se souvenir qu'une cassure se juge en clôture (TECH-011).

### Couche day trading

5. **Weekly n'est plus un timeframe de setup** : en day trading, la journée
   est trop courte pour qu'une zone Weekly serve d'entrée. Weekly et Daily
   restent des **obstacles et du contexte** (TECH-010, TECH-029) ; le setup
   vit en H4/H1 et se confirme en M15.
6. Compléter la carte structurelle par les niveaux intraday — PDH/PDL, range
   asiatique, high/low de session, VWAP, niveaux post-news — via le skill
   `intraday-level-map` (ROUTINE-034, ROUTINE-035). Ils s'ajoutent aux zones,
   ils ne les remplacent pas.
7. Suivre le sort nocturne des zones H4 (`OvernightZoneStatus`) : une zone
   cassée en clôture pendant la nuit n'est plus un appui (TECH-011).
8. L'obstacle se juge dans le **temps disponible** : une zone atteignable en
   trois jours ne l'est pas avant le flat (ROUTINE-012, ROUTINE-021).

## Outils

`technical-analysis.get_zones`, `technical-analysis.evaluate_setup_metrics`,
`technical-analysis.get_intraday_map`.

## Sortie

Contribution aux `facts` / `gates_checked` (gates 3 et 4) d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Espace validé ou obstacle identifié avec l'alternative retenue.

## Actions interdites

Tracer une zone à l'œil (les zones viennent du moteur) ; ignorer un obstacle
Weekly au motif d'un bon score (TECH-042) ; bâtir un setup de journée sur une
zone Weekly ; fusionner des zones de timeframes différents — la confluence les
lie, elle ne les fond pas.

## Version de stratégie

`strategy_versions.technical`, §5-6 du document technique ; couche day
trading : `strategy_versions.routine`.
