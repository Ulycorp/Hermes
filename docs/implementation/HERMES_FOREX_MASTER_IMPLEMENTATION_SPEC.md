# MASTER IMPLEMENTATION SPEC — Système autonome Forex avec Hermes

## 0. Mission de l’agent de développement

Construire un système de trading Forex agentique, autonome et durable sur VPS, dont **Hermes est l’orchestrateur principal et l’unique décideur métier**.

Le système doit pouvoir fonctionner pendant des semaines ou des mois sur un **compte démo**, sans nécessiter qu’un LLM tourne en permanence.

Les documents de stratégie déjà présents dans le dossier du projet constituent la **source de vérité métier** pour :

- l’analyse fondamentale ;
- l’analyse technique ;
- le risk management / money management.

L’agent de développement doit commencer par les identifier, les lire intégralement et en extraire les règles dans des spécifications testables. **Ne pas réinventer les stratégies dans le code.**

Ce document décrit l’architecture, les responsabilités, les interfaces et l’ordre d’implémentation.

---

# 1. Principes d’architecture non négociables

## 1.1. Hermes est l’unique décideur

Tous les agents et sous-agents sont des **analystes**.

Ils peuvent :

- collecter des informations ;
- calculer ;
- analyser ;
- produire des scénarios ;
- détecter des setups ;
- évaluer une position ;
- critiquer une thèse ;
- recommander une action.

Ils ne peuvent jamais :

- ouvrir une position ;
- fermer une position ;
- modifier un ordre ;
- décider seuls qu’un trade doit être exécuté.

Tous leurs résultats doivent revenir à **Hermes Orchestrator**.

Hermes possède la vue globale et produit les décisions métier :

```text
TRADE
WAIT
NO_TRADE

HOLD
MODIFY
CLOSE
CANCEL
```

## 1.2. Le Risk Engine possède un veto absolu

Hermes est le décideur métier, mais il ne peut jamais contourner le Risk Engine.

```text
Hermes décide TRADE
        ↓
Risk Engine
        ↓
APPROVED / REJECTED
```

Le Risk Engine ne crée pas d’opportunité et ne choisit pas de direction. Il vérifie uniquement les règles déterministes.

## 1.3. Aucun LLM dans les fonctions critiques déterministes

Doivent être calculés par du code :

- OHLC ;
- EMA ;
- ATR ;
- RSI ;
- Bollinger ;
- swings ;
- structure Dow ;
- zones ;
- ratios ;
- sizing ;
- exposition ;
- corrélations ;
- limites journalières ;
- nombre de positions ;
- spread ;
- états des ordres ;
- triggers du watcher.

Le LLM **interprète** les résultats. Il ne doit pas inventer les données.

## 1.4. Autonomie par événements

Ne jamais faire tourner Hermes continuellement pour surveiller les prix.

Architecture :

```text
Marchés / Broker / Macro
          ↓
     Watcher léger
          ↓
       Event Bus
          ↓
 condition pertinente ?
          ↓
      Wake Hermes
          ↓
     Réanalyse ciblée
```

## 1.5. Démo uniquement

La première version doit être verrouillée sur un **compte démo**.

Prévoir une architecture permettant un passage futur au réel, mais ne jamais activer le réel implicitement.

---

# 2. Architecture cible

```text
                         WEB DASHBOARD
                              │
                         Control API
                              │
                              ▼
                    HERMES ORCHESTRATOR
                      UNIQUE DÉCIDEUR
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
 Fundamental Agent      Technical Agent      Portfolio Agent
        │                     │                     │
  sous-agents            sous-agents          calculs portfolio
        └─────────────────────┼─────────────────────┘
                              ▼
                         Review Agent
                              │
                              ▼
                         HERMES FINAL
                              │
                         Trade Proposal
                              ▼
                         RISK ENGINE
                         VETO ABSOLU
                              │
                       signed approval
                              ▼
                      EXECUTION GATEWAY
                              │
                          Broker MCP
                              │
                        Broker DEMO API

 Market Data ──────┐
 Macro Data ───────┤
 Broker Events ────┼──► Watcher ─► Event Bus ─► Hermes
 Scheduler ────────┤
 System Health ────┘

 POSITION_CLOSED
       │
       ▼
 Post-Trade Analysis
       │
       ├──► Trade History
       ├──► Lessons Store
       └──► Hermes / future context

 PostgreSQL = vérité opérationnelle
 Time-series store = marché / indicateurs
 Object storage = rapports / snapshots
 Logs + Metrics + Audit = observabilité
```

---

# 3. Composants principaux

## 3.1. Hermes Orchestrator

Créer un profil Hermes exclusivement dédié au système Forex.

Responsabilités :

- recevoir les rapports des agents ;
- maintenir une vue globale ;
- demander des analyses complémentaires ;
- comparer plusieurs opportunités ;
- consulter le portefeuille ;
- consulter le contexte historique similaire ;
- demander une revue contradictoire ;
- décider ;
- créer ou mettre à jour les scénarios surveillés ;
- réagir aux événements du watcher ;
- gérer les positions existantes ;
- déclencher les analyses post-trade ;
- exploiter les enseignements historiques.

Hermes doit toujours produire une décision structurée et justifiée.

Exemple :

```json
{
  "decision": "TRADE",
  "pair": "EUR_USD",
  "direction": "LONG",
  "strategy_version": "1.0.0",
  "fundamental_thesis_id": "ft_...",
  "technical_setup_id": "ts_...",
  "entry": 1.0820,
  "stop": 1.0770,
  "target": 1.0920,
  "rr": 2.0,
  "confidence": 0.87,
  "reasons": [],
  "risks": [],
  "invalidation_conditions": [],
  "expires_at": "...",
  "decision_id": "dec_..."
}
```

Chaque décision doit être persistée avant exécution.

---

# 4. Agents principaux

## 4.1. Fundamental Agent

Applique exclusivement la stratégie fondamentale définie dans le document métier.

Entrées :

- paire ;
- horizon ;
- données macro point-in-time ;
- calendrier ;
- banques centrales ;
- taux ;
- contexte marché ;
- éventuel contexte historique.

Sortie :

```json
{
  "pair": "EUR_USD",
  "bias": "BULLISH",
  "score": 82,
  "confidence": 0.84,
  "drivers": [],
  "risks": [],
  "invalidation_conditions": [],
  "next_refresh_triggers": [],
  "summary": "..."
}
```

Il ne peut jamais exécuter un trade.

## 4.2. Technical Agent

Applique exclusivement le document de stratégie technique.

Il reçoit les **résultats calculés par le moteur technique**, pas des valeurs inventées.

Il doit intégrer :

- Dow ;
- zones multi-timeframes ;
- EMA ;
- ATR ;
- RSI ;
- Bollinger ;
- setups ;
- chandeliers ;
- confirmation ;
- entrée ;
- stop ;
- TP ;
- R/R ;
- `TRADE_CANDIDATE / WAIT / INVALID`.

## 4.3. Portfolio Agent

Produit une vue portefeuille :

- positions ;
- exposition par devise ;
- exposition par thème ;
- corrélations ;
- PnL ;
- risques ouverts ;
- concentration ;
- positions héritées ;
- opportunités concurrentes.

Il ne décide pas.

## 4.4. Review Agent

Agent contradicteur.

Il reçoit le dossier complet avant une décision importante et recherche :

- contradiction fondamentale ;
- contradiction technique ;
- zone oubliée ;
- événement macro ;
- mauvaise interprétation ;
- problème de R/R ;
- concentration ;
- hypothèse fragile ;
- données manquantes.

Il doit distinguer :

```text
BLOCKING
WARNING
INFO
```

Le rapport revient à Hermes.

## 4.5. Post-Trade Analysis Agent

Déclenché après toute clôture.

Il reconstruit le trade sans utiliser uniquement le résultat comme critère de qualité.

Il doit produire :

```text
Fundamental analysis : CORRECT / PARTIAL / WRONG
Technical analysis   : CORRECT / PARTIAL / WRONG
Entry timing         : GOOD / EARLY / LATE / BAD
Stop placement       : GOOD / TOO_TIGHT / TOO_WIDE
Target placement     : GOOD / TOO_AMBITIOUS / TOO_CONSERVATIVE
Sizing               : GOOD / TOO_HIGH / TOO_LOW
Execution            : GOOD / SLIPPAGE / ERROR
Decision quality     : 0–100
Outcome              : WIN / LOSS / FLAT
```

Puis :

- ce qui a fonctionné ;
- ce qui a échoué ;
- ce qui était imprévisible ;
- les erreurs de processus ;
- les leçons candidates ;
- les configurations similaires à rechercher.

---

# 5. Sous-agents fondamentaux

Créer des sous-agents éphémères, appelés uniquement lorsque nécessaire :

```text
CentralBankAnalyst
RatesAnalyst
InflationAnalyst
EmploymentAnalyst
GrowthAnalyst
HousingAnalyst
MacroDataAnalyst
RiskSentimentAnalyst
NewsEventAnalyst
CurrencyRelativeStrengthAnalyst
```

Chaque sous-agent doit avoir :

- une mission étroite ;
- un schéma de sortie ;
- aucune permission broker ;
- aucune permission Risk Engine d’exécution ;
- un timeout ;
- une limite de coût/tokens ;
- des sources horodatées.

Le Fundamental Agent agrège leurs rapports avant retour à Hermes.

---

# 6. Sous-agents techniques

Prévoir :

```text
MarketStructureAnalyst
ZoneAnalyst
TrendAnalyst
VolatilityAnalyst
MomentumAnalyst
SetupAnalyst
ExecutionAnalyst
```

Ils travaillent sur des données calculées.

Exemple :

```text
ZoneAnalyst
```

ne trace pas une zone “à l’œil”. Il reçoit les zones déterministes produites par le moteur et analyse leur importance pour le scénario.

---

# 7. Skills Hermes

Créer au minimum :

```text
skills/
├── forex-fundamental-analysis/
├── forex-technical-analysis/
├── dow-theory/
├── multitimeframe-zones/
├── bollinger-context/
├── candlestick-entry/
├── forex-risk-management/
├── portfolio-management/
├── event-risk/
├── trade-review/
├── post-trade-analysis/
└── trade-journal/
```

Chaque skill doit :

- expliquer son rôle ;
- référencer la version de stratégie correspondante ;
- définir les entrées ;
- définir la procédure ;
- définir les sorties ;
- définir les conditions d’arrêt ;
- interdire les actions hors périmètre.

Ne pas dupliquer intégralement les documents métier dans chaque skill.

Les skills doivent pointer vers une couche de règles versionnées.

---

# 8. MCP / interfaces d’outils

Implémenter des MCP séparés par domaine et principe du moindre privilège.

## 8.1. Market Data MCP

```text
get_quote
get_ohlc
get_spread
get_session
get_historical_data
get_market_status
```

Aucune capacité d’exécution.

## 8.2. Macro Data MCP

```text
get_economic_calendar
get_release
get_consensus
get_previous
get_actual
get_revision
get_rate_data
get_central_bank_data
get_macro_series
```

Les réponses doivent inclure :

```text
source
published_at
effective_at
retrieved_at
revision
```

afin de permettre le backtest point-in-time.

## 8.3. Technical Analysis MCP

```text
get_swings
get_dow_structure
get_zones
get_ema
get_atr
get_rsi
get_bollinger
get_candlestick_patterns
get_confirmation_state
evaluate_setup_metrics
```

Les fonctions doivent être déterministes.

## 8.4. Portfolio MCP

```text
get_positions
get_orders
get_exposure_by_currency
get_theme_exposure
get_correlations
get_realized_pnl
get_unrealized_pnl
get_daily_state
get_portfolio_snapshot
```

## 8.5. Risk MCP

```text
evaluate_trade
calculate_position_size
get_daily_risk
get_remaining_budget
get_portfolio_risk
get_trade_slots
get_risk_state
```

Ce MCP expose le Risk Engine mais ne permet jamais de modifier ses règles.

## 8.6. Broker MCP

Phase 1 : environnement démo.

Lecture :

```text
get_account
get_positions
get_orders
get_fills
```

Écriture :

```text
place_order
cancel_order
modify_stop
modify_target
close_position
```

Les outils d’écriture ne doivent être accessibles qu’à l’Execution Gateway, jamais directement aux analystes.

---

# 9. Execution Gateway

Créer une couche obligatoire entre Hermes et le broker.

Pipeline :

```text
Hermes Decision
      ↓
Risk Engine validation
      ↓
Approval Token
      ↓
Execution Gateway
      ↓
Broker MCP
```

Une requête d’exécution sans `approval_token` valide doit être refusée.

Le token doit être lié à :

```text
decision_id
pair
direction
entry constraints
stop
target
max size
expiration
```

Une modification importante impose une nouvelle validation.

---

# 10. Risk Engine

Implémenter strictement le document de money management.

Les règles doivent être dans du code/config versionné, jamais dans un prompt uniquement.

Règles centrales actuelles :

```text
Daily risk max = 2 %
Trade risk = 0,5 % à 1 %
Max new trades/day = 2
Max open positions = 3
1 closed win → no new trade that day
1 SL → second trade possible
2 SL → no new trade
Minimum R/R = 1,5
Target R/R ≈ 2 when structurally possible
No martingale
No averaging down
No revenge sizing
```

Le sizing doit suivre :

```text
structure → stop → risk budget → position size
```

et jamais l’inverse.

---

# 11. Technical Engine

Créer un service déterministe séparé.

Il doit calculer :

```text
OHLC normalization
EMA20 / EMA50 / EMA200
ATR14
RSI14
Bollinger 20/2
swing highs/lows
Dow structure
zones W1/D1/H4/H1
zone scores
distance to zones
candlestick patterns
confirmation candles
R/R
volatility state
price extension
```

Tous les algorithmes doivent être :

- testés ;
- reproductibles ;
- horodatés ;
- versionnés ;
- sans look-ahead.

---

# 12. Zone Engine

Le système des zones doit être un module explicite.

Pipeline :

```text
swings
→ niveaux significatifs
→ clustering des niveaux proches
→ intervalle de prix
→ buffer normalisé ATR
→ score
→ confluence multi-timeframe
```

Stocker :

```json
{
  "zone_id": "zone_...",
  "pair": "EUR_USD",
  "timeframe": "W1",
  "type": "RESISTANCE",
  "low": 1.1048,
  "high": 1.1092,
  "score": 91,
  "touches": 4,
  "created_at": "...",
  "last_reaction_at": "...",
  "status": "ACTIVE",
  "algorithm_version": "..."
}
```

Avant tout TP, rechercher les zones supérieures susceptibles de le bloquer.

---

# 13. Watcher

Créer un service léger 24/7.

Il ne doit pas utiliser de LLM.

Il surveille :

```text
prix
zones
breakouts
retests
clôtures H1/H4/D1
spread
ATR
Bollinger width
positions
SL
TP
pending orders
setup expiration
economic calendar
broker health
data-feed health
```

Le watcher doit être idempotent et reprendre après redémarrage.

---

# 14. Event Bus

Créer un format standard :

```json
{
  "event_id": "evt_...",
  "type": "PRICE_ZONE_ENTERED",
  "entity_id": "setup_...",
  "pair": "EUR_USD",
  "occurred_at": "...",
  "payload": {},
  "deduplication_key": "...",
  "severity": "INFO"
}
```

Événements minimum :

```text
PRICE_ZONE_ENTERED
ZONE_BROKEN
RETEST_DETECTED
CANDLE_H1_CLOSED
CANDLE_H4_CLOSED
CANDLE_D1_CLOSED
BOLLINGER_SQUEEZE
VOLATILITY_SPIKE
MACRO_RELEASE
CENTRAL_BANK_EVENT
ORDER_FILLED
STOP_HIT
TP_HIT
POSITION_CLOSED
SPREAD_ABNORMAL
SETUP_EXPIRED
BROKER_DISCONNECTED
DATA_FEED_FAILURE
RISK_LIMIT_REACHED
```

Politique :

```text
IGNORE
UPDATE_STATE
DETERMINISTIC_CHECK
WAKE_HERMES
KILL_SWITCH
```

---

# 15. Scheduler

Séparer :

## Jobs déterministes

Utiliser cron/system scheduler pour :

- refresh de données ;
- snapshots ;
- maintenance ;
- backups ;
- métriques.

## Jobs nécessitant Hermes

Exemples :

```text
début de journée → analyse macro
avant Londres → refresh
avant New York → refresh
clôture Daily → structure/zones
fin de journée → journal
week-end → revue hebdomadaire
```

Éviter les analyses LLM inutiles si rien n’a changé.

---

# 16. Trading State Database

PostgreSQL doit être la source de vérité.

Tables/domaines minimum :

```text
strategy_versions
market_snapshots
macro_releases
fundamental_analyses
technical_analyses
zones
setups
watch_conditions
agent_reports
hermes_decisions
risk_evaluations
orders
fills
positions
portfolio_snapshots
events
post_trade_reports
lessons
lesson_evidence
system_health
audit_log
```

Chaque objet critique doit avoir :

```text
id
created_at
updated_at
version
source
correlation_id
```

---

# 17. Mémoire et apprentissage post-trade

Ne jamais confondre :

```text
Mémoire conversationnelle
```

et :

```text
Vérité opérationnelle
```

Les expériences de trading doivent être stockées de manière structurée.

Après clôture :

```text
POSITION_CLOSED
→ snapshot final
→ reconstruction
→ Post-Trade Agent
→ rapport
→ Hermes
→ lessons candidates
→ stockage
```

---

# 18. Lessons Store

Chaque leçon doit avoir :

```json
{
  "lesson_id": "lesson_...",
  "status": "OBSERVATION",
  "pattern": "...",
  "hypothesis": "...",
  "evidence_trade_ids": [],
  "sample_size": 1,
  "confidence": 0.2,
  "strategy_area": "TECHNICAL_ENTRY",
  "created_at": "..."
}
```

États :

```text
OBSERVATION
HYPOTHESIS
UNDER_TEST
VALIDATED
REJECTED
DEPRECATED
```

Un seul trade ne doit jamais modifier une stratégie.

---

# 19. Retrieval des expériences similaires

Avant une décision, permettre à Hermes de demander :

```text
find_similar_trades(current_context)
```

Critères possibles :

- paire ;
- devise dominante ;
- biais fondamental ;
- régime ;
- setup ;
- timeframe ;
- volatilité ;
- R/R ;
- proximité zone Weekly ;
- session ;
- événement macro ;
- score technique.

Retourner :

```text
sample size
win rate
expectancy
average R
failure modes
validated lessons
```

Ne pas présenter des statistiques sur un échantillon minuscule comme fiables.

---

# 20. Stratégies versionnées

Les documents fondamentaux, techniques et risk doivent être associés à une version :

```text
fundamental_strategy_version
technical_strategy_version
risk_strategy_version
```

Chaque trade doit enregistrer les versions utilisées.

Toute évolution :

```text
Observation
→ Hypothèse
→ Backtest
→ Walk-forward
→ Demo validation
→ Approval
→ New Strategy Version
```

Hermes ne doit pas auto-modifier les règles de production.

---

# 21. SOUL / instructions Hermes

Créer un `SOUL.md` ou équivalent indiquant notamment :

- Hermes est l’unique décideur métier ;
- il doit demander les analyses spécialisées nécessaires ;
- il ne doit jamais inventer une donnée ;
- il doit distinguer fait, estimation et hypothèse ;
- il doit rechercher activement les raisons de ne pas trader ;
- `WAIT` et `NO_TRADE` sont des résultats normaux ;
- le Risk Engine est souverain sur le risque ;
- toute décision doit être persistée ;
- toute exécution doit être traçable ;
- les leçons historiques sont des informations, pas des règles absolues ;
- aucune stratégie ne peut être modifiée spontanément.

---

# 22. Permissions

Appliquer le moindre privilège.

## Analystes

Autorisés :

```text
market read
macro read
technical read
portfolio read
history read
```

Interdits :

```text
broker write
risk override
system shell unrestricted
strategy mutation
```

## Hermes

Autorisés :

```text
all analysis reads
delegation
create trade proposal
create watch conditions
request risk evaluation
request execution through gateway
request close/modify through gateway
```

Interdits :

```text
direct broker credentials
risk override
direct DB mutation outside APIs
strategy mutation
```

## Execution Gateway

Seul composant autorisé à appeler les outils broker d’écriture.

---

# 23. Secrets

Ne jamais stocker les secrets dans :

- prompts ;
- Git ;
- logs ;
- mémoire Hermes ;
- rapports agents.

Utiliser :

- variables d’environnement sécurisées ;
- secret manager ;
- permissions de fichiers minimales.

Prévoir rotation des credentials.

---

# 24. Kill Switch

Créer un kill switch indépendant d’Hermes.

Déclencheurs :

```text
broker disconnected
data feed inconsistent
unknown exposure
risk state corrupted
duplicate execution
slippage extreme
API errors repeated
database unavailable
strategy version missing
demo mode violated
manual emergency stop
```

Effet initial :

```text
NO_NEW_ORDERS
```

Les règles de fermeture d’urgence des positions doivent être explicites et séparées afin d’éviter qu’un incident technique déclenche une liquidation non souhaitée.

---

# 25. Observabilité

Implémenter :

- logs structurés JSON ;
- métriques ;
- traces/correlation IDs ;
- health checks ;
- alerting ;
- audit trail.

Métriques minimum :

```text
Hermes wakeups
LLM calls
token usage
agent latency
MCP errors
watcher latency
broker latency
order rejection rate
risk veto rate
PnL
drawdown
open risk
spread
slippage
events backlog
```

---

# 26. Dashboard

Créer plus tard une API de supervision permettant :

```text
Portfolio
Markets
Fundamental analyses
Technical analyses
Zones
Setups
Hermes decisions
Positions
Orders
Risk
Events
Post-trade reports
Lessons
Performance
System health
```

Actions :

```text
pause new trades
resume
kill switch
request analysis
cancel setup
request close
request stop/TP modification
```

Toute action sensible doit passer par les mêmes contrôles que les actions autonomes.

---

# 27. Résilience VPS

Tous les services doivent supporter :

- redémarrage ;
- crash ;
- perte temporaire du broker ;
- perte réseau ;
- reprise après reboot ;
- événements dupliqués ;
- appels répétés.

Utiliser :

- Docker Compose au départ ;
- health checks ;
- restart policies ;
- migrations DB ;
- backups ;
- queues persistantes si nécessaire.

Ne pas utiliser Kubernetes pour le MVP sauf justification réelle.

---

# 28. Arborescence proposée

```text
hermes-forex/
├── README.md
├── docker-compose.yml
├── .env.example
├── docs/
│   ├── strategies/
│   │   ├── fundamental.md
│   │   ├── technical.md
│   │   └── risk.md
│   ├── architecture/
│   └── runbooks/
├── hermes/
│   ├── SOUL.md
│   ├── config/
│   ├── skills/
│   └── prompts/
├── services/
│   ├── control-api/
│   ├── watcher/
│   ├── event-bus/
│   ├── technical-engine/
│   ├── zone-engine/
│   ├── risk-engine/
│   ├── execution-gateway/
│   ├── post-trade/
│   └── scheduler/
├── mcp/
│   ├── market-data/
│   ├── macro-data/
│   ├── technical-analysis/
│   ├── portfolio/
│   ├── risk/
│   └── broker/
├── agents/
│   ├── fundamental/
│   ├── technical/
│   ├── portfolio/
│   ├── review/
│   └── post-trade/
├── schemas/
├── db/
│   ├── migrations/
│   └── seeds/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── simulation/
│   └── regression/
└── scripts/
```

Adapter cette arborescence aux conventions réelles d’Hermes découvertes lors de l’installation. Ne pas inventer des chemins spécifiques au framework sans vérifier la version installée.

---

# 29. Contrats JSON

Créer des schémas versionnés pour tous les échanges importants :

```text
AgentReport
FundamentalReport
TechnicalReport
PortfolioReport
ReviewReport
HermesDecision
TradeProposal
RiskEvaluation
ExecutionRequest
ExecutionResult
WatchCondition
MarketEvent
PositionClosedEvent
PostTradeReport
Lesson
```

Validation stricte à l’entrée et à la sortie.

---

# 30. Idempotence

Toute action critique doit avoir une clé d’idempotence.

Exemple :

```text
decision_id
execution_request_id
broker_client_order_id
event_id
```

Un retry ne doit jamais ouvrir une deuxième position identique.

---

# 31. États d’un setup

Utiliser une machine d’état :

```text
DISCOVERED
FUNDAMENTAL_VALIDATED
TECHNICAL_WAIT
READY_FOR_REVIEW
APPROVED_BY_HERMES
RISK_REJECTED
RISK_APPROVED
ORDER_PENDING
POSITION_OPEN
CANCELLED
INVALIDATED
EXPIRED
CLOSED
POST_ANALYZED
```

Chaque transition doit être journalisée.

---

# 32. États journaliers Risk Engine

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

Le reset journalier doit être déterministe et testé.

---

# 33. Tests obligatoires

## Unit tests

Tester chaque règle individuellement.

## Integration tests

Tester :

```text
Hermes → Risk → Execution → Broker Demo
Watcher → Event → Hermes
Broker event → DB
Position closed → Post-trade
```

## Simulation tests

Créer un faux broker et un flux historique accéléré.

Simuler :

- TP ;
- SL ;
- 2 SL ;
- gain puis tentative de nouveau trade ;
- trois positions ouvertes ;
- gaps ;
- slippage ;
- spread élevé ;
- disconnect ;
- événements dupliqués ;
- redémarrage en position ouverte.

## Regression tests

Toute modification d’une stratégie doit relancer un corpus de scénarios connus.

---

# 34. Backtest point-in-time

Aucune analyse historique ne doit utiliser une donnée qui n’était pas disponible au moment simulé.

Particulièrement pour :

- publications macro ;
- révisions ;
- bougies de confirmation ;
- zones ;
- événements.

Conserver :

```text
published_at
effective_at
retrieved_at
```

---

# 35. Phase 0 — Audit des documents et du framework

Avant de coder :

1. Lire tous les `.md` de stratégie présents dans le dossier.
2. Identifier la version d’Hermes installée/ciblée.
3. Vérifier la documentation correspondant à cette version.
4. Identifier :
   - profils ;
   - skills ;
   - MCP ;
   - sous-agents ;
   - scheduler ;
   - hooks disponibles ;
   - mode headless/API ;
   - stockage mémoire.
5. Produire `docs/architecture/framework-audit.md`.
6. Lister les écarts entre cette spécification et les primitives natives d’Hermes.
7. Adapter l’implémentation sans modifier les principes métier.

**Critère de sortie :** architecture technique validée et aucune primitive Hermes supposée sans vérification.

---

# 36. Phase 1 — Fondation du projet

Créer :

- repository ;
- Docker Compose ;
- PostgreSQL ;
- migrations ;
- schémas JSON ;
- configuration ;
- gestion des secrets ;
- logs ;
- health endpoints ;
- CI tests.

Créer les objets fondamentaux :

```text
StrategyVersion
Setup
Decision
RiskState
Position
Event
PostTradeReport
Lesson
```

**Critère de sortie :** environnement reproductible sur machine locale et VPS.

---

# 37. Phase 2 — Market Data + Technical Engine

Implémenter :

- ingestion OHLC ;
- normalisation ;
- EMA ;
- ATR ;
- RSI ;
- Bollinger ;
- swings ;
- Dow ;
- chandeliers ;
- confirmation.

Tests avec datasets fixes.

Aucun LLM.

**Critère de sortie :** mêmes entrées = mêmes sorties, sans look-ahead.

---

# 38. Phase 3 — Zone Engine multi-timeframe

Implémenter :

```text
W1
D1
H4
H1
```

Puis :

- clustering ;
- score ;
- statut ;
- confluence ;
- obstacle avant TP ;
- invalidation.

Créer des fixtures graphiques/données pour vérifier les résultats.

**Critère de sortie :** zones reproductibles et exploitables par API/MCP.

---

# 39. Phase 4 — Risk Engine

Implémenter toutes les règles du document risk.

Tester exhaustivement :

```text
0,5 / 0,75 / 1 %
2 % daily
2 trades/day
3 open positions
win lock
1 SL → second allowed
2 SL → lock
R/R < 1,5 → reject
positions overnight
risk reserved
pending orders
correlations
```

**Critère de sortie :** aucune violation possible via API publique.

---

# 40. Phase 5 — Broker DEMO + Execution Gateway

Implémenter d’abord un `MockBroker`.

Puis connecter le broker démo réel.

Créer :

- lecture compte ;
- positions ;
- ordres ;
- place/cancel/modify/close ;
- idempotence ;
- reconciliation.

Ne jamais connecter directement Hermes au broker write.

**Critère de sortie :** trade démo de bout en bout uniquement après validation Risk Engine.

---

# 41. Phase 6 — MCP

Créer les six MCP :

```text
market-data
macro-data
technical-analysis
portfolio
risk
broker
```

Tester permissions et schémas.

Le Broker MCP write doit être inaccessible aux analystes.

**Critère de sortie :** chaque rôle ne voit que les outils nécessaires.

---

# 42. Phase 7 — Hermes Orchestrator + Skills

Installer/configurer le profil Hermes.

Créer :

- SOUL ;
- skills ;
- schémas de décision ;
- accès MCP ;
- persistance ;
- mode headless/API si supporté.

Créer un scénario simple :

```text
analyse
→ WAIT
→ watch condition
→ wake
→ TRADE proposal
→ risk
→ demo execution
```

**Critère de sortie :** Hermes est le seul composant produisant la décision métier finale.

---

# 43. Phase 8 — Agents et sous-agents

Implémenter progressivement :

1. Fundamental Agent.
2. Technical Agent.
3. Portfolio Agent.
4. Review Agent.
5. Sous-agents spécialisés.

Ne pas commencer par 20 agents.

Ajouter un sous-agent uniquement lorsqu’une responsabilité claire le justifie.

**Critère de sortie :** chaque rapport arrive à Hermes et aucune délégation ne possède de capacité d’exécution.

---

# 44. Phase 9 — Watcher + Event Bus

Implémenter :

- subscriptions ;
- triggers ;
- deduplication ;
- retries ;
- persistent state ;
- Hermes wake-up ;
- expiration.

Tester pendant plusieurs jours en flux démo.

**Critère de sortie :** Hermes peut dormir entre deux événements.

---

# 45. Phase 10 — Gestion autonome des positions

Ajouter les événements :

```text
ORDER_FILLED
PRICE_UPDATE
STOP_HIT
TP_HIT
MACRO_EVENT
ZONE_BROKEN
```

Hermes peut décider :

```text
HOLD
MODIFY
CLOSE
```

Toute modification passe par Risk Engine + Gateway.

**Critère de sortie :** cycle complet d’une position sans intervention humaine.

---

# 46. Phase 11 — Post-Trade Analytics

À chaque `POSITION_CLOSED` :

1. figer les données ;
2. reconstruire la timeline ;
3. comparer scénario initial et réalité ;
4. analyser fondamental ;
5. analyser technique ;
6. analyser timing ;
7. analyser stop/TP ;
8. analyser sizing ;
9. analyser exécution ;
10. produire le rapport ;
11. envoyer le résumé à Hermes ;
12. créer les lessons candidates ;
13. indexer le trade pour retrieval futur.

**Critère de sortie :** chaque position clôturée possède un rapport post-trade complet.

---

# 47. Phase 12 — Experience Retrieval

Créer un moteur de recherche de trades similaires.

Commencer par filtres structurés.

Ajouter ensuite embeddings/vector search si utile.

Ne jamais remplacer les statistiques structurées par une simple similarité sémantique.

**Critère de sortie :** Hermes peut consulter les performances historiques de configurations comparables avant décision.

---

# 48. Phase 13 — Validation des apprentissages

Créer un pipeline séparé :

```text
Lesson candidate
→ accumulation
→ statistical evaluation
→ backtest
→ walk-forward
→ demo shadow
→ validated proposal
```

Aucune modification automatique de production.

**Critère de sortie :** apprentissage sans dérive autonome des règles.

---

# 49. Phase 14 — Dashboard

Créer ensuite le cockpit web.

Priorités :

1. système ;
2. portefeuille ;
3. positions ;
4. risque ;
5. décisions Hermes ;
6. analyses ;
7. zones/graphiques ;
8. événements ;
9. post-trade ;
10. learning.

Le dashboard n’est pas requis pour faire fonctionner le moteur autonome.

---

# 50. Phase 15 — Hardening VPS

Avant fonctionnement longue durée :

- system services / Docker restart ;
- backups DB ;
- log rotation ;
- monitoring ;
- alertes ;
- clock synchronization ;
- disk monitoring ;
- broker reconciliation ;
- startup recovery ;
- chaos tests ;
- secret rotation ;
- dependency pinning ;
- automatic health checks.

Simuler un reboot avec positions ouvertes.

---

# 51. Phase 16 — Long Demo Burn-In

Faire fonctionner le système en démo sur une longue période.

Mesurer :

```text
performance
drawdown
risk veto
watcher reliability
LLM costs
decision latency
broker errors
slippage
agent disagreement
post-trade quality
lesson stability
```

Ne pas évaluer uniquement le PnL.

L’objectif est d’abord de démontrer :

- sécurité ;
- stabilité ;
- cohérence ;
- reproductibilité ;
- observabilité.

---

# 52. Critères de qualité de code

Exiger :

- typage ;
- validation des schémas ;
- erreurs explicites ;
- timeouts ;
- retries bornés ;
- idempotence ;
- tests ;
- documentation ;
- configuration externe ;
- aucun secret hardcodé ;
- timestamps UTC ;
- Decimal pour calculs financiers sensibles ;
- migrations DB ;
- logs structurés ;
- versionnement des algorithmes.

---

# 53. Règles de développement pour l’agent de codage

1. Ne jamais inventer une API Hermes ou broker.
2. Vérifier la documentation de la version réellement utilisée.
3. Ne jamais coder une règle métier contradictoire avec les `.md` de stratégie.
4. Lorsqu’une règle est ambiguë, la rendre configurable et documenter l’ambiguïté.
5. Préférer les moteurs déterministes aux appels LLM.
6. Ne jamais donner au LLM les credentials broker.
7. Ne jamais autoriser un bypass du Risk Engine.
8. Ne jamais modifier une stratégie automatiquement.
9. Toute exécution doit être idempotente.
10. Toute décision doit être auditable.
11. Toute donnée doit avoir une provenance.
12. Toute analyse doit être associée à une version de stratégie.
13. Tout trade doit être reconstructible a posteriori.
14. Les services doivent reprendre correctement après redémarrage.
15. Le système doit rester en mode démo tant qu’un changement explicite et sécurisé n’est pas implémenté.

---

# 54. Définition de Done globale

Le MVP autonome est considéré fonctionnel lorsque le scénario suivant fonctionne de bout en bout :

```text
1. Scheduler déclenche analyse fondamentale.
2. Fundamental Agent identifie une paire.
3. Rapport revient à Hermes.
4. Hermes demande analyse technique.
5. Technical Engine calcule les données.
6. Technical Agent retourne WAIT.
7. Hermes crée une WatchCondition.
8. Hermes cesse de consommer des ressources.
9. Watcher détecte l’arrivée sur zone.
10. Event Bus réveille Hermes.
11. Hermes demande refresh technique.
12. Pattern + confirmation validés.
13. Portfolio Agent fournit exposition.
14. Review Agent critique le trade.
15. Tous les rapports reviennent à Hermes.
16. Hermes décide TRADE.
17. TradeProposal est persistée.
18. Risk Engine valide ou refuse.
19. Si validée, Execution Gateway exécute en démo.
20. Position est surveillée.
21. Hermes peut HOLD/MODIFY/CLOSE sur événement.
22. Position clôture.
23. Post-Trade Agent analyse.
24. Rapport revient à Hermes.
25. Lesson candidate est enregistrée.
26. Le prochain trade peut récupérer cette expérience.
```

Aucune étape critique ne doit dépendre d’une intervention humaine.

---

# 55. Priorité absolue

En cas de conflit entre objectifs :

```text
Sécurité
>
Intégrité des données
>
Respect du Risk Engine
>
Respect des stratégies
>
Traçabilité
>
Autonomie
>
Performance
>
Optimisation des coûts
```

Le système ne doit jamais sacrifier la sécurité ou la reproductibilité pour augmenter le nombre de trades.

---

# 56. Résultat attendu de l’agent de développement

À la fin de chaque phase, fournir :

```text
- code implémenté ;
- tests ;
- documentation ;
- migrations/config ;
- commandes de lancement ;
- critères validés ;
- limitations restantes ;
- décisions techniques prises ;
- TODO de la phase suivante.
```

Ne pas implémenter tout le système en un bloc.

Procéder phase par phase, maintenir le projet exécutable à chaque étape et conserver une suite de tests verte avant de poursuivre.

Le résultat final doit être un système dans lequel :

> **les spécialistes analysent, Hermes décide, le Risk Engine protège, le Gateway exécute, le Watcher surveille et le Post-Trade Engine transforme chaque expérience en connaissance exploitable sans permettre au système de réécrire spontanément ses propres règles.**
