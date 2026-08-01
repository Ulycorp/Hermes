# Skill — bollinger-context

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Utiliser les bandes de Bollinger comme contexte — compression, pullback,
excès — jamais comme signal autonome (TECH-019), et qualifier le **régime de
range** d'une session.

## Entrées

Paire, timeframe, scénario en cours, session courante.

## Procédure

1. `get_bollinger` : bandes, largeur, percentile, squeeze.
2. Un squeeze signale une consolidation propice à la continuation (setup
   14.4 du document) ; un excès hors bande invite à ne pas courir le prix.
3. Toujours subordonner cette lecture à Dow et aux zones (TECH-003).

### Couche day trading

4. Croiser largeur de bandes et ATR H1 pour qualifier le régime : en **régime
   de range** — bandes plates, prix en aller-retour entre les extrêmes du
   range asiatique — les setups de continuation perdent leur sens et les
   objectifs se rapprochent (TECH-028).
5. Un squeeze avant une publication n'est pas un signal : c'est le marché qui
   attend. L'entrée reste interdite pendant le blackout (ROUTINE-016) et le
   spike ne se trade pas (ROUTINE-018).
6. En régime de range, la seule cassure crédible est confirmée en clôture
   (TECH-011) et hors de la première heure de Londres (ROUTINE-008).

## Outils

`technical-analysis.get_bollinger`, `technical-analysis.get_atr`,
`technical-analysis.get_asia_range`.

## Sortie

Contribution aux `interpretations` d'une `TechnicalAnalysis` et à la
qualification du régime de session.

## Conditions d'arrêt

Contexte qualifié ; `None` pendant le warmup est une réponse valide.

## Actions interdites

Trader à contre-courant sur le seul contact d'une bande ; faire de Bollinger
un hard gate — il est optionnel (TECH-019) ; conclure d'un squeeze à une
direction (TECH-015).

## Version de stratégie

`strategy_versions.technical`, §11 du document technique ; couche day
trading : `strategy_versions.routine`.
