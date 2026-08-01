# Rapport de fin de phase 11 — Post-Trade

> Format imposé par PLAN §141. Date : 2026-08-01.

---

## 1. Fichiers créés / modifiés

### Domaine — `domain/models/post_trade.py`
`TradeClosureSnapshot` (**frozen**), `TradeTimeline`, `PricePath`,
`PostTradeSummary`. Le gel n'est pas cosmétique : le dossier d'un trade clos
est une pièce d'archive. S'il pouvait être retouché après coup, l'apprentissage
de la phase 12 s'appuierait sur une histoire réécrite.

### Reconstruction — `engines/post_trade/reconstruction.py`
`build_timeline`, `build_price_path`, `classify_outcome`. `build_price_path`
rend `None` **plus des avertissements** quand les instantanés manquent, au lieu
d'interpoler : un chemin de prix inventé passerait pour une observation.

### Rapport — `engines/post_trade/report.py`
`render_markdown`, déterministe. Chaque rapport porte l'avertissement
SYSTEM-017 : une observation n'est pas une leçon, et un trade n'est pas un
échantillon.

### Analyseur — `apps/post_trade/analyzer.py`
Les treize étapes de MASTER §46. Point de conception : le dossier est **gelé
avant** l'exécution de l'agent. Si l'agent échoue, l'état figé subsiste et
l'analyse peut être relancée sur les mêmes faits — l'inverse aurait fait
dépendre l'archive de la réussite d'un LLM.

### Agent — `agents/post_trade/`
Cinquième agent du catalogue, analyste comme les autres. Il travaille sur une
position **déjà clôturée** et ne participe à aucun cycle de décision.

## 2. Architecture réalisée

```text
POSITION_CLOSED
     v
geler le dossier (snapshot frozen)  ← survit à tout échec en aval
     v
reconstruire (timeline, price path, outcome)   [déterministe]
     v
Post-Trade Agent (interprétation)              [LLM, faillible]
     v
rapport Markdown + PostTradeSummary
```

## 3. Migrations

`0008_post_trade` — `trade_closure_snapshots` et `post_trade_reports`, tous
deux `unique(position_id)` : une clôture rejouée ne produit jamais un second
rapport (invariant 8).

## 4-5. Tests — 21

Dossier gelé avant l'agent (un agent en échec laisse l'archive intacte) ;
absence d'instantanés → `price_path=None` + avertissements, jamais
d'interpolation ; classification d'issue sur les cas limites ; rapport
déterministe (deux rendus identiques) ; avertissement SYSTEM-017 toujours
présent ; unicité par position vérifiée.

Cinq erreurs `SCHEMA_MISMATCH` ont été rencontrées en cours de route : la
charge de test réutilisait `fundamental_payload()`, dont les champs
`bias`/`score`/`drivers` sont rejetés par `PostTradeAnalysis`
(`extra="forbid"`). C'est le contrat qui a eu raison ; un `post_trade_payload()`
dédié a été écrit.

## 6-7. Commandes et configuration

Aucune nouvelle.

## 8. Limitations

1. La qualité des interprétations dépend d'un LLM jamais confronté au système
   (P7-001, P8-002).
2. Pas de comparaison inter-trades à ce stade — c'est l'objet de la phase 12.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Un chemin de prix inventé | `None` + avertissements, jamais d'interpolation |
| Un dossier réécrit après coup | modèles frozen, tables `unique(position_id)` |
| Un trade pris pour une leçon | avertissement SYSTEM-017 dans chaque rapport |
| Un rapport dupliqué | contrainte d'unicité en base |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Treize étapes de MASTER §46 | fait |
| Dossier figé, non modifiable | fait |
| Rapport déterministe | fait |
| Un rapport par position | fait, garanti en base |

## 11. Phase suivante

**Phases 12-13 — Expérience et apprentissage** (PLAN §104-115).
