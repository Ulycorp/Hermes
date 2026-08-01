# Skill — driver-of-the-day

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Nommer le **driver du jour** : la raison macro pour laquelle le marché bouge
aujourd'hui, la ou les devises concernées, le sens attendu et sa force. Le
driver ordonne la watchlist et les plans conditionnels du Morning Brief.

## Entrées

Scores fondamentaux intraday par devise et leur variation (delta), biais de
fond hebdomadaire, calendrier du jour, pricing des banques centrales, contexte
refuge / WTI / Chine.

## Procédure

1. Déléguer au Fundamental Agent : driver candidat, `DriverType`, devises
   concernées, force et conditions d'invalidation (FUND-020).
2. Exiger le raisonnement **relatif** (FUND-001) : un driver porte sur une
   paire, pas sur une devise isolée (FUND-002).
3. Vérifier que le régime macro dominant a été identifié avant toute
   pondération (FUND-009, FUND-010) et que la part déjà anticipée est traitée
   (FUND-008) — une surprise se juge face au consensus (FUND-005).
4. Contrôler par le marché de taux : une réaction contradictoire signale une
   erreur de lecture, pas une opportunité (FUND-011, FUND-012).
5. Mesurer l'écart de pricing : sous le seuil, le verdict est `NO_EDGE` — le
   score est plafonné ou la paire sort de la watchlist (ROUTINE-027).
6. Confronter au biais de fond : un veto `SOFT` plafonne le risque, un veto
   `HARD` refuse — jamais l'inverse, le biais ne déclenche rien
   (ROUTINE-025, RISK-035).

## Outils

`macro-data.get_event_calendar`, `macro-data.get_policy_pricing`,
`macro-data.get_rate_repricing`, `macro-data.get_two_year_yield`,
`market-data.get_wti_context`, `market-data.get_cnh_context` (lecture seule).

## Sortie

`DriverOfDay` (type, devises, direction attendue, force, invalidations),
intégré au `MorningBrief`.

## Conditions d'arrêt

Driver nommé avec ses invalidations ; ou **aucun driver identifiable** — ce
qui est une réponse : journée sans driver, watchlist courte ou vide
(FUND-021). Source absente → `SOURCE_UNAVAILABLE` répercuté, jamais comblé
(FUND-017, ROUTINE-036).

## Actions interdites

Inventer un driver pour justifier une paire déjà choisie ; changer de driver
en journée sans événement majeur (ROUTINE-006) ; conclure d'un driver à un
trade — le driver est une condition, jamais un signal (SYSTEM-001).

## Version de stratégie

`strategy_versions.fundamental` et `strategy_versions.routine` —
`strategie_fondamentale_forex_hermes.md`, `ameliorations_daytrading.md`.
