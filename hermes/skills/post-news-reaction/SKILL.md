# Skill — post-news-reaction

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Conduire la séquence post-publication sans jamais trader le spike
(ROUTINE-018) : blackout, observation, mesure de la réaction, plan mis à jour,
puis attente d'un retest technique.

## Entrées

Publication du calendrier (timestamp réel, `EventTier`), devises concernées,
paires de la watchlist exposées, plan conditionnel en cours.

## Procédure

1. Blackout **avant et après** la publication : aucune entrée sur les devises
   concernées, même sur un setup parfait (ROUTINE-016). La fenêtre part du
   timestamp réel du calendrier, jamais d'un horaire typique (ROUTINE-017).
2. Laisser la machine d'état avancer : `PRE_EVENT_BLACKOUT` → `EVENT_RELEASED`
   → `SPIKE_OBSERVATION` → `REACTION_ANALYSIS` → `PLAN_UPDATED` →
   `WAIT_TECHNICAL_RETEST` → `READY`. Aucune exécution n'est possible avant
   `READY` ; le plan non concrétisé expire (`EXPIRED`).
3. Mesurer la réaction : amplitude, direction, tenue — puis relire la surprise
   face au consensus (FUND-005) et ce qui n'était pas déjà anticipé
   (FUND-008). Une réaction contredisant la lecture des taux est un signal
   d'erreur d'interprétation (FUND-012).
4. `get_post_news_levels` : high/low du spike et niveau de retest deviennent
   des niveaux de la carte intraday, pas des entrées automatiques.
5. Entrer, s'il y a lieu, sur **pullback ou retest** confirmé par une bougie
   clôturée (TECH-024, TECH-026), dans la fenêtre de la paire (ROUTINE-009).
6. Jour de FOMC : aucune nouvelle entrée USD après la coupure du soir et
   aucune exécution le soir même (ROUTINE-019).

## Outils

`macro-data.get_event_calendar`, `macro-data.get_release`,
`macro-data.get_rate_repricing`, `technical-analysis.get_post_news_levels`,
`market-data.get_quote` (lecture seule).

## Sortie

`MarketReaction`, `PostNewsLevels` et `PostNewsPlan` (état courant), avec la
contribution au champ `imminent_high_impact_event` de la proposition.

## Conditions d'arrêt

Plan `READY` avec son retest, ou `EXPIRED`. Calendrier `SOURCE_UNAVAILABLE` →
l'absence de calendrier n'est pas l'absence d'événement : blackout par défaut
(SYSTEM-007, ROUTINE-036).

## Actions interdites

Entrer pendant le blackout ou sur le spike (ROUTINE-016, ROUTINE-018) ;
avancer l'état de la machine à la main ; déduire d'une forte amplitude une
direction durable ; trader « à travers » une publication critique (TECH-039,
RISK-015).

## Version de stratégie

`strategy_versions.fundamental` et `strategy_versions.routine` —
`ameliorations_daytrading.md` §I.2.
