# Skill — session-vwap

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Utiliser le **VWAP de session** comme contexte de participation : prix cher ou
bon marché par rapport au volume échangé depuis l'ouverture de la session.
C'est un contexte, jamais un signal autonome — au même titre que Bollinger
(TECH-019).

## Entrées

Paire, session en cours (`TradingSession`), `as_of`, scénario envisagé.

## Procédure

1. `technical-analysis.get_session_vwap` : VWAP et bandes, ancrés à
   l'ouverture de la session courante — le moteur seul les calcule.
2. Lire la position du prix : au-dessus, la session est en contrôle acheteur ;
   en dessous, vendeur. Cette lecture reste **subordonnée à Dow et aux zones**
   (TECH-003).
3. Utiliser le VWAP pour la qualité d'entrée, pas pour la direction : un
   `INTRADAY_LEVEL_PULLBACK` vers le VWAP dans le sens du driver est une
   meilleure entrée qu'une poursuite loin de lui.
4. Le VWAP est un niveau de la carte intraday (`SESSION_VWAP`) : s'il se
   trouve entre l'entrée et l'objectif, il compte comme obstacle dans
   `evaluate_setup_metrics` (TECH-012, TECH-034).
5. Le tick volume n'est pas du volume réel : le dire quand la source est le
   tick volume broker (SYSTEM-007).

## Outils

`technical-analysis.get_session_vwap`, `market-data.get_session_vwap`,
`market-data.get_tick_volume`, `technical-analysis.evaluate_setup_metrics`
(lecture seule).

## Sortie

`SessionVwap`, contribution aux `interpretations` d'une `TechnicalAnalysis` et
à la carte intraday.

## Conditions d'arrêt

Contexte qualifié. VWAP indisponible ou volume manquant → l'absence est dite,
l'analyse continue sans lui (ROUTINE-036, TECH-045) : le VWAP n'est pas un
hard gate.

## Actions interdites

Prendre un contact de VWAP pour un signal d'entrée ; en faire un hard gate ;
recalculer un VWAP hors des outils (PLAN §84) ; comparer des VWAP de sessions
différentes comme s'ils partageaient la même ancre.

## Version de stratégie

`strategy_versions.technical` et `strategy_versions.routine` —
`ameliorations_daytrading.md` §II.3.
