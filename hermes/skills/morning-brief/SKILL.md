# Skill — morning-brief

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Produire et valider le **Morning Brief** entre 07h00 et 08h00, avant
l'ouverture de Londres (ROUTINE-004). Il ouvre la journée : sans brief validé,
aucune entrée n'est légitime, et toute entrée le cite (ROUTINE-007, RISK-042).

## Entrées

Journée de trading courante (ROUTINE-001, ROUTINE-002), clôture de la session
asiatique, calendrier économique réel du jour, biais de fond hebdomadaire,
état du régulateur statistique.

## Procédure

1. `risk.get_trading_day_state` : bornes de la journée, statut, anomalie
   éventuelle du reset de 23h00 — une anomalie place la journée en `NO_TRADE`
   (ROUTINE-003).
2. Carte du jour : range asiatique finalisé à 08h00 (ROUTINE-034), PDH/PDL de
   la journée ouvrée précédente (ROUTINE-035) — skill `intraday-level-map`.
3. Calendrier réel et blackouts, depuis les timestamps publiés et non des
   horaires typiques (ROUTINE-017) — skill `post-news-reaction`.
4. Driver du jour et sens attendu — skill `driver-of-the-day`.
5. Watchlist de **3 à 6 paires** (ROUTINE-005), tiers de liquidité 1 et 2
   seulement (ROUTINE-023, RISK-043), chacune avec son plan conditionnel :
   niveau déclencheur, invalidation, fenêtre d'entrée applicable (ROUTINE-009,
   ROUTINE-010).
6. Validation explicite par Hermes. En journée, la watchlist ne bouge que si
   un événement majeur change le driver (ROUTINE-006).

## Outils

`risk.get_trading_day_state`, `macro-data.get_event_calendar`,
`technical-analysis.get_asia_range`, `technical-analysis.get_intraday_map`,
`market-data.get_session_levels` (lecture seule).

## Sortie

`MorningBrief`, avec `DriverOfDay`, `DailyWatchlist` (`WatchlistEntry`) et un
`ConditionalPlan` par entrée. Le `morning_brief_id` produit ici est cité par
chaque décision de la journée (ROUTINE-007).

## Conditions d'arrêt

Brief validé ; ou donnée critique absente → `ANALYSIS_DEGRADED` et journée en
`NO_TRADE` (ROUTINE-036, SYSTEM-007). Une watchlist vide est une réponse
valide (FUND-021).

## Actions interdites

Produire ou amender le brief après coup pour légitimer une entrée déjà prise ;
dépasser six paires (ROUTINE-005) ; réécrire la watchlist sans événement
majeur (ROUTINE-006) ; transformer le brief en décision — la décision reste à
Hermes (SYSTEM-001).

## Version de stratégie

`strategy_versions.routine` — `routine_quotidienne_daytrading.md`,
`ROUTINE_VERSION` de `engines/calendar`.
