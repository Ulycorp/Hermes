# Skill — event-risk

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Vérifier le gate 9 : aucun événement macro critique imminent incompatible
avec le scénario (TECH-039), et tenir la carte des **blackouts** de la journée.

## Entrées

Paire, horizon du trade envisagé, journée de trading courante.

## Procédure

1. `get_economic_calendar` / `get_event_calendar` sur la fenêtre à venir pour
   les deux devises.
2. Qualifier l'importance des publications (`EventTier`) et leur proximité.
3. Événement critique imminent → recommander WAIT (le passer) ou NO_TRADE ;
   le Risk Engine re-vérifie ce gate de son côté (RISK-015).

### Couche day trading

4. Construire les **blackouts** du jour dès le Morning Brief : autour de
   chaque publication, aucune entrée sur les devises concernées, même sur un
   setup parfait (ROUTINE-016). Un blackout est un hard gate, pas une
   pondération (TECH-042).
5. Calculer la fenêtre depuis le **timestamp réel** du calendrier, jamais un
   horaire typique ou mémorisé (ROUTINE-017).
6. Après la publication, passer la main au skill `post-news-reaction` : le
   spike ne se trade pas, l'entrée se fait sur pullback ou retest
   (ROUTINE-018).
7. Jour de FOMC, appliquer la coupure du soir sur l'USD (ROUTINE-019) ;
   rapporter la **distance au prochain blackout** avec le candidat, car elle
   conditionne le temps de vie du trade.

## Outils

`macro-data.get_economic_calendar`, `macro-data.get_event_calendar`,
`macro-data.get_release`, `risk.get_trading_day_state`.

## Sortie

Contribution aux `risks`, au champ `imminent_high_impact_event` de la
proposition et à la liste de `BlackoutWindow` du jour.

## Conditions d'arrêt

Fenêtre balayée. Si le calendrier répond `SOURCE_UNAVAILABLE`, le dire :
l'absence de calendrier n'est pas l'absence d'événement (SYSTEM-007,
ROUTINE-036) — le défaut est le blackout, pas l'ouverture.

## Actions interdites

Supposer qu'aucun événement n'existe faute de source ; trader « à travers »
une publication critique ; raccourcir un blackout parce que le setup est beau
(ROUTINE-016) ; entrer sur le spike (ROUTINE-018).

## Version de stratégie

`strategy_versions.fundamentale`, §10 ; `sheet.md` §31 pour le gate ; couche
day trading : `strategy_versions.routine`.
