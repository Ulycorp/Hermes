# Rapport de fin de phase 2 — Market Data + Technical Engine

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés / modifiés

### Domaine
- `domain/enums/technical.py` — DowRegime, SwingKind, CandlePatternType,
  PatternDirection, VolatilityState, EmaAlignment, MomentumDirection,
  ConfirmationStatus.
- `domain/models/market.py` — `Candle` (avec `is_closed`), `PriceInterval`.
- `domain/models/technical.py` — IndicatorValue, EmaSet, RsiIndicator,
  BollingerBands, Swing, DowStructure, PatternMatch, ConfirmationAssessment,
  PatternSignal, VolatilityAssessment, PriceExtension, TimeframeTechnicals,
  **TechnicalSnapshot** (interface critique, PLAN §139).

### Moteur (`engines/technical/`) — zéro LLM, zéro horloge murale
- `versions.py` — `ENGINE_VERSION` + `algorithm_version` par module.
- `config.py` — tous les paramètres « à valider par backtest » centralisés,
  figés, avec empreinte SHA256 (`config_fingerprint`).
- `indicators.py` — SMA, EMA, RSI (Wilder), ATR (Wilder), Bollinger
  (écart-type de population), percentile — fonctions pures sur `Decimal`,
  listes alignées, `None` pendant le warmup.
- `series.py` — `prepare_series` : **barrière anti look-ahead** (bougies
  clôturées et `close_time <= as_of` uniquement) + validation stricte
  (paire, timeframe, doublons, chevauchements → `ValueError`).
- `swings.py` — règle fractale stricte N/N, `confirmed_at` = clôture de la
  N-ième bougie suivante, prominence, `atr_distance`, filtre configurable.
- `dow.py` — étiquetage HH/LH/HL/LL/EH/EL, régimes
  BULLISH/BEARISH/RANGE/TRANSITION/UNKNOWN, `break_of_structure`.
- `candlesticks.py` — avalements, pin bar, marteau, étoile filante ;
  morning/evening star **désactivées par défaut** (le document ne les retient
  que si les tests le confirment).
- `confirmation.py` — CONFIRMED / UNCONFIRMED (→ WAIT) / REJECTED, contrôles
  détaillés, zone optionnelle (`PriceInterval` en attendant le Zone Engine).
- `volatility.py` — percentile d'ATR (brut conservé) → LOW/NORMAL/HIGH/EXTREME.
- `metrics.py` — extension de prix signée en ATR, `reward_risk_ratio` avec
  contrôle de cohérence géométrique.
- `snapshot.py` — assemblage pur : (bougies, config, as_of) → snapshot.

### Market data (`infrastructure/market_data/`)
- `provider.py` — protocoles `MarketDataProvider` / `CandleRepository`.
  **`BrokerMarketDataProvider` volontairement absent** : audit broker requis
  (phase 0), ne jamais coder contre une API supposée.
- `mock.py` — bougies pures fonctions de `(seed, pair, timeframe, index)` sur
  grille absolue : identiques quelle que soit la fenêtre demandée.
- `replay.py` — `HistoricalReplayProvider` (rejeu borné, point-in-time).
- `memory.py` — dépôt en mémoire (tests, démos), même idempotence.
- `repository.py` — dépôt PostgreSQL, `INSERT ... ON CONFLICT DO NOTHING`
  sur `uq_market_candles_identity`.
- `ingestion.py` — pipeline fetch → validate → normalize → deduplicate →
  persist, avec `IngestionReport` chiffré (aucun écart silencieux).

### Service et refactor
- `apps/common/` — `health.py` et `middleware.py` déplacés depuis
  `control_api` + `app_factory.py` : ossature commune (verrou démo, logs,
  corrélation, santé, métriques) partagée par tous les services.
- `apps/technical_engine/` — service FastAPI :
  `GET /technical/{pair}/{timeframe}/snapshot` et
  `GET /technical/{pair}/multi-timeframe` (PLAN §32). Panne du dépôt → 503
  `DATABASE_UNAVAILABLE: <type>` sans fuite de DSN.
- `Settings.service_name` par défaut vide ; chaque service applique son nom.

### Base, outillage, scripts
- `db/migrations/versions/0002_market_data.py` — table `market_candles`,
  `UNIQUE(pair, timeframe, open_time, source)`, CHECK OHLC, réversible.
- `docker-compose.yml` — service `technical-engine` (port hôte 8001).
- `scripts/technical_demo.py` — démo sans base : snapshot multi-TF + preuve
  de déterminisme octet pour octet.
- `scripts/ingest_market_data.py` — ingestion mock → PostgreSQL (rejouable).
- `schemas/` — 15 contrats (ajout `candle`, `technical_snapshot`).
- mypy étendu à `engines/` (Makefile, make.ps1, CI, pre-commit).

---

## 2. Architecture réalisée

```text
apps/technical_engine   service HTTP lecture seule
        |
engines/technical       bibliotheque pure : (bougies, config) -> resultats
        |
domain                  contrats (Candle, TechnicalSnapshot, ...)

infrastructure/market_data   providers -> ingestion -> PostgreSQL
```

Le moteur ne connaît ni la base ni le réseau ; le service ne calcule rien
lui-même. La barrière anti look-ahead est **dans le moteur**
(`prepare_series`), pas dans les appelants.

---

## 3. Migrations

`0002_market_data` (revises `0001_foundation`) : `market_candles` — seules des
bougies **clôturées** y entrent (l'ingestion écarte les bougies en formation,
d'où l'absence de colonne `is_closed`). Idempotence portée par la contrainte
d'unicité, vérifiée par test.

---

## 4-5. Tests (231 au total, tous verts ; 132 nouveaux)

**Valeurs exactes calculées à la main** : EMA période 3 (k=0,5 exact),
RSI [10,11,10,11] → 50 puis 75, ATR avec gap → TR 5,5, Bollinger 1..20 →
variance 33,25, R/R de l'exemple des documents (1.0820/1.0770/1.0920 → 2).

**Propriétés (hypothesis, dérandomisées)** : EMA déterministe et alignée,
aucune valeur non finie après warmup, RSI ∈ [0,100], ATR ≥ 0, bandes
ordonnées, et surtout **stabilité par préfixe des swings** : pour toute coupe
de la série, `swings(candles[:k])` = exactement les swings de la série
complète confirmés avant l'horizon — la formalisation du « sans look-ahead ».

**Jeux fixes imposés (PLAN §33)** : trend bullish → Dow BULLISH + pile EMA
haussière ; trend bearish ; range ; engulfing détecté ; ATR spike →
HIGH/EXTREME ; Bollinger squeeze → `squeeze=true`.

**Machines à états** : Dow (HH+HL, LH+LL, LL après haussier → TRANSITION +
BOS, LH → affaiblissement sans BOS, mixte → RANGE), confirmation (CONFIRMED /
UNCONFIRMED / REJECTED, zone perdue, bougie non clôturée → ValueError).

**Ingestion** : comptes exacts du rapport, rejeu idempotent (0 insertion,
240 conflits), bougies incomplètes écartées, provider indiscipliné rejeté
avec motifs, doublons intra-lot dédupliqués.

**API (ASGI)** : snapshot 200 conforme, ordre W1→D1→H4→H1, déterminisme via
HTTP (contenus identiques), `as_of` borne l'historique, 404 NO_MARKET_DATA,
422 (paire, timeframe, as_of naïf, count), 503 sans fuite de DSN.

---

## 6. Commandes

```bash
python scripts/technical_demo.py            # demo sans base + preuve de determinisme
python scripts/ingest_market_data.py --days 90   # avec PostgreSQL
make up                                     # stack : control-api :8000, technical-engine :8001
curl "localhost:8001/technical/EUR_USD/multi-timeframe"
make ci
```

## 7. Configuration nécessaire

Rien de nouveau d'obligatoire. `HERMES_TECHNICAL_PORT` (défaut 8001) pour le
port hôte du service. La configuration du moteur est en code
(`TechnicalEngineConfig`), figée et empreintée dans chaque snapshot.

---

## 8. Limitations

1. **Aucune donnée réelle** : mock et replay seulement. Le provider broker
   attend l'audit de la phase 0 (backlog P2-001).
2. **Le scheduler d'ingestion n'existe pas** : l'ingestion est à la demande
   (script). L'ingestion continue arrive avec le Watcher/Scheduler (phase 9+).
3. **Zones absentes** : la confirmation accepte un `PriceInterval` optionnel ;
   les vraies zones sont la phase 3. Le `signal` du snapshot est évalué sans
   zone.
4. **Docker toujours non exécuté sur ce poste** (backlog P1-006) ; la CI
   construit l'image et le nouveau service réutilise la même.
5. **Paramètres non calibrés** : seuils de percentile, ratios de patterns,
   N des swings — valeurs initiales documentées, à valider par backtest
   (backlog P2-002/P2-003, Q-004).
6. **MACD non implémenté** : le document le déclare non indispensable et
   candidat à l'ablation ; il n'entre pas dans le périmètre minimal.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Look-ahead dans les calculs | barrière centrale `prepare_series` + `confirmed_at` sur les swings + test de stabilité par préfixe |
| Dérive de résultats entre versions | `algorithm_version` par module + `config_fingerprint` par snapshot |
| Float dans la chaîne financière | indicateurs intégralement en `Decimal` ; aucun float du prix brut au snapshot |
| Doublons d'ingestion | contrainte d'unicité en base + rapport chiffré + test de rejeu |
| Panne base sur les endpoints | 503 explicite, type d'exception seul (pas de DSN), vérifié sous uvicorn |

---

## 10. Critères de sortie (PLAN §34 et MASTER §37)

| Critère | État |
|---|---|
| Mêmes entrées = mêmes sorties | **vérifié** octet pour octet (tests + démo + HTTP) |
| Sans look-ahead | **vérifié** (barrière as_of + propriété de préfixe + bougies clôturées uniquement) |
| Ingestion fetch→validate→normalize→deduplicate→persist | fait |
| Indicateurs EMA/ATR/RSI/Bollinger versionnés | fait |
| Swings avec `confirmed_at` | fait |
| Dow, chandeliers, confirmation | fait |
| Volatility state (percentile brut conservé) | fait |
| Price extension (métrique brute, pas de décision) | fait |
| API snapshot + multi-timeframe | fait, testée |
| Tests fixtures fixes + property tests | fait |
| Aucun LLM | fait |

**Phase 2 atteinte.**

---

## 11. Phase suivante

**Rappel : la phase 0 (audit) reste due** — `business-rules-matrix.md` avec
IDs stables conditionne la traçabilité des règles des phases 3 et 4, et
l'audit broker bloque la phase 5.

Ensuite **Phase 3 — Zone Engine multi-timeframe** : modèle `Zone` persisté
(CANDIDATE/ACTIVE/BROKEN/FLIPPED/EXPIRED), génération de candidats depuis les
swings (le moteur de cette phase 2 les fournit déjà), clustering `k × ATR`,
largeur adaptative, score avec sous-scores audités, confluence
multi-timeframe, `find_obstacles` (fonction critique pour TP et Risk Engine),
rendu visuel de contrôle, fixtures « weekly resistance blocks daily target »,
« support flip after breakout », « broken zone ».
