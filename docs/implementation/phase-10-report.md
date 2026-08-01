# Rapport de fin de phase 10 — Gestion des positions

> Format imposé par PLAN §141. Date : 2026-08-01.

---

## 1. Fichiers créés / modifiés

### Domaine — `domain/models/monitoring.py`
`PositionSnapshot` (prix, PnL latent, distances au stop et à la cible),
`PositionExcursion` (MAE/MFE), `PositionHealth`. Les distances sont en
**unités de cotation** et le PnL latent en devise de cotation : sans taux de
change, convertir vers la devise de compte serait une invention — même choix
qu'au Portfolio MCP.

### Moteur — `engines/portfolio/excursion.py`
`update_excursion` est **monotone** : MAE et MFE ne redescendent jamais. La
propriété est vérifiée par hypothesis sur l'ordre d'arrivée des prix — un
instantané en retard ne doit pas effacer un extrême déjà observé.
`r_multiple` rend `None` sans stop plutôt qu'une valeur par défaut.

### Risk — `engines/risk/positions.py`
`evaluate_modification` et `evaluate_closure`. Le point dur : **un stop ne peut
jamais bouger dans le sens qui augmente le risque initial** (RISK-014), et
cette règle est appliquée *deux fois* — au Risk Engine et au Gateway. La
défense en profondeur est délibérée : le Gateway est le dernier rempart avant
le broker, il ne fait confiance à personne.

### Monitoring — `apps/position_monitor/monitor.py`
Persiste des instantanés à fréquence raisonnable (PLAN §94). **Il n'émet
aucun événement**, et c'est un choix explicite : « stop approché » ne figure ni
dans le catalogue fermé de MASTER §14, ni dans la liste de déclencheurs de
PLAN §95. Inventer un événement serait inventer une règle métier.

### Pipeline — `apps/orchestrator/pipeline.py`
MODIFY et CLOSE passent désormais par le Risk Engine avant le Gateway
(PLAN §97), exactement comme un TRADE.

## 2. Architecture réalisée

```text
PositionMonitor ──> position_snapshots (append-only)
                    MAE/MFE accumulés sur la position

Hermes MODIFY/CLOSE ──> Risk Engine (veto) ──> Gateway ──> broker
```

## 3. Migrations

`0007_monitoring` — `position_snapshots`, en **append-only** : un instantané ne
se corrige pas après coup, c'est une observation datée.

## 4-5. Tests — 29

Monotonie de l'excursion (propriété hypothesis, indépendance à l'ordre) ;
`r_multiple` absent sans stop ; élargissement de stop refusé **par le Risk
Engine** (`RISK_REJECTED`) ; élargissement refusé **directement par le
Gateway** (défense en profondeur) ; resserrement accepté ; clôture d'une
position inconnue refusée ; le moniteur n'émet aucun événement (vérifié).

Le test d'élargissement de stop a été renforcé en trois : le Risk Engine
intercepte maintenant avant le Gateway, et vérifier seulement la nouvelle
couche aurait laissé l'ancienne se dégrader sans bruit.

## 6. Commandes

Aucune nouvelle (le moniteur est appelé par le worker).

## 7. Configuration nécessaire

`MonitorConfig` : fréquence d'instantané. Aucune valeur métier.

## 8. Limitations

1. Réparation automatique d'un écart de stop/target : non spécifiée, escalade
   seulement (P5-003).
2. Pas de trailing stop : aucun document ne le décrit.
3. Le PnL latent n'est pas converti en devise de compte (P4-003).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Un stop élargi passe | refusé au Risk Engine **et** au Gateway |
| Une excursion effacée par un instantané tardif | monotonie prouvée par propriété |
| Le moniteur invente un déclencheur | il n'émet rien, vérifié par test |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Instantanés persistés (§94) | fait |
| MAE/MFE sur la position (§101) | fait |
| MODIFY/CLOSE via Risk Engine (§97) | fait |
| Stop jamais élargi (RISK-014) | fait, deux couches |

## 11. Phase suivante

**Phase 11 — Post-Trade** (PLAN §100-103, MASTER §46).
