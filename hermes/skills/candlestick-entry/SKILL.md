# Skill — candlestick-entry

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Qualifier la couche d'exécution : figure de chandelier sur zone pertinente,
puis bougie de confirmation (TECH-022 à TECH-026).

## Entrées

Paire, timeframe d'exécution (H1, confirmation M15), zone ou niveau intraday
d'intérêt, direction attendue, temps restant dans la fenêtre.

## Procédure

1. `get_candlestick_patterns` : figures sur les dernières bougies clôturées.
2. Une figure sur zone pertinente vaut plus qu'une figure isolée (TECH-023).
3. `get_confirmation_state` : la bougie suivante confirme, détruit ou laisse
   en attente (TECH-024, TECH-025) — bougies clôturées uniquement (TECH-026).
4. Figure confirmée → l'entrée peut être proposée ; sinon WAIT avec une
   condition de surveillance `CANDLE_CLOSE`.

### Couche day trading

5. Le setup vit en H1, la **confirmation en M15** : une figure M15 sans setup
   H1 n'est pas une entrée, c'est du bruit (TECH-022, TECH-003).
6. Les niveaux intraday — PDH/PDL, extrêmes du range asiatique, VWAP, niveaux
   post-news — comptent comme zones pertinentes au sens de TECH-023.
7. Une figure formée pendant le blackout ou sur le spike ne s'utilise pas
   (ROUTINE-016, ROUTINE-018) ; le retest post-news, lui, se confirme
   normalement.
8. Vérifier avant d'attendre la confirmation que la fenêtre sera encore
   ouverte à la clôture de la bougie (ROUTINE-009, ROUTINE-011) : une
   confirmation qui arrive après l'entry lock ne sert à rien.

## Outils

`technical-analysis.get_candlestick_patterns`,
`technical-analysis.get_confirmation_state`,
`technical-analysis.get_intraday_map`.

## Sortie

Contribution au verdict et aux `gates_checked` (gate 5) d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Confirmation obtenue, détruite, ou en attente — trois issues explicites.

## Actions interdites

Entrer sur une figure non confirmée (TECH-024) ; lire une bougie en cours de
formation (TECH-026) ; descendre en M5 pour « voir plus tôt » ; confirmer
pendant un blackout (ROUTINE-016).

## Version de stratégie

`strategy_versions.technical`, §12-13 du document technique ; couche day
trading : `strategy_versions.routine`.
