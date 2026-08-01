# HERMES FOREX — PLAN D’IMPLÉMENTATION TECHNIQUE DÉTAILLÉ

## 0. Rôle de ce document

Ce document est le **plan d’implémentation opérationnel** du système Forex autonome basé sur Hermes.

Il est complémentaire de :

```text
HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md
```

Le document `MASTER_IMPLEMENTATION_SPEC` définit :

- l’architecture cible ;
- les responsabilités ;
- les composants ;
- les contraintes métier ;
- les phases générales.

Le présent document définit **comment réaliser concrètement chaque phase**, dans quel ordre, avec quels services, quels contrats, quelles structures de données, quels tests et quels critères de sortie.

L’agent de développement doit utiliser :

```text
MASTER_IMPLEMENTATION_SPEC
+
PLAN_IMPLEMENTATION_DETAILLE
+
documents métier fundamental / technical / risk
```

comme ensemble de référence.

En cas de conflit :

```text
règles de sécurité
>
documents métier validés
>
MASTER_IMPLEMENTATION_SPEC
>
PLAN_IMPLEMENTATION_DETAILLE
>
choix d’implémentation local
```

Aucune règle métier ne doit être inventée pour « compléter » silencieusement un manque.

Lorsqu’un point métier est ambigu :

1. l’identifier ;
2. le rendre configurable si possible ;
3. documenter le choix ;
4. ne pas optimiser arbitrairement le comportement.

---

# 1. Méthode générale d’implémentation

Le système doit être développé par incréments.

Chaque phase doit produire :

- du code exécutable ;
- des tests verts ;
- une documentation ;
- des contrats de données stables ;
- un environnement reproductible ;
- une migration DB si nécessaire ;
- des métriques minimales ;
- un scénario de démonstration.

Il est interdit de créer l’ensemble des services puis de tenter une intégration finale.

La règle doit être :

```text
Build
→ Test
→ Integrate
→ Observe
→ Stabilize
→ Next Phase
```

---

# 2. Stack technique de référence

La stack exacte peut être adaptée après audit d’Hermes, mais le plan part de la base suivante.

## Backend

```text
Python 3.12+
FastAPI
Pydantic v2
SQLAlchemy 2.x
Alembic
asyncio
httpx
```

## Base de données

```text
PostgreSQL
```

Extensions possibles :

```text
pgvector
TimescaleDB
```

uniquement lorsqu’elles apportent une valeur claire.

## Queue / Event Bus

MVP :

```text
PostgreSQL outbox + worker
```

ou :

```text
Redis Streams
```

si la gestion événementielle devient trop complexe.

Éviter Kafka pour le MVP.

## Conteneurisation

```text
Docker
Docker Compose
```

## Tests

```text
pytest
pytest-asyncio
hypothesis
```

## Observabilité

```text
structlog / logging JSON
Prometheus metrics
Grafana optionnel
OpenTelemetry lorsque nécessaire
```

## Calcul numérique

```text
pandas
numpy
scipy
```

Les calculs financiers sensibles utilisent :

```text
Decimal
```

lorsqu’une erreur d’arrondi monétaire peut avoir un impact.

---

# 3. Arborescence initiale

Créer dès la phase 1 :

```text
hermes-forex/
├── README.md
├── pyproject.toml
├── docker-compose.yml
├── .env.example
├── Makefile
├── docs/
│   ├── strategies/
│   ├── architecture/
│   ├── implementation/
│   ├── runbooks/
│   └── adr/
├── hermes/
│   ├── SOUL.md
│   ├── config/
│   ├── skills/
│   └── prompts/
├── apps/
│   ├── control_api/
│   ├── watcher/
│   ├── scheduler/
│   ├── post_trade/
│   └── workers/
├── engines/
│   ├── technical/
│   ├── zones/
│   ├── risk/
│   └── portfolio/
├── gateways/
│   └── execution/
├── mcp/
│   ├── market_data/
│   ├── macro_data/
│   ├── technical_analysis/
│   ├── portfolio/
│   ├── risk/
│   └── broker/
├── agents/
│   ├── fundamental/
│   ├── technical/
│   ├── portfolio/
│   ├── review/
│   └── post_trade/
├── domain/
│   ├── models/
│   ├── enums/
│   ├── services/
│   └── events/
├── schemas/
├── infrastructure/
│   ├── db/
│   ├── broker/
│   ├── market_data/
│   ├── macro_data/
│   ├── queue/
│   ├── logging/
│   └── metrics/
├── db/
│   ├── migrations/
│   └── seeds/
├── scripts/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── simulation/
│   ├── regression/
│   └── fixtures/
└── deploy/
    ├── docker/
    ├── systemd/
    └── backup/
```

Après audit du framework Hermes, adapter uniquement les répertoires spécifiques au framework.

---

# 4. Conventions transversales

## IDs

Tous les objets critiques utilisent des UUID.

Exemples :

```text
setup_id
decision_id
event_id
position_id
report_id
risk_evaluation_id
execution_request_id
lesson_id
```

## Temps

Tout stocker en :

```text
UTC
```

Utiliser des datetime timezone-aware.

## Versionnement

Chaque résultat critique contient :

```text
strategy_version
algorithm_version
schema_version
```

## Correlation ID

Chaque cycle décisionnel doit avoir :

```text
correlation_id
```

permettant de reconstruire :

```text
event
→ analyse
→ décision
→ risk
→ exécution
→ position
→ clôture
→ post-trade
```

## Idempotence

Toute commande critique doit être rejouable sans produire d’effet double.

---

# PHASE 0 — AUDIT DES DOCUMENTS ET DU FRAMEWORK HERMES

# 5. Objectif Phase 0

Avant d’écrire le cœur du système, comprendre :

- les règles métier exactes ;
- la version Hermes ciblée ;
- les primitives réellement disponibles ;
- les contraintes du broker ;
- les capacités du VPS.

---

# 6. Étape 0.1 — Inventaire documentaire

L’agent doit scanner le dossier du projet et identifier au minimum :

```text
stratégie fondamentale
stratégie technique
risk / money management
MASTER_IMPLEMENTATION_SPEC
fonctionnement complet
```

Créer :

```text
docs/architecture/source-documents.md
```

avec :

```text
nom
hash SHA256
version
date
rôle
```

Objectif :

pouvoir savoir exactement quelles règles étaient utilisées par une version du système.

---

# 7. Étape 0.2 — Extraction des règles métier

Créer :

```text
docs/architecture/business-rules-matrix.md
```

Format conseillé :

| ID | Domaine | Règle | Type | Configurable | Source |
|---|---|---|---|---|---|

Exemple :

```text
RISK-001
Daily risk <= 2 %
HARD_GATE
non modifiable par LLM
risk.md
```

Créer des IDs stables :

```text
FUND-xxx
TECH-xxx
RISK-xxx
EXEC-xxx
SYSTEM-xxx
```

Ces IDs seront utilisés dans :

- logs ;
- refus ;
- audits ;
- tests ;
- dashboard.

---

# 8. Étape 0.3 — Audit Hermes

Installer ou inspecter la version cible.

Documenter dans :

```text
docs/architecture/hermes-framework-audit.md
```

Vérifier concrètement :

```text
installation
CLI
mode headless
serveur/API
profiles
SOUL
skills
MCP
delegation/subagents
sessions
memory
cron/scheduler
hooks/events
permissions/outils
configuration modèle
```

Pour chaque primitive :

```text
SUPPORTED
NOT_SUPPORTED
PARTIAL
CUSTOM_REQUIRED
```

Ne jamais coder contre une API supposée.

---

# 9. Étape 0.4 — Audit broker

Créer :

```text
docs/architecture/broker-audit.md
```

Vérifier :

- auth ;
- environnement démo ;
- rate limits ;
- quotes ;
- historique ;
- orders ;
- stops ;
- TP ;
- modifications ;
- fills ;
- position reconciliation ;
- trading hours ;
- erreurs API.

Créer ensuite une interface interne abstraite :

```python
class BrokerAdapter:
    get_account()
    get_positions()
    get_orders()
    place_order()
    cancel_order()
    modify_stop()
    modify_target()
    close_position()
```

Le reste du système ne dépend jamais directement de l’API native du broker.

---

# 10. Étape 0.5 — ADR

Créer :

```text
docs/adr/
```

ADR minimum :

```text
001-database.md
002-event-bus.md
003-broker-adapter.md
004-hermes-integration.md
005-time-series-storage.md
006-risk-engine-boundary.md
```

---

# 11. Critères de sortie Phase 0

La phase est terminée lorsque :

- tous les documents sont identifiés ;
- les règles sont extraites ;
- la version Hermes est connue ;
- les primitives disponibles sont vérifiées ;
- le broker démo est compris ;
- aucune API fondamentale n’est supposée ;
- les choix techniques majeurs sont documentés.

---

# PHASE 1 — FONDATION DU PROJET

# 12. Objectif Phase 1

Créer un environnement reproductible, sans logique métier complexe.

---

# 13. Étape 1.1 — Initialisation repo

Créer :

```text
pyproject.toml
README.md
Makefile
docker-compose.yml
.env.example
.gitignore
pre-commit
```

Commandes standard :

```text
make setup
make test
make lint
make up
make down
make migrate
```

---

# 14. Étape 1.2 — Configuration

Créer un module de configuration central.

Exemple :

```python
class Settings(BaseSettings):
    environment: Literal["dev", "test", "demo", "live"]
    demo_mode: bool = True
    database_url: str
    broker_base_url: str
```

Règle :

```text
demo_mode = true
```

par défaut.

Pour activer le live dans le futur, exiger plusieurs contrôles explicites.

---

# 15. Étape 1.3 — Base PostgreSQL

Créer les premières tables :

```text
strategy_versions
events
system_health
audit_log
```

Créer les migrations Alembic.

Chaque table inclut :

```text
id
created_at
updated_at
```

---

# 16. Étape 1.4 — Schemas

Créer Pydantic schemas :

```text
Money
Price
Pair
Timeframe
StrategyVersion
EventEnvelope
HealthStatus
```

Ne pas utiliser des dictionnaires libres pour les objets critiques.

---

# 17. Étape 1.5 — Logs

Tous les logs doivent être JSON.

Champs minimum :

```text
timestamp
level
service
message
correlation_id
event_id
decision_id
pair
```

Ne jamais logger :

```text
API keys
access tokens
credentials
```

---

# 18. Étape 1.6 — Health checks

Chaque service expose :

```text
/health/live
/health/ready
```

`ready` vérifie ses dépendances.

---

# 19. Étape 1.7 — CI

Pipeline :

```text
lint
typecheck
unit tests
migration check
docker build
```

---

# 20. Critères de sortie Phase 1

Le projet peut être cloné sur une machine vierge et lancé avec quelques commandes.

---

# PHASE 2 — MARKET DATA ET TECHNICAL ENGINE

# 21. Objectif Phase 2

Construire une couche technique entièrement déterministe.

---

# 22. Modèle Candle

Créer :

```python
class Candle:
    pair
    timeframe
    open_time
    close_time
    open
    high
    low
    close
    volume_or_tick_volume
    source
```

Contraintes :

```text
unique(pair, timeframe, open_time, source)
```

---

# 23. Ingestion OHLC

Créer :

```text
MarketDataProvider
```

Puis :

```text
BrokerMarketDataProvider
MockMarketDataProvider
HistoricalReplayProvider
```

Pipeline :

```text
fetch
→ validate
→ normalize
→ deduplicate
→ persist
```

---

# 24. Bougies fermées uniquement

Les analyses structurelles doivent distinguer :

```text
closed candle
live candle
```

Une confirmation basée sur une bougie H1 ne doit pas utiliser une bougie non clôturée.

---

# 25. Indicateurs

Créer fonctions pures :

```text
ema(series, period)
atr(candles, period)
rsi(series, period)
bollinger(series, period, stddev)
```

Résultats versionnés.

Exemple :

```json
{
  "name": "ATR",
  "period": 14,
  "value": 0.0012,
  "algorithm_version": "1.0.0"
}
```

---

# 26. Détection swings

Implémenter une interface :

```python
detect_swings(candles, config) -> list[Swing]
```

Swing :

```text
HIGH / LOW
timestamp
price
prominence
atr_distance
confirmed_at
```

Important :

`confirmed_at` doit être postérieur au swing lorsque l’algorithme nécessite des bougies futures de confirmation.

En backtest, le swing ne peut être utilisé avant `confirmed_at`.

---

# 27. Dow Engine

Entrées :

```text
confirmed swings
```

Sortie :

```text
BULLISH
BEARISH
RANGE
TRANSITION
UNKNOWN
```

avec :

```text
last_high
last_low
sequence
break_of_structure
```

---

# 28. Candlestick patterns

Créer des règles déterministes.

Minimum :

```text
bullish engulfing
bearish engulfing
pin bar
hammer
shooting star
morning star optional
evening star optional
```

Retourner :

```text
pattern
direction
strength
candle timestamps
```

---

# 29. Confirmation Engine

Créer :

```python
evaluate_confirmation(signal_pattern, next_closed_candle, zone)
```

Exemple bullish :

```text
clôture dans le bon sens
maintien hors invalidation
éventuel dépassement high pattern
```

Les règles doivent venir du document technique.

---

# 30. Volatility State

Calculer ATR percentile sur fenêtre historique.

Sortie :

```text
LOW
NORMAL
HIGH
EXTREME
```

Conserver le percentile brut.

---

# 31. Price Extension

Créer métrique :

```text
distance_from_reference / ATR
```

Référence possible :

- zone ;
- EMA ;
- dernier breakout.

Ne pas convertir cette métrique en décision métier à ce stade.

---

# 32. API Technical Engine

Endpoints internes :

```text
/technical/{pair}/{timeframe}/snapshot
/technical/{pair}/multi-timeframe
```

Réponse exemple :

```json
{
  "pair": "EUR_USD",
  "as_of": "...",
  "timeframes": {
    "D1": {},
    "H4": {},
    "H1": {}
  }
}
```

---

# 33. Tests Phase 2

Fixtures fixes :

```text
trend bullish
trend bearish
range
engulfing
ATR spike
Bollinger squeeze
```

Property tests :

- EMA deterministic ;
- no NaN après warmup ;
- RSI entre 0 et 100 ;
- ATR >= 0.

---

# 34. Critères de sortie Phase 2

Un dataset historique donné produit exactement les mêmes indicateurs à chaque exécution.

---

# PHASE 3 — ZONE ENGINE MULTI-TIMEFRAME

# 35. Objectif

Transformer les swings et réactions de prix en zones déterministes.

---

# 36. Modèle Zone

```text
zone_id
pair
timeframe
type
lower_bound
upper_bound
score
touch_count
first_seen_at
last_reaction_at
confirmed_at
status
algorithm_version
```

Statuts :

```text
CANDIDATE
ACTIVE
BROKEN
FLIPPED
EXPIRED
```

---

# 37. Génération des candidats

Sources :

```text
swing highs
swing lows
consolidations
breakout origins
reaction clusters
```

---

# 38. Clustering

Commencer simple :

```text
distance(price_a, price_b) <= k × ATR
```

Regrouper les niveaux proches.

Éviter un algorithme ML complexe au début.

---

# 39. Largeur de zone

Calcul :

```text
center
± buffer
```

Buffer normalisé par ATR.

Rendre configurable :

```yaml
zone:
  atr_buffer_factor: ...
```

---

# 40. Scoring zones

Créer score séparé des règles de décision.

Composantes :

```text
timeframe weight
touch count
reaction amplitude
recency
multi-timeframe confluence
role flip
```

Conserver les sous-scores pour audit.

---

# 41. Multi-timeframe confluence

Si deux zones se chevauchent :

```text
W1 + D1
D1 + H4
```

créer relation de confluence.

Ne pas nécessairement fusionner physiquement les zones de timeframes différents.

---

# 42. Obstacle Engine

Fonction critique :

```python
find_obstacles(pair, direction, entry, target, zones)
```

Retour :

```text
zones between entry and target
nearest obstacle
strongest obstacle
distance in ATR
```

Cette fonction alimente le Technical Agent et le Risk Engine.

---

# 43. Visual validation

Créer script exportant :

```text
candles + zones
```

vers HTML/PNG pour inspection humaine pendant développement.

Ce rendu sert au debug, pas à la logique runtime.

---

# 44. Tests Phase 3

Scénarios :

```text
weekly resistance blocks daily target
support flip after breakout
multiple H1 zones inside one Daily zone
broken zone
```

---

# PHASE 4 — RISK ENGINE

# 45. Objectif

Créer le composant le plus strict du système.

Aucun LLM.

---

# 46. Modèle RiskState

```text
reference_equity
daily_risk_limit
daily_risk_reserved
daily_realized_loss
new_trades_today
closed_wins_today
closed_losses_today
open_positions
lock_state
reset_at
```

---

# 47. Lock State Machine

Implémenter :

```text
ACTIVE
LOCKED_WIN
LOCKED_TWO_LOSSES
LOCKED_MAX_TRADES
LOCKED_MAX_OPEN_POSITIONS
LOCKED_RISK_BUDGET
LOCKED_PORTFOLIO_RISK
KILL_SWITCH
```

---

# 48. Reset journalier

Créer transaction atomique :

```text
snapshot previous day
→ reset counters
→ preserve open positions
→ compute reference equity
```

Tester DST et timezone en restant UTC.

---

# 49. Trade Risk Classifier

Entrée :

```text
fundamental quality
technical quality
R/R
volatility
event risk
portfolio state
```

Sortie autorisée :

```text
0.5
0.75
1.0
```

Le moteur ne doit pas inventer un pourcentage intermédiaire.

La logique initiale doit être configurable.

---

# 50. Sizing

Créer :

```python
calculate_position_size(equity, risk_pct, entry, stop, instrument_metadata)
```

Inclure :

- pip size ;
- pip value ;
- contract size ;
- quote currency ;
- account currency.

Prévoir conversion FX déterministe si nécessaire.

---

# 51. R/R

Le Risk Engine recalcule lui-même :

```text
abs(target-entry) / abs(entry-stop)
```

Ne jamais faire confiance au R/R fourni par Hermes.

Si :

```text
R/R < 1.5
```

refus immédiat.

---

# 52. Daily budget

Le moteur calcule :

```text
risk reserved
+
realized losses
+
proposed risk
```

et vérifie le plafond 2 %.

---

# 53. Open positions

Vérifier :

```text
open_positions < 3
```

avant nouveau trade.

---

# 54. Daily trade count

Vérifier :

```text
new_trades_today < 2
```

---

# 55. Win lock

Dès qu’un trade clôturé présente PnL positif :

```text
LOCKED_WIN
```

Aucun nouveau trade.

---

# 56. SL lock

Premier SL :

```text
continue possible
```

Deuxième SL :

```text
LOCKED_TWO_LOSSES
```

---

# 57. Correlation Engine

MVP :

utiliser exposition par devise plutôt qu’un modèle de corrélation avancé.

Transformer :

```text
LONG EUR/USD
```

en :

```text
EUR + exposure
USD - exposure
```

Même logique pour les autres paires.

Plus tard ajouter matrice de corrélations historiques.

---

# 58. Risk API

```text
POST /risk/evaluate
POST /risk/size
GET /risk/state
GET /risk/budget
GET /risk/slots
POST /risk/kill-switch
```

Aucun endpoint :

```text
override_limits
```

---

# 59. Tests Phase 4

Créer au minimum 50+ tests de scénarios.

Cas obligatoires :

- 0,5 % ;
- 0,75 % ;
- 1 % ;
- >1 % rejet ;
- 2 % daily ;
- 2 trades max ;
- 3 positions ;
- 1 win ;
- 1 SL ;
- 2 SL ;
- overnight positions ;
- pending risk ;
- R/R 1.49 ;
- R/R 1.50 ;
- broker mismatch ;
- duplicate close event.

---

# PHASE 5 — MOCK BROKER, BROKER DEMO ET EXECUTION GATEWAY

# 60. MockBroker d’abord

Créer un broker simulé capable de :

```text
place
fill
cancel
modify
close
trigger SL
trigger TP
simulate slippage
disconnect
```

---

# 61. Modèle Order

```text
order_id
client_order_id
decision_id
pair
direction
type
requested_price
filled_price
quantity
stop
target
status
created_at
filled_at
```

---

# 62. Approval Token

Après Risk :

```text
approval_id
decision_id
max_quantity
entry constraints
stop
target
expires_at
signature
```

Le Gateway vérifie le token.

---

# 63. Execution Request

```json
{
  "execution_request_id": "...",
  "decision_id": "...",
  "approval_id": "...",
  "pair": "EUR_USD",
  "side": "BUY",
  "quantity": "...",
  "stop": "...",
  "target": "..."
}
```

---

# 64. Idempotence execution

Contrainte DB :

```text
unique(execution_request_id)
```

et :

```text
unique(client_order_id)
```

---

# 65. Broker reconciliation

Toutes les X secondes/minutes :

```text
broker positions
vs
local positions
```

Détecter :

```text
missing local
missing broker
quantity mismatch
stop mismatch
target mismatch
```

Incohérence critique :

```text
KILL_SWITCH
```

---

# 66. Connecteur démo réel

Adapter le `BrokerAdapter`.

Ne modifier aucun service métier.

---

# PHASE 6 — MCP

# 67. Objectif

Exposer les capacités sous forme d’outils contrôlés.

---

# 68. Market Data MCP

Tools :

```text
get_quote
get_ohlc
get_spread
get_session
get_historical_data
get_market_status
```

Read-only.

---

# 69. Macro Data MCP

Tools :

```text
get_economic_calendar
get_release
get_consensus
get_rate_data
get_central_bank_data
get_macro_series
```

Read-only.

---

# 70. Technical Analysis MCP

Tools :

```text
get_dow_structure
get_zones
get_indicators
get_patterns
get_confirmation_state
get_technical_snapshot
```

Read-only.

---

# 71. Portfolio MCP

Tools :

```text
get_positions
get_orders
get_exposure
get_pnl
get_portfolio_snapshot
```

Read-only.

---

# 72. Risk MCP

Tools :

```text
evaluate_trade
calculate_position_size
get_risk_state
get_remaining_budget
get_trade_slots
```

Hermes peut appeler `evaluate_trade`, mais aucun outil ne modifie les limites.

---

# 73. Broker MCP

Séparer éventuellement :

```text
broker-read
broker-write
```

Les analystes n’ont accès qu’au read.

Le write est réservé au Gateway.

---

# 74. Tests permissions MCP

Tester explicitement :

```text
Technical Agent cannot place order
Fundamental Agent cannot close position
Hermes cannot call raw broker write if architecture Gateway chosen
```

---

# PHASE 7 — HERMES ORCHESTRATOR ET SKILLS

# 75. Profil Hermes

Créer le profile Trading.

Inclure :

```text
SOUL
skills
MCP config
model config
session persistence
```

---

# 76. SOUL

Le SOUL doit contenir les invariants comportementaux.

Exemples :

```text
You are the unique business decision maker.
Never invent market data.
All specialists report to you.
Risk Engine has veto.
WAIT is acceptable.
NO_TRADE is acceptable.
Never bypass execution controls.
```

---

# 77. Skills

Chaque skill contient :

```text
purpose
inputs
procedure
tools
output schema
stop conditions
forbidden actions
strategy version reference
```

Exemple skill `forex-technical-analysis` :

```text
1 load fundamental bias
2 request technical snapshot
3 inspect Dow
4 inspect zones
5 inspect indicators
6 inspect entry confirmation
7 validate obstacle
8 build candidate
```

---

# 78. Hermes Decision Schema

Créer schéma strict.

Hermes ne répond jamais en texte libre pour la décision exécutable.

Le texte explicatif est un champ du JSON.

---

# 79. Persistence before action

Séquence :

```text
Hermes decision
→ validate schema
→ persist DB
→ risk call
```

Jamais :

```text
decision
→ broker
→ persist later
```

---

# 80. Premier scénario Hermes

Créer test E2E :

```text
fundamental bullish
technical WAIT
watch created
```

Puis événement simulé :

```text
zone entered
```

Puis :

```text
technical confirmed
Hermes TRADE
Risk approves
MockBroker fills
```

---

# PHASE 8 — AGENTS ET SOUS-AGENTS

# 81. Principe

Ne pas créer tous les agents en parallèle au début.

Commencer par les quatre principaux.

---

# 82. Fundamental Agent

Implémenter orchestrateur interne capable de déléguer.

Le sous-agent ne doit recevoir que le contexte nécessaire.

Exemple Rates Analyst :

```text
pair
currency A
currency B
current rate data
recent changes
market expectations
```

Pas tout l’historique du projet.

---

# 83. Sorties normalisées

Tous les analystes retournent :

```text
summary
facts
interpretations
risks
confidence
recommendation
sources
```

Distinction obligatoire :

```text
fact
inference
hypothesis
```

---

# 84. Technical Agent

Ne doit jamais recalculer l’indicateur à partir d’un texte.

Il appelle le MCP technique.

---

# 85. Portfolio Agent

S’appuie sur Portfolio Engine.

Ne raisonne pas sur des positions mémorisées conversationnellement.

---

# 86. Review Agent

Toujours exécuté avant un nouveau trade réel/démo autonome, sauf règles futures explicitement changées.

Il doit être adversarial sans inventer des objections.

---

# 87. Sous-agents

Ajouter progressivement :

```text
CentralBank
Rates
Inflation
Employment
Growth
Housing
RiskSentiment
NewsEvent
RelativeStrength
MarketStructure
Zones
Trend
Volatility
Momentum
Setup
Execution
```

Mesurer le coût de chacun.

Supprimer les sous-agents n’apportant pas de valeur.

---

# PHASE 9 — WATCHER ET EVENT BUS

# 88. Architecture Event Bus

MVP recommandé :

```text
events table
+
outbox
+
worker consumers
```

État événement :

```text
PENDING
PROCESSING
PROCESSED
FAILED
DEAD_LETTER
```

---

# 89. Deduplication

Chaque event possède :

```text
deduplication_key
```

Exemple :

```text
CANDLE_H1_CLOSED:EUR_USD:2026-08-01T15:00Z
```

---

# 90. WatchCondition

Modèle :

```text
watch_id
setup_id
type
pair
condition_payload
created_at
expires_at
status
last_evaluated_at
```

Types :

```text
PRICE_IN_ZONE
PRICE_BREAKS_LEVEL
CANDLE_CLOSE
MACRO_EVENT
SETUP_EXPIRY
VOLATILITY_THRESHOLD
SPREAD_THRESHOLD
```

---

# 91. Watcher Loop

Pseudo-code :

```python
while running:
    load_active_conditions()
    fetch_minimum_required_data()
    evaluate_conditions()
    emit_events()
    sleep(short_interval)
```

Ne jamais appeler Hermes ici.

---

# 92. Hermes wake dispatcher

Consumer spécifique :

```text
event
→ routing policy
→ Hermes wake request
```

Exemple :

```text
SPREAD_ABNORMAL
```

peut ne pas nécessiter Hermes si Risk Engine peut bloquer automatiquement.

---

# PHASE 10 — GESTION DES POSITIONS

# 93. Position State Machine

```text
PENDING
OPEN
MODIFICATION_PENDING
CLOSING
CLOSED
ERROR
```

---

# 94. Monitoring

À chaque update broker :

```text
price
PnL
stop distance
target distance
```

Persist snapshots à fréquence raisonnable.

---

# 95. Reanalysis triggers

Hermes est réveillé si :

```text
fundamental invalidation
major macro
zone broken
abnormal volatility
strategy-defined trigger
```

Il n’est pas réveillé pour chaque tick.

---

# 96. HOLD

`HOLD` n’entraîne aucune écriture broker.

Mais la décision doit être persistée si elle est issue d’une réanalyse importante.

---

# 97. MODIFY

Créer :

```text
ModificationProposal
```

Puis :

```text
Risk re-evaluation
→ Gateway
```

Interdiction absolue d’augmenter le risque initial via stop.

---

# 98. CLOSE

Créer `CloseProposal`.

Le Risk Engine peut autoriser la fermeture sans restriction de risque similaire à une ouverture, mais doit vérifier :

- position existe ;
- quantity cohérente ;
- aucune duplication.

---

# PHASE 11 — POST-TRADE ANALYTICS

# 99. Snapshot final

À `POSITION_CLOSED`, créer immédiatement un snapshot immuable :

```text
TradeClosureSnapshot
```

---

# 100. Timeline reconstruction

Reconstituer :

```text
fundamental analysis time
technical analysis time
decision time
risk evaluation time
order time
fill time
major events
exit time
```

---

# 101. Price path

Calculer :

```text
MAE
MFE
time to MAE
time to MFE
time in trade
```

---

# 102. Process quality

Le Post-Trade Agent ne doit pas uniquement voir :

```text
WIN / LOSS
```

Il reçoit le dossier complet.

---

# 103. PostTradeReport schema

```json
{
  "outcome": "LOSS",
  "decision_quality": 86,
  "fundamental": "CORRECT",
  "technical": "CORRECT",
  "entry_timing": "GOOD",
  "stop_quality": "TOO_TIGHT",
  "target_quality": "GOOD",
  "sizing_quality": "GOOD",
  "execution_quality": "GOOD",
  "what_worked": [],
  "what_failed": [],
  "unpredictable_factors": [],
  "candidate_lessons": []
}
```

---

# 104. Human-readable report

Générer en parallèle un Markdown lisible pour dashboard.

---

# PHASE 12 — EXPERIENCE RETRIEVAL

# 105. Feature vector structuré

Pour chaque trade :

```text
pair
direction
fundamental regime
fundamental score
technical regime
setup type
timeframes
ATR percentile
R/R
zone distances
session
macro proximity
outcome
R result
```

---

# 106. Recherche initiale

Commencer avec filtres SQL.

Exemple :

```text
same setup
same direction
same volatility bucket
similar fundamental score
```

---

# 107. Embeddings

Ajouter uniquement pour :

- texte des thèses ;
- rapports ;
- leçons.

Ne pas utiliser embeddings seuls pour calculer performance de setups.

---

# 108. SimilarTradesResponse

Retourner :

```text
sample_size
win_rate
expectancy_R
avg_R
max_drawdown_sample
common_failure_modes
validated_lessons
```

Si sample_size faible, inclure warning.

---

# PHASE 13 — VALIDATION DES LEÇONS

# 109. Candidate lesson

Une observation est enregistrée sans changer production.

---

# 110. Aggregator

Job périodique :

```text
group similar lessons
count evidence
update confidence
```

---

# 111. Test pipeline

Pour passer `UNDER_TEST` :

- sample minimum configurable ;
- hypothèse formalisée ;
- métrique cible ;
- dataset défini.

---

# 112. Backtest

Comparer :

```text
strategy current
vs
strategy + proposed change
```

---

# 113. Walk-forward

Exiger stabilité sur plusieurs fenêtres.

---

# 114. Demo shadow

La règle candidate peut être évaluée en shadow sans contrôler les trades.

---

# 115. Validation

Une nouvelle stratégie produit :

```text
strategy_version +1
```

Jamais modification silencieuse.

---

# PHASE 14 — DASHBOARD

# 116. Backend Control API

Endpoints :

```text
/status
/portfolio
/positions
/risk
/setups
/analyses
/decisions
/events
/post-trade
/lessons
/system-health
```

---

# 117. Actions

```text
POST /control/pause
POST /control/resume
POST /control/kill-switch
POST /control/request-analysis
POST /setups/{id}/cancel
POST /positions/{id}/request-close
```

Toutes les actions sont auditées.

---

# 118. Graphiques

Afficher :

```text
candles
Dow swings
W1 zones
D1 zones
H4 zones
H1 zones
EMA
Bollinger
entry
SL
TP
```

Les zones viennent du Zone Engine.

Ne pas laisser le frontend les recalculer.

---

# 119. Hermes Decision View

Afficher :

```text
fundamental report
technical report
portfolio report
review report
historical context
decision
risk result
```

---

# PHASE 15 — HARDENING VPS

# 120. Docker Compose production-like

Services :

```text
postgres
control-api
technical-engine
zone-engine
risk-engine
watcher
scheduler
event-worker
execution-gateway
broker-mcp
other-mcp
hermes
```

---

# 121. Restart policy

```yaml
restart: unless-stopped
```

sauf services devant rester manuellement stoppés après incident.

---

# 122. Startup order

Ne pas dépendre uniquement de `depends_on`.

Chaque service doit attendre son dependency health.

---

# 123. Reconciliation au boot

Avant `TRADING_ENABLED` :

```text
DB healthy
broker healthy
positions reconciled
orders reconciled
risk state reconstructed
watch conditions restored
clock synced
```

---

# 124. Backups

PostgreSQL :

```text
daily
encrypted
retention policy
restore test
```

---

# 125. Log rotation

Éviter saturation disque.

---

# 126. NTP

Horloge système fiable obligatoire.

---

# 127. Secrets

Permissions filesystem strictes.

Ne jamais les intégrer à image Docker.

---

# 128. Chaos tests

Simuler :

```text
kill watcher
kill DB
restart gateway
network timeout
broker timeout
duplicate fill
delayed event
```

---

# PHASE 16 — LONG DEMO BURN-IN

# 129. Modes

Commencer :

```text
OBSERVE
```

puis :

```text
SHADOW
```

puis :

```text
DEMO_MANUAL_APPROVAL
```

puis :

```text
DEMO_AUTONOMOUS
```

---

# 130. Observe

Aucun ordre.

Valider :

- data ;
- zones ;
- agents ;
- décisions ;
- watcher.

---

# 131. Shadow

Hermes produit les trades hypothétiques.

Calculer performance contrefactuelle.

---

# 132. Demo Manual

Risk + Gateway + broker démo actifs.

Un humain confirme l’exécution.

---

# 133. Demo Autonomous

Plus de confirmation humaine.

Kill switch toujours disponible.

---

# 134. Burn-in duration

Ne pas définir uniquement un nombre de jours.

Exiger aussi :

```text
N decisions
N trades
multiple market regimes
multiple major macro events
at least one broker disconnect simulation
at least one restart with position open
```

---

# 135. Métriques burn-in

Techniques :

```text
uptime
event processing latency
Hermes latency
MCP error rate
broker error rate
reconciliation mismatches
duplicate executions
```

Trading :

```text
expectancy
drawdown
win rate
profit factor
risk veto
slippage
R distribution
```

Agentiques :

```text
LLM cost
token usage
agent disagreement
review blocking rate
post-trade quality
```

---

# 136. Conditions d’échec immédiat

Suspendre autonomie si :

```text
duplicate order
risk rule violation
position not reconciled
unknown exposure
wrong stop size
wrong account mode
data timestamp corruption
look-ahead detected
```

---

# 137. Ordre exact recommandé de développement

```text
0 Audit
1 Foundation
2 Market Data + Technical Engine
3 Zone Engine
4 Risk Engine
5 Mock Broker + Gateway
6 Broker Demo
7 MCP
8 Hermes Orchestrator
9 Main Agents
10 Watcher + Event Bus
11 Autonomous Position Management
12 Post-Trade
13 Similar Experience Retrieval
14 Lesson Validation
15 Dashboard
16 VPS Hardening
17 Long Demo Burn-In
```

Ne pas avancer un composant dépendant tant que le précédent n’est pas stable.

---

# 138. Matrice des dépendances

```text
Technical Agent
depends on:
Technical Engine
Zone Engine
Market Data

Risk Engine
depends on:
Portfolio state
Broker metadata
TradeProposal

Execution Gateway
depends on:
Risk Approval
Broker Adapter

Watcher
depends on:
Market Data
Event Store
WatchConditions

Post-Trade
depends on:
Position history
Decision history
Market history

Experience Retrieval
depends on:
Post-Trade reports
Trade features
```

---

# 139. Interfaces critiques à stabiliser tôt

Stabiliser avant phase agentique :

```text
TechnicalSnapshot
Zone
TradeProposal
RiskEvaluation
ExecutionRequest
EventEnvelope
Position
WatchCondition
```

Les prompts d’agents doivent dépendre de ces schémas, pas de texte informel.

---

# 140. Exemple de cycle d’intégration complet

## Fundamental

```text
Scheduler
→ Hermes
→ Fundamental Agent
→ report
```

## Technical

```text
Hermes
→ Technical MCP
→ Technical Agent
→ WAIT
```

## Watch

```text
Hermes
→ create WatchCondition
```

## Trigger

```text
Watcher
→ Event
→ Hermes
```

## Decision

```text
Technical refresh
→ Portfolio
→ Review
→ Hermes TRADE
```

## Risk

```text
TradeProposal
→ Risk Engine
→ APPROVED 0.75 %
```

## Execute

```text
Approval
→ Gateway
→ Broker
→ fill
```

## Monitor

```text
Watcher
→ relevant events only
```

## Close

```text
Broker
→ POSITION_CLOSED
```

## Learn

```text
Post-Trade
→ Lesson candidate
→ Experience Store
```

---

# 141. Checklist de fin de phase pour l’agent de codage

À la fin de chaque phase, l’agent doit fournir :

```text
1. fichiers créés/modifiés
2. architecture réalisée
3. migrations
4. tests unitaires
5. tests intégration
6. commandes d’exécution
7. configuration nécessaire
8. limitations
9. risques connus
10. critères de sortie validés
11. prochaine phase
```

---

# 142. Documentation vivante

Maintenir :

```text
docs/architecture/current-state.md
```

Après chaque phase.

Ce document décrit ce qui existe réellement, pas ce qui est prévu.

---

# 143. TODO management

Créer :

```text
docs/implementation/backlog.md
```

Chaque TODO doit avoir :

```text
ID
priority
phase
dependency
reason
status
```

---

# 144. Definition of Done d’un service

Un service n’est pas terminé tant qu’il ne possède pas :

- interface ;
- schémas ;
- tests ;
- health check ;
- logs ;
- métriques ;
- documentation ;
- gestion erreurs ;
- timeouts ;
- retries si nécessaire ;
- idempotence si critique ;
- Docker config.

---

# 145. Definition of Done du Risk Engine

En plus :

- règles codées ;
- règle par ID métier ;
- couverture tests élevée ;
- aucun override ;
- propriétés testées ;
- atomicité DB.

---

# 146. Definition of Done de l’Execution Gateway

En plus :

- approval obligatoire ;
- idempotence ;
- reconciliation ;
- mock broker ;
- demo broker ;
- logs sans secrets ;
- retry sûr.

---

# 147. Definition of Done de l’Orchestrateur Hermes

Hermes doit :

- recevoir tous les rapports ;
- être le seul décideur métier ;
- produire JSON valide ;
- persister avant action ;
- ne pas posséder les secrets broker ;
- accepter Risk veto ;
- gérer WAIT ;
- créer des WatchConditions ;
- reprendre le contexte après wake ;
- intégrer les expériences passées.

---

# 148. Definition of Done du Watcher

Il doit :

- fonctionner sans LLM ;
- supporter restart ;
- dédupliquer ;
- respecter expiration ;
- ne pas spammer Hermes ;
- persister l’état ;
- mesurer sa latence.

---

# 149. Definition of Done Post-Trade

Chaque trade clôturé doit produire exactement un rapport.

Un retry ne crée pas deux rapports.

---

# 150. Sécurité du mode démo

Au démarrage :

```text
assert broker_environment == DEMO
```

Si non :

```text
TRADING_DISABLED
```

Le live futur nécessitera une procédure distincte.

---

# 151. Gestion des erreurs LLM

Si un agent :

- timeout ;
- JSON invalide ;
- contradiction interne ;
- tool failure ;

Hermes ne doit pas deviner.

Résultat possible :

```text
ANALYSIS_INCOMPLETE
→ WAIT / NO_TRADE
```

---

# 152. Fallback modèles

Un fallback peut être utilisé pour analyse, mais jamais pour contourner une indisponibilité de données.

---

# 153. Limites de coûts

Ajouter budgets :

```text
per agent call
per day
per analysis cycle
```

Si budget dépassé :

- arrêter analyses secondaires ;
- préserver gestion des positions ouvertes ;
- alerter.

---

# 154. Priorité runtime

Priorité :

```text
open position safety
>
risk
>
broker state
>
events
>
new opportunity analysis
>
learning jobs
>
dashboard
```

---

# 155. Récupération après panne

Après panne :

```text
1 broker reconciliation
2 position reconstruction
3 risk reconstruction
4 active watches
5 pending events
6 Hermes context
7 resume
```

Ne jamais reprendre la recherche de nouvelles opportunités avant réconciliation.

---

# 156. Protection contre décisions obsolètes

Chaque `TradeProposal` doit contenir :

```text
expires_at
market_snapshot_id
```

Risk Engine ou Gateway refuse une décision expirée.

---

# 157. Protection contre données obsolètes

Chaque analyse doit inclure :

```text
data_as_of
```

Si les données sont trop anciennes :

```text
STALE_DATA
```

---

# 158. Source provenance

Les données critiques doivent inclure :

```text
provider
source_id
retrieved_at
```

---

# 159. Tests de non-régression métier

Créer scénarios lisibles :

```text
scenario_win_lock.yaml
scenario_two_losses.yaml
scenario_weekly_zone_blocks_tp.yaml
scenario_rr_below_1_5.yaml
scenario_three_open_positions.yaml
scenario_wait_confirmation.yaml
```

Lancer à chaque CI.

---

# 160. Résultat final attendu

À la fin du plan, le système doit être capable de fonctionner ainsi :

```text
Market/Macro data arrive
        ↓
Hermes sélectionne une opportunité
        ↓
Agents analysent
        ↓
Hermes reçoit tout
        ↓
Hermes WAIT ou décide
        ↓
Watcher surveille
        ↓
Nouvel événement
        ↓
Hermes reprend le contexte
        ↓
Review
        ↓
TradeProposal
        ↓
Risk Engine
        ↓
Execution Gateway
        ↓
Broker Demo
        ↓
Position Monitoring
        ↓
Close
        ↓
Post-Trade
        ↓
Lesson
        ↓
Future context
```

Tout le système doit rester :

```text
auditable
reproductible
résilient
versionné
déterministe sur le risque
centralisé sur Hermes pour la décision
```

---

# 161. Instruction finale à l’agent de développement

Ne pas interpréter ce plan comme une invitation à coder tout le système immédiatement.

Pour chaque phase :

```text
Read requirements
→ Implement minimal complete slice
→ Test
→ Demonstrate
→ Document
→ Stabilize
→ Continue
```

Ne jamais sacrifier :

```text
sécurité
intégrité des données
idempotence
risk management
auditabilité
```

pour accélérer l’implémentation.

Le projet est considéré réussi lorsque Hermes peut fonctionner de manière autonome pendant une longue période en environnement démo, avec un cycle complet :

```text
analyse
→ décision
→ contrôle risque
→ exécution
→ surveillance
→ clôture
→ post-analyse
→ mémoire
```

sans intervention humaine nécessaire pour le fonctionnement nominal, tout en conservant un contrôle humain immédiat via pause et kill switch.
