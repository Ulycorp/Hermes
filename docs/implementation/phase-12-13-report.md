# Rapport de fin de phases 12 et 13 — Expérience et apprentissage

> Format imposé par PLAN §141. Date : 2026-08-01.
> Livrées ensemble : l'apprentissage n'a aucun sens sans base statistique, et
> la base statistique n'a aucune valeur sans cycle de validation.

Ces deux phases touchent l'invariant le plus facile à trahir : **aucune
stratégie ne se modifie elle-même** (invariant 9). Tout le code écrit ici sert
à rendre cette trahison impossible, pas seulement improbable.

---

## 1. Fichiers créés / modifiés

### Expérience — `domain/models/experience.py`, `engines/experience/`
`TradeFeatures`, `SimilarTradesQuery`, `SimilarTradesResponse`.
`MIN_RELIABLE_SAMPLE = 20` : en dessous, la réponse porte explicitement que
l'échantillon n'est pas fiable. `summarize` rend `None` — **jamais 0** — sur un
échantillon vide : un taux de réussite de 0 % sur zéro trade est une
affirmation fausse, alors que « inconnu » est vrai.

Nuance retenue en cours de route : `summarize` rend **quand même** les leçons
validées sur un échantillon vide. Une leçon validée a déjà franchi backtest,
walk-forward et shadow ; elle ne dépend pas de l'échantillon de cette requête.

### Apprentissage — `domain/models/learning.py`, `engines/learning/lifecycle.py`
`Lesson` a **quitté** `trading.py` pour ce module, enrichi d'un
`LessonHypothesis` structuré, d'`LessonEvidence` typé et de `ValidationRun`.
La machine à états est stricte : `OBSERVATION → HYPOTHESIS → UNDER_TEST →
VALIDATED / REJECTED`, sans raccourci. `VALIDATION_STAGES` vaut
`("BACKTEST", "WALK_FORWARD", "DEMO_SHADOW")` et `propose_strategy_version`
rend `None` tant que la leçon n'est pas `VALIDATED` — un seul trade ne change
jamais une règle.

`StrategyProposal.approved` vaut `False` par défaut. L'approbation est humaine.

### MCP — `mcp/experience/`
Septième domaine MCP. Justification tracée : MASTER §8 s'ouvre sur « MCP
séparés par domaine », ce qui prime sur l'idée d'entasser ces outils dans la
liste figée du Portfolio MCP (§8.4).

## 2. Architecture réalisée

```text
trades clos ──> trade_features ──> summarize ──> contexte pour Hermes
                                    │
                                    v
                            OBSERVATION → HYPOTHESIS → UNDER_TEST
                                    │
                       backtest → walk-forward → demo shadow
                                    │
                              VALIDATED / REJECTED
                                    │
                     StrategyProposal (approved=False) ──> humain
                                    │
                            nouvelle strategy_version
```

## 3. Migrations

`0009_learning` — `trade_features`, `lessons`, `strategy_proposals`.

## 4-5. Tests — 35

`summarize` rend `None` et non 0 sur échantillon vide ; les leçons validées
survivent à un échantillon vide ; `max_drawdown_r` ; échantillon sous le seuil
signalé comme non fiable ; **chaque transition illégale de la machine à états
est refusée** ; `propose_strategy_version` rend `None` hors `VALIDATED` ; une
proposition naît non approuvée ; `bump_version("1.2.0") == "1.3.0"`.

## 6-7. Commandes et configuration

Aucune nouvelle. `make schemas` après toute modification des modèles.

## 8. Limitations

1. Aucun moteur de backtest : les `ValidationRun` sont enregistrés, pas
   exécutés. C'est hors périmètre des documents à ce stade.
2. La similarité repose sur des critères exacts, pas sur une distance.
3. Aucune leçon réelle : il n'existe pas encore de trades.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Une stratégie se modifie seule | machine à états stricte + `approved=False` + version nouvelle |
| Une statistique sur trop peu de trades | `MIN_RELIABLE_SAMPLE`, signalé dans la réponse |
| 0 % lu comme un résultat | `None` sur échantillon vide |
| Une leçon prise pour une autorité | statut porté partout, Hermes ne reçoit qu'un contexte |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Base d'expérience interrogeable (§104-108) | fait |
| Cycle de vie des leçons (§109-115) | fait, transitions testées |
| Aucune auto-modification (invariant 9) | fait, structurellement |
| Seuil d'échantillon explicite | fait |

## 11. Phase suivante

**Phase 14 — Dashboard de supervision** (PLAN §116-119).
