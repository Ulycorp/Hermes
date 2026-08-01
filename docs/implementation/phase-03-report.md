# Rapport de fin de phase 3 — Zone Engine multi-timeframe

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés / modifiés

### Domaine
- `domain/enums/zones.py` — `ZoneType`, `ZoneStatus` (CANDIDATE/ACTIVE/BROKEN/
  FLIPPED/EXPIRED), `LevelOrigin` (7 sources du §37).
- `domain/models/zones.py` — `CandidateLevel`, `ZoneScore` (sous-scores),
  `ZoneConfluence`, **`Zone`**, `TimeframeZones`, `ZoneMap`, `Obstacle`,
  **`ObstacleReport`**.

### Moteur (`engines/zones/`) — zéro LLM, zéro horloge murale
- `versions.py` — version du moteur + version par module.
- `config.py` — tous les coefficients « à valider par backtest » centralisés
  et figés, avec empreinte SHA256.
- `levels.py` — extraction des 5 sources imposées : swing highs/lows,
  consolidations, breakout origins, reaction clusters. Chaque niveau porte son
  `confirmed_at` (la discipline anti look-ahead de la phase 2 se propage).
- `clustering.py` — `distance <= k × ATR`, avec garde `max_width_atr` contre
  l'effet de chaîne du regroupement par proximité.
- `builder.py` — bornes (`étendue ± buffer ATR`), scan des interactions
  (touche / réaction / cassure **en clôture** / flip), résolution du statut,
  typage relatif au prix de référence, `zone_id` déterministe.
- `scoring.py` — score 0-100 par moyenne pondérée des 6 composantes du §40,
  **sous-scores conservés** pour l'audit.
- `confluence.py` — relations bidirectionnelles entre timeframes, **sans
  fusion physique** (§41).
- `obstacles.py` — **`find_obstacles`**, la fonction critique du §42.
- `engine.py` — assemblage pur : (bougies, config, as_of) → `ZoneMap`.

### Persistance et service
- Table `zones` + migration `0003_zones` (réversible), upsert sur `zone_id`.
- `infrastructure/zones/repository.py` — implémentations PostgreSQL et mémoire.
- `apps/zone_engine/` — service FastAPI (port 8002) :
  `GET /zones/{pair}`, `GET /zones/{pair}/{tf}`, `POST /zones/{pair}/obstacles`.

### Outillage
- `scripts/zones_chart.py` — **validation visuelle du §43** : HTML autonome
  (SVG inline, aucune dépendance) bougies + rectangles de zones.
- `scripts/refresh_zones.py` — recalcul + persistance, rejouable.
- `schemas/` — 18 contrats (ajout `zone`, `zone_map`, `obstacle_report`).
- `docker-compose.yml` — service `zone-engine`.

---

## 2. Architecture réalisée

```text
apps/zone_engine        service HTTP lecture seule
        |
engines/zones           (bougies, config) -> ZoneMap ; find_obstacles
        |
engines/technical       swings + ATR (reutilises tels quels)
        |
domain                  contrats (Zone, ZoneMap, ObstacleReport)
```

Le Zone Engine **consomme** le Technical Engine plutôt que de recalculer :
mêmes swings, même ATR, même barrière `prepare_series`. Aucune duplication de
règle.

---

## 3. Migrations

`0003_zones` (revises `0002_market_data`) : table `zones` avec l'ensemble des
champs du §36 plus `computed_as_of`, `engine_version` et `config_fingerprint`.
`id` porte le `zone_id` déterministe : un recalcul met à jour la ligne, il
n'en crée jamais une seconde.

---

## 4-5. Tests (335 au total, tous verts ; 104 nouveaux)

**Les quatre scénarios imposés (§44)** — `tests/unit/test_zone_scenarios.py` :

| Scénario | Vérifié |
|---|---|
| weekly resistance blocks daily target | zone W1 sur le trajet, obstacle **le plus fort** (hiérarchie W1 > D1), et R/R ramené sous 1,5 |
| support flip after breakout | statut `FLIPPED`, `flipped_at > broken_at`, sous-score `role_flip = 1`, la zone bloque toujours |
| broken zone | statut `BROKEN`, `flipped_at` nul, et **ne compte plus** comme obstacle |
| multiple H1 zones inside one Daily zone | ≥ 3 zones H1 dans une zone Daily, liées et **non fusionnées**, confluence bidirectionnelle, score H1 rehaussé |

**Exemple documenté §24 reproduit à l'identique** (`test_obstacles.py`) :
entrée 1.0800 / stop 1.0750 / TP 1.0900, résistance Weekly 1.0845-1.0860 →
`original_rr = 2.00`, `suggested_target = 1.08440`, `suggested_rr < 1.5`.

**Déterminisme et anti look-ahead** : carte identique octet pour octet entre
deux calculs et via HTTP ; une bougie postérieure à `as_of` ne change rien ;
le flip **n'est pas visible avant le retest**.

**Cycle de vie** : une mèche qui traverse n'est pas une cassure (seule la
clôture casse) ; cassure puis retest = flip ; expiration prioritaire mais
horodatages conservés.

**Clustering** : fusion des niveaux proches, séparation des niveaux
distants, borne anti-chaîne, résultat indépendant de l'ordre d'entrée, ATR
non positif refusé.

**Score** : sous-scores tous dans [0,1] et exposés ; timeframe supérieur =
score supérieur ; décroissance de la récence ; saturation des touches.

**Obstacles** : sélection par statut (BROKEN/EXPIRED/CANDIDATE ne bloquent
pas), bornes exclues, `nearest` ≠ `strongest`, distance au bord proche,
direction SHORT symétrique, absence de place → pas d'objectif suggéré,
scénarios incohérents refusés.

**API** : carte multi-TF ordonnée W1→D1→H4→H1, déterminisme HTTP,
sous-scores exposés, 404/422/503 propres, et scénario incohérent rejeté
**même base indisponible**.

---

## 6. Commandes

```bash
python scripts/zones_chart.py --timeframe H4 --out zones.html   # validation visuelle
python scripts/refresh_zones.py --pair EUR_USD                  # recalcul + persistance
make up                                                          # + zone-engine :8002
curl "localhost:8002/zones/EUR_USD" | jq '.timeframes | keys'
curl -X POST localhost:8002/zones/EUR_USD/obstacles \
  -H 'content-type: application/json' \
  -d '{"direction":"LONG","entry":"1.0800","target":"1.0900","stop":"1.0750"}'
make ci
```

## 7. Configuration nécessaire

`HERMES_ZONE_PORT` (défaut 8002). La configuration du moteur est en code
(`ZoneEngineConfig`), figée et empreintée dans chaque carte.

---

## 8. Limitations

1. **Coefficients non calibrés** : `merge_distance_atr` (0,5), `atr_buffer_factor`
   (0,25), poids du score, seuils de consolidation/impulsion/réaction. Valeurs
   initiales documentées, à valider par backtest — backlog P3-001. Le document
   le dit explicitement : « le coefficient k doit être validé expérimentalement ».
2. **Lignage de zone incomplet** : `zone_id` dérive du niveau fondateur. Si
   deux clusters fusionnent, l'identifiant du plus ancien l'emporte et
   l'autre disparaît — backlog P3-002.
3. **Vue mono-timeframe et carte complète ne donnent pas le même score** :
   sans les autres timeframes, la composante de confluence vaut zéro. Documenté
   dans le endpoint.
4. **Aucun événement de zone émis** : `ZONE_BROKEN`, `PRICE_ZONE_ENTERED`,
   `RETEST_DETECTED` sont détectables par ce moteur mais leur émission relève
   du Watcher (phase 9) — backlog P3-003.
5. **Docker toujours non exécuté sur ce poste** (backlog P1-006).
6. **Données réelles absentes** (mock/replay), inchangé depuis la phase 2.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Zone géante par effet de chaîne du clustering | borne `max_width_atr` + test dédié |
| Fusion silencieuse des timeframes | confluence par relation, jamais par fusion ; test « linked not merged » |
| Troncature muette des zones | `ZONES_TRUNCATED:<n>` dans les warnings + test |
| Look-ahead via les réactions mesurées après une touche | les bougies observées sont toutes ≤ `as_of` ; test de stabilité par `as_of` |
| Score utilisé comme règle de décision | score séparé, sous-scores exposés, aucun seuil métier dans le moteur ; test « aucune décision dans le rapport » |
| TP placé derrière une zone majeure | `find_obstacles` + `suggested_target`, testés sur l'exemple §24 |

---

## 10. Critères de sortie (MASTER §38)

| Critère | État |
|---|---|
| W1 / D1 / H4 / H1 | fait |
| clustering | fait, borné, déterministe |
| score | fait, sous-scores conservés |
| statut | 5 statuts + machine à états testée |
| confluence | relations bidirectionnelles, sans fusion |
| obstacle avant TP | `find_obstacles` + objectif suggéré |
| invalidation | BROKEN / EXPIRED |
| fixtures graphiques/données | `scripts/zones_chart.py` + 4 scénarios testés |
| **zones reproductibles** | **vérifié** octet pour octet |
| **exploitables par API** | **vérifié** (3 endpoints, testés) |

**Phase 3 atteinte.**

---

## 11. Phase suivante

**La phase 0 (audit) reste due** — et devient bloquante : sans
`business-rules-matrix.md` et ses IDs `RISK-xxx`, le Risk Engine de la phase 4
coderait des règles sans identifiants stables pour ses refus, alors que le
document impose que ces IDs apparaissent dans les logs, refus, audits et tests.

Ensuite **Phase 4 — Risk Engine** : le composant le plus strict du système,
sans aucun LLM. `RiskState`, machine à verrous journaliers, reset atomique,
classifieur 0,5/0,75/1 %, sizing depuis le stop, **recalcul systématique du
R/R** (ne jamais faire confiance à la valeur transmise), budget journalier,
exposition par devise, API `/risk/*` sans aucun endpoint d'override, et les
50+ tests de scénarios exigés par PLAN §59.
