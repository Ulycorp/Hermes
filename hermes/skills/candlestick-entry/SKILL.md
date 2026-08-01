# Skill — candlestick-entry

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`) vivent dans
> `docs/architecture/business-rules-matrix.md` : ce skill n'en recopie aucune
> (MASTER §7 : pointer vers la couche de règles versionnées, ne pas dupliquer).

## Objet

Qualifier la couche d'exécution : figure de chandelier sur zone pertinente,
puis bougie de confirmation (TECH-022 à TECH-026).

## Entrées

Paire, timeframe d'exécution (H1), zone d'intérêt, direction attendue.

## Procédure

1. `get_candlestick_patterns` : figures sur les dernières bougies clôturées.
2. Une figure sur zone pertinente vaut plus qu'une figure isolée (TECH-023).
3. `get_confirmation_state` : la bougie suivante confirme, détruit ou laisse
   en attente (TECH-024, TECH-025) — bougies clôturées uniquement (TECH-026).
4. Figure confirmée → l'entrée peut être proposée ; sinon WAIT avec une
   condition de surveillance `CANDLE_CLOSE`.

## Outils

`technical-analysis.get_candlestick_patterns`,
`technical-analysis.get_confirmation_state`.

## Sortie

Contribution au verdict et aux `gates_checked` (gate 5) d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Confirmation obtenue, détruite, ou en attente — trois issues explicites.

## Actions interdites

Entrer sur une figure non confirmée (TECH-024) ; lire une bougie en cours de
formation (TECH-026).

## Version de stratégie

`strategy_versions.technical`, §12-13 du document technique.
