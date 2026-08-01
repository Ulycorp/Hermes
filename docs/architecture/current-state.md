# État réel du système

> PLAN §142 — ce document décrit **ce qui existe réellement**, pas ce qui est
> prévu. Il est mis à jour à la fin de chaque phase.

**Dernière mise à jour : 2026-08-01 — enrichissement day trading.**

---

## Résumé

| Phase | Objet | État |
|---|---|---|
| 0 | Audit documents + framework Hermes + broker | **terminée** |
| 1 | Fondation du projet | **terminée** |
| 2 | Market Data + Technical Engine | **terminée** |
| 3 | Zone Engine | **terminée** |
| 4 | Risk Engine | **terminée** |
| 5 | MockBroker + Execution Gateway | **terminée** (connecteur démo réel : P5-006) |
| 6 | MCP | **terminée** (transport stdio livré en phase 7) |
| 7 | Orchestrateur Hermes + skills | **terminée** (première invocation réelle : P7-001) |
| 8 | Agents analystes | **terminée** (sous-agents : progressifs, PLAN §87) |
| 9 | Watcher + Event Bus + Scheduler | **terminée** (réveil d'Hermes désactivé : P9-001) |
| 10 | Gestion des positions | **terminée** |
| 11 | Post-Trade | **terminée** |
| 12-13 | Expérience + apprentissage | **terminées** (moteur de backtest : P12-001) |
| 14 | Cockpit de supervision | **terminée** |
| 15 | Hardening VPS | **terminée** |
| 16 | Burn-in démo longue durée | **hors périmètre de l'implémentation assistée** |
| — | **Enrichissement day trading** (20 étapes) | **terminé** — stratégie `hermes_forex_daytrading@v2` |

**L'implémentation logicielle est complète, enrichissement day trading
compris.** La chaîne entière existe et tourne : watcher → événements →
routage → cycle d'analyse → Hermes → persistance → Risk Engine → jeton signé →
Gateway → broker, puis post-trade, base d'expérience et cycle de leçons, sous
supervision et avec une séquence de démarrage qui vérifie l'état avant
d'autoriser quoi que ce soit.

**Il n'existe qu'une stratégie active** : `hermes_forex_daytrading@v2`. La
version 1 n'est pas exécutable — elle survit sous forme de tag Git, d'historique
de migrations et de `strategy_versions` attachées aux anciens trades. Aucun
drapeau d'activation n'existe, et un test structurel refuse qu'il en
réapparaisse un.

La journée de trading court désormais de **23h00 à 22h59:59, heure de Paris**,
avec **flat obligatoire chaque soir** : les positions héritées ne sont plus un
cas normal mais un incident (`FLAT_VIOLATION` → kill switch). Deux fenêtres
prime concentrent la prise de risque (09h-11h30 et 15h15-17h30) ; tout le reste
est observation.

**Le système démarre en `TRADING_DISABLED`, et c'est le comportement correct.**
Trois dépendances réelles manquent — et aucune n'est du code à écrire :

| Manque | Suivi | Conséquence |
|---|---|---|
| Connecteur démo Capital.com | P5-006 | `BROKER`/`POSITIONS`/`ORDERS` répondent `SKIPPED` |
| Première invocation réelle de Claude Code | P7-001 | réveil d'Hermes désactivé |
| Source de données macro | P6-005 | les neuf outils macro refusent |

Aucune de ces absences n'est comblée par un substitut : pas de `MockBroker` en
exploitation, pas de consensus macro inventé, pas de rapport deviné. Une source
absente répond `SOURCE_UNAVAILABLE` ou `SKIPPED` — jamais une valeur plausible.

---

## Ce qui existe

### Configuration et sécurité

- `infrastructure/config/settings.py` : configuration centrale via
  `pydantic-settings`, préfixe `HERMES_`, secrets en `SecretStr`.
- `infrastructure/config/safety.py` : verrou du mode démo. `demo_mode=true`
  par défaut ; le réel exige cinq contrôles simultanés **et** reste refusé tant
  que la procédure de passage au réel n'existe pas.
- Modes opérationnels déclarés : `OBSERVE`, `SHADOW`, `DEMO_MANUAL_APPROVAL`,
  `DEMO_AUTONOMOUS`, `LIVE`. Depuis la phase 5, l'Execution Gateway les applique
  réellement : en `OBSERVE` et `SHADOW` toute écriture est refusée, en
  `DEMO_MANUAL_APPROVAL` une confirmation humaine explicite est exigée, et
  `LIVE` reste refusé par le verrou de la phase 1.

### Domaine

- `domain/enums/` : vocabulaire complet des machines à états (décisions, setup,
  position, verrous risk, lessons, événements, conditions de surveillance,
  qualités post-trade). Un test vérifie la conformité aux documents.
- `domain/models/` : contrats Pydantic stricts (`extra="forbid"`).
  - types de base : `Pair`, `Price`, `Money`, `UtcDatetime`, `SemVer`,
    `Sha256Hex`, `StrategyVersionSet`, `DomainEntity` ;
  - objets fondamentaux (MASTER §36) : `StrategyVersion`, `Setup`,
    `WatchCondition`, `HermesDecision`, `RiskState`, `Position`,
    `PostTradeReport`, `Lesson` ;
  - `EventEnvelope` avec cle de déduplication canonique.
- `domain/clock.py` : `utc_now()` / `ensure_utc()`. Les datetimes naïfs sont
  refusés par la validation, pas seulement déconseillés.

**Ces objets sont des contrats de données : ils ne contiennent aucune règle
métier, aucun seuil, aucun calcul.**

### Base de données

- 4 tables : `strategy_versions`, `events`, `system_health`, `audit_log`.
- Migration `0001_foundation`, réversible.
- `events.deduplication_key` est `UNIQUE` : l'idempotence de l'Event Bus est
  garantie par la base, pas par du code applicatif.
- Contraintes `CHECK` générées depuis les énumérations du domaine.

### Service control-api

- `GET /` — identité du service et état du verrou démo.
- `GET /health/live` — liveness, sans dépendance externe.
- `GET /health/ready` — readiness ; `503` si PostgreSQL est injoignable,
  `DEGRADED` si le trading est verrouillé.
- `GET /metrics` — métriques Prometheus.
- Middlewares : propagation `X-Correlation-ID`, journalisation, métriques.

### Observabilité

- Logs JSON structurés avec `timestamp`, `level`, `service`, `message`,
  `correlation_id`, `event_id`, `decision_id`, `pair` toujours présents.
- Rédaction automatique des secrets : par nom de clé et par type `SecretStr`,
  y compris dans les dictionnaires imbriqués.
- Métriques : trafic HTTP, disponibilité du service, état des dépendances,
  verrou de trading.

### Technical Engine (phase 2) — `engines/technical/`

Bibliothèque **pure et déterministe** (aucun LLM, aucune horloge murale,
aucun état) : mêmes bougies + même configuration = même snapshot, octet pour
octet. La barrière anti look-ahead est centralisée dans `prepare_series`
(bougies clôturées et `close_time <= as_of` uniquement).

- Indicateurs en `Decimal` : SMA, EMA (seed SMA, k=2/(n+1)), RSI (Wilder,
  série plate → 50), ATR (Wilder, TR[0]=H−L), Bollinger (écart-type de
  population) — listes alignées, `None` pendant le warmup, versionnées.
- Swings : règle fractale stricte ±N ; `confirmed_at` = clôture de la N-ième
  bougie suivante ; prominence + `atr_distance` ; filtre configurable.
  Propriété testée : allonger la série ne change jamais un swing confirmé.
- Dow : étiquettes HH/LH/HL/LL/EH/EL par nature de swing ;
  BULLISH/BEARISH/RANGE/TRANSITION/UNKNOWN ; `break_of_structure` = LL après
  régime haussier ou HH après régime baissier.
- Chandeliers : avalements, pin bar, marteau, étoile filante ; morning et
  evening star codées mais **désactivées par défaut** (à valider par tests).
- Confirmation : CONFIRMED / UNCONFIRMED (→ WAIT) / REJECTED ; zone optionnelle
  via `PriceInterval` (les vraies zones arrivent en phase 3) ; bougie non
  clôturée → `ValueError` (jamais un verdict).
- Volatilité : percentile d'ATR (brut conservé) → LOW/NORMAL/HIGH/EXTREME ;
  état `None` si l'échantillon est insuffisant.
- Extension de prix (signée, en ATR) et `reward_risk_ratio` (géométrie
  vérifiée) — métriques brutes, aucune décision.
- `TechnicalEngineConfig` : tous les paramètres « à backtester » centralisés,
  figés ; `config_fingerprint` (SHA256) embarqué dans chaque snapshot.

### Market data (phase 2) — `infrastructure/market_data/`

- Table `market_candles` (migration `0002`) ; bougies **clôturées uniquement** ;
  `UNIQUE(pair, timeframe, open_time, source)` = idempotence en base.
- Pipeline d'ingestion fetch → validate → normalize → deduplicate → persist,
  `IngestionReport` chiffré (rien n'est écarté en silence), rejouable.
- Providers : `MockMarketDataProvider` (bougie = fonction pure de
  (seed, pair, timeframe, index) sur grille absolue ancrée à GENESIS
  2020-01-06), `HistoricalReplayProvider` (rejeu borné). Dépôts PostgreSQL et
  en mémoire, même contrat.
- **`BrokerMarketDataProvider` n'existe pas** : il attend l'audit broker de la
  phase 0 (interdiction de coder contre une API supposée).

### Service technical-engine — `apps/technical_engine/`

- `GET /technical/{pair}/{timeframe}/snapshot` et
  `GET /technical/{pair}/multi-timeframe` (ordre W1→D1→H4→H1), lecture seule.
- 404 `NO_MARKET_DATA`, 422 (paire/timeframe/as_of naïf/count hors bornes),
  503 `DATABASE_UNAVAILABLE: <type>` sans fuite de DSN (vérifié sous uvicorn
  face à un vrai refus d'authentification PostgreSQL).
- Ossature partagée `apps/common/` (déplacée depuis control_api) :
  `app_factory.build_service_app` porte verrou démo, logs, corrélation,
  santé, métriques pour tous les services présents et futurs.
- Docker Compose : service `technical-engine` exposé sur le port hôte 8001.

### Zone Engine (phase 3) — `engines/zones/`

Même discipline que le Technical Engine, qu'il **consomme** plutôt que de
dupliquer (mêmes swings, même ATR, même barrière `prepare_series`).

Pipeline : niveaux → clustering → bornes → interactions → statut → confluence
→ score.

- Niveaux candidats (5 sources du §37) : swing highs/lows, consolidations,
  breakout origins, reaction clusters. Chaque niveau porte son `confirmed_at`.
- Clustering `distance <= k × ATR`, borné par `max_width_atr` contre l'effet
  de chaîne. Aucun ML, conformément au document.
- Bornes = étendue des niveaux ± `atr_buffer_factor × ATR` ; un cluster d'un
  seul niveau donne exactement `centre ± buffer`.
- Interactions : touche (intersection), **cassure en clôture uniquement**
  (une mèche qui traverse est une réaction), réaction (clôture du côté défendu
  + éloignement ≥ seuil ATR), flip (retest tenu après cassure).
- Statuts : CANDIDATE / ACTIVE / BROKEN / FLIPPED / EXPIRED ; l'expiration
  prime mais les horodatages de cassure et de flip sont conservés.
- Score 0-100 sur les 6 composantes du §40, **sous-scores conservés pour
  l'audit**. Score explicitement séparé des règles de décision.
- Confluence multi-timeframe par **relation bidirectionnelle**, sans fusion
  physique des zones (§41).
- `find_obstacles` (§42) : zones entre entrée et objectif, plus proche, plus
  fort, distance en ATR, et `suggested_target` — l'objectif géométrique avant
  le premier obstacle (stratégie §6 et §18). Aucune décision n'en sort.
- `zone_id` déterministe dérivé du niveau fondateur : une zone garde son
  identifiant d'un calcul à l'autre.

### Service zone-engine — `apps/zone_engine/`

- `GET /zones/{pair}` (carte W1→D1→H4→H1), `GET /zones/{pair}/{timeframe}`,
  `POST /zones/{pair}/obstacles`.
- Un scénario incohérent est rejeté **avant** tout accès base : la réponse ne
  dépend pas de l'état de PostgreSQL.
- Table `zones` (migration `0003`) : upsert sur `zone_id`, pour le Watcher
  (phase 9) et la reconstruction post-trade (phase 11).
- `scripts/zones_chart.py` : validation visuelle HTML autonome (§43), rendu de
  debug hors logique runtime.

### Risk Engine (phase 4) — `engines/risk/` + `apps/risk_engine/`

Le composant le plus strict du système. Aucun LLM, aucune horloge murale.

- **Registre de règles RISK-001..030** (`engines/risk/rules.py`), synchronisé
  par test avec `docs/architecture/business-rules-matrix.md`. Chaque refus
  porte ses IDs dans `failed_rules`.
- **Configuration verrouillée** : les plafonds de sheet §58 (2 %, 0,5-1 %,
  2 trades, 3 positions, R/R 1,5) sont gelés par validation — les changer
  exige une nouvelle version de stratégie. `martingale_allowed` et consorts
  sont `Literal[False]`.
- **Machine journalière** : reset atomique à heure UTC configurable
  (compteurs à zéro, positions préservées, kill switch collant), transitions
  idempotentes par identifiant (placement → réservation §30, annulation →
  libération, exécution, clôture → verrous §14-17), `resolve_lock` par
  priorité §47.
- **Classifieur** : bandes de qualité §9 (configurables), plafonds
  volatilité/R/R/événement ; sortie ∈ {0,5, 0,75, 1,0, None} prouvée par
  property test — jamais de pourcentage intermédiaire.
- **Sizing** : sens unique structure→stop→budget→taille, marge de slippage,
  conversion quote→compte déterministe, arrondi bas (perte nominale ≤ budget,
  property test). `stop_modification_allowed` prêt pour la phase 10.
- **Évaluation** : ordre de sheet §39, toutes les violations rapportées,
  motif principal = premier échec ; le `rr` déclaré n'est **jamais lu** ;
  `TradeProposal` n'a aucun champ de taille (le schéma rejette toute tentative).
- **Service** (:8003) : exactement les 6 endpoints du PLAN §58 (vérifié sur
  l'OpenAPI). Chaque évaluation persistée (`risk_evaluations`), état
  journalier persisté (`risk_states`, migration `0004`). `STATE_MISMATCH`
  engage le kill switch ; sa levée exige `RELEASE_KILL_SWITCH`.
- Les transitions de compteurs sont des méthodes de service sans endpoint :
  seuls le Gateway (phase 5) et le Watcher (phase 9) les appelleront.
- `scripts/risk_demo.py` rejoue les journées types de sheet §41-46.

### Execution Gateway (phase 5) — `gateways/execution/` + `apps/execution_gateway/`

Seul composant du système autorisé à écrire chez le broker (MASTER §22).

- **Jeton d'approbation signé** (`domain/services/approval.py`) : HMAC-SHA256
  sur une chaîne canonique explicite, liant décision, paire, direction, bande
  d'entrée, stop, target, taille maximale et expiration. Émis par le Risk
  Engine, vérifié par le Gateway. Modifier un seul champ invalide la
  signature ; sans clé (`HERMES_EXECUTION_SIGNING_KEY`), aucune exécution.
- **Pipeline** (MASTER §9) : clé → environnement DEMO → mode autorisant
  l'écriture → confirmation humaine si DEMO_MANUAL_APPROVAL → rejeu →
  jeton → réservation atomique des clés d'unicité → appel broker.
  La persistance précède l'appel broker.
- **Idempotence en base** : `execution_request_id`, `client_order_id` et
  `approval_id` uniques sur `orders` (migration `0005`). Un rejeu renvoie
  `DUPLICATE` avec le même ordre ; un jeton réutilisé est refusé.
- **Retry sûr** : une réponse broker perdue produit `OrderStatus.UNKNOWN` +
  `needs_reconciliation`, **jamais un rejeu** — un retry aveugle doublerait
  la position.
- **Réconciliation** : les 5 écarts du PLAN §65 (missing local/broker,
  quantité, stop, target) ; toute incohérence, un broker injoignable ou un
  ordre à issue inconnue engagent le kill switch.
- **Modification/clôture** : stop jamais éloigné (EXEC-014) ;
  `ModificationRequest` n'a aucun champ de quantité (pyramiding impossible) ;
  clôture idempotente.
- Registre **EXEC-001..020**, chaque refus porte ses IDs.
- Service :8004 — `execute`, `modify`, `close`, `reconcile`, `positions`.

### MockBroker — `infrastructure/broker/`

- `BrokerAdapter` : les 8 méthodes du PLAN §9, unique frontière avec un
  broker. **Le connecteur démo réel n'existe pas** (audit phase 0, P0-004).
- `MockBroker` : les 9 capacités du PLAN §60, entièrement déterministe (prix
  piloté explicitement, aucun aléatoire). Slippage toujours défavorable ;
  en cas d'ambiguïté stop/target dans un même mouvement, le stop prime
  (hypothèse pessimiste documentée).

### Serveurs MCP (phase 6) — `mcp/`

Sept serveurs exposant les capacites existantes sous forme d'outils
controles. Aucune regle metier n'y vit : ils appellent les moteurs et les
depots des phases 2 a 5.

| Serveur | Outils | Roles |
|---|---|---|
| `market-data` | 6 | tous sauf l'Execution Gateway |
| `macro-data` | 9 | Hermes, Fundamental, Review, Post-Trade, Watcher |
| `technical-analysis` | 12 | Hermes, Technical, Review, Post-Trade, Watcher |
| `portfolio` | 9 | Hermes, Portfolio, Review, Post-Trade, Watcher |
| `risk` | 7 | Hermes, Portfolio, Review, Post-Trade, Watcher |
| `broker-read` | 4 | Hermes, Portfolio, Review, Execution Gateway |
| `broker-write` | 5 | **Execution Gateway uniquement** |

- **Moindre privilege structurel** : `ToolSpec` refuse *a la construction*
  tout outil d'ecriture accorde a un autre role que l'Execution Gateway, et
  les serveurs recoivent des ports etroits (`BrokerReadPort` n'a aucune
  methode d'ecriture). La regle est verifiee par mypy et a l'import, pas
  seulement au premier appel.
- **Visibilite = droit d'appel** : `list_tools(role)` filtre ; un analyste
  n'apprend meme pas l'existence des outils d'ecriture.
- **Ordre des controles** : outil connu -> permission -> arguments ->
  execution sous timeout -> validation du resultat. Un appel interdit
  n'atteint jamais le handler.
- **Aucune donnee inventee** : quand une source n'existe pas, l'outil echoue
  en `SOURCE_UNAVAILABLE`. Un LLM ne peut pas distinguer une valeur fabriquee
  d'une valeur reelle.
- **Le jeton d'approbation ne sort pas du Risk MCP** : `evaluate_trade` rend
  le verdict sans le jeton, qui circule du Risk Engine au Gateway.
- **Catalogue gele** : `schemas/mcp-tools.json` contient les 52 outils, leurs
  schemas et la matrice de permissions ; la CI echoue s'il est desynchronise.
- Transport non branche : `mcp/common/protocol.py` isole la seule couche a
  rebrancher apres l'audit du framework Hermes (P0-003).

### Portfolio Engine (phase 6) — `engines/portfolio/`

Agregation deterministe de l'exposition (sheet section 28) : `LONG A/B` =
`A +poids`, `B -poids`. Le Risk Engine s'y branche — une seule implementation
de la regle. Fournit aussi l'exposition notionnelle (asymetrique, au prix
d'entree) et la relation entre deux positions (proxy de correlation du MVP :
devises partagees, pas de matrice statistique).

### Couche macro (phase 6) — `infrastructure/macro_data/`

Protocole point-in-time et enveloppe `DataProvenance` (source, published_at,
effective_at, retrieved_at, revision) exiges par MASTER section 8.2. **Aucune
source n'est branchee** : `NullMacroDataProvider` refuse explicitement. Un
consensus invente deviendrait une these de trade — le refus est plus sur.

### Audit de phase 0 — `docs/architecture/`

Réalisé après les phases 1-6, comme le plan l'autorisait pour les sections
liées à des composants déjà construits.

- **`source-documents.md`** : les six documents métier, SHA256, rôle et ordre
  de résolution des conflits. Vérifié en CI (`scripts/check_source_documents.py`) :
  un document modifié sans mise à jour de l'inventaire casse la chaîne.
- **`business-rules-matrix.md`** : **146 règles** sur cinq domaines — FUND 21,
  TECH 45, RISK 30, EXEC 20, SYSTEM 30. Trois registres exécutables
  (`engines/risk/rules.py`, `gateways/execution/rules.py`,
  `engines/technical/rules.py`) synchronisés avec le document dans les deux
  sens par `tests/unit/test_business_rules_matrix.py`.
- **`hermes-framework-audit.md`** : le runtime est **Claude Code 2.1.220**.
  Quinze primitives qualifiées contre la CLI réelle. MCP, sous-agents,
  sessions, hooks, permissions, headless et schéma de sortie sont
  `SUPPORTED` ; profils et SOUL sont `CUSTOM_REQUIRED` ; **le scheduler est
  `NOT_SUPPORTED`**, ce qui confirme que watcher et scheduler doivent être des
  services autonomes sous systemd.
- **`broker-audit.md`** : broker retenu **Capital.com** (REST v1). Les huit
  méthodes du `BrokerAdapter` ont toutes une correspondance. Écart majeur
  identifié : **aucune clé d'idempotence côté client** — `dealReference` est
  généré par le serveur, donc EXEC-008 n'est pas applicable telle quelle et
  l'idempotence reste locale.
- **ADR 001 à 006** : base de données, event bus, adaptateur broker,
  intégration Hermes, stockage des séries temporelles, frontière du Risk
  Engine.

### Orchestrateur Hermes (phase 7) — `hermes/`, `apps/orchestrator/`, `infrastructure/hermes/`

Hermes (Claude Code headless) produit les décisions ; la mécanique qui les
applique est entièrement déterministe.

- **Profil** (`hermes/`) : `SOUL.md` (invariants MASTER §21, pointant vers
  les règles versionnées), **12 skills** (MASTER §7, huit rubriques chacun,
  vérifiés en CI contre la matrice), `config/models.json` (modèles, budgets,
  repli, sessions), `config/mcp/<ROLE>.json` (6 configs générées depuis le
  catalogue, vérifiées en CI), `prompts/wake.md`.
- **Invocation** (`infrastructure/hermes/invoker.py`, ADR 004) :
  `claude -p --output-format json --json-schema <HermesDecision>
  --append-system-prompt <SOUL> --mcp-config <role> --strict-mcp-config
  --tools ""` — commande pure et testée ; `ScriptedInvoker` pour les tests.
  Le sous-processus réel n'a pas encore rencontré le binaire (P7-001).
- **Pipeline** (`apps/orchestrator/pipeline.py`, PLAN §79) : validation →
  **persistance** (PK = `decision_id`, migration `0006`) → contrôles →
  Risk Engine → Gateway. `execution_request_id` dérivé du `decision_id`
  (UUID5) : l'idempotence traverse toute la chaîne. Un TRADE sur analyse
  incomplète est refusé (`ANALYSIS_INCOMPLETE`), jamais transformé.
  WAIT persiste ses `watch_conditions` (SYSTEM-013).
- **Transport MCP stdio** (`mcp/common/stdio.py` + `scripts/serve_mcp.py`) :
  JSON-RPC 2.0, un processus = un serveur = un rôle. **P6-006 fermé.** Le
  processus MCP `risk` n'a pas la clé de signature : il évalue, il n'émet
  jamais de jeton exécutable. Les serveurs broker ne sont pas servis
  (connecteur réel absent, P5-006).

### Agents analystes (phase 8) — `agents/`

Quatre agents (PLAN §81) : fundamental, technical, portfolio, review — tous
**données déclaratives** (`AgentSpec`) exécutées par un runner unique.

- Rôle obligatoirement analyste (cassure à l'import sinon) ; serveurs MCP
  **dérivés** du rôle via le catalogue — aucun champ à élargir.
- Sorties normalisées (PLAN §83) : fait / inférence / hypothèse imposé par
  le schéma, un `FACT` sans source rejeté. Contrats : `FundamentalAnalysis`,
  `TechnicalAnalysis` (verdict `TRADE_CANDIDATE`/`WAIT`/`INVALID`),
  `PortfolioAssessment`, `ReviewReport` (BLOCKING/WARNING/INFO).
- Échec (timeout, JSON invalide, hors schéma) → `ANALYSIS_INCOMPLETE`
  (PLAN §151) : jamais un rapport deviné.
- **Cycle** (`apps/orchestrator/cycle.py`) : 3 analystes → Hermes → si
  TRADE, Review obligatoire (PLAN §86) → décision finale → pipeline.
- Sous-agents (MASTER §5-6) : déclarés en `planned_subagents`, non
  construits — à ajouter avec mesure de coût (PLAN §87).

### Watcher, Event Bus et Scheduler (phase 9) — `apps/watcher/`, `apps/event_worker/`, `apps/scheduler/`, `infrastructure/events/`

C'est ce qui rend l'autonomie événementielle possible : jusqu'ici, rien ne
pouvait réveiller le système.

- **Outbox PostgreSQL** (ADR 002, migration `0006`) : `claim_batch` réserve un
  lot en `FOR UPDATE SKIP LOCKED` ; `mark_failed` fait passer en `PENDING` puis
  `DEAD_LETTER` après épuisement — un échec est **visible**, jamais silencieux.
- **Watcher** : boucle 24/7 sans LLM (vérifié structurellement : sa source ne
  mentionne ni `AnalysisCycle`, ni `HermesInvoker`). Sept évaluateurs purs
  rendant `TriggerResult | Unevaluable | None` — **inévaluable n'est pas
  non-déclenché**, les deux sont comptés séparément. Cassure jugée en clôture
  (TECH-011). Spread et macro sans source → `Unevaluable` citant P6-004/P6-005.
- **Routage** (`apps/event_worker/policy.py`) : table exhaustive sur
  `EventType` — un type non routé est une erreur de configuration, pas une
  donnée à deviner. `DATA_FEED_FAILURE` → `KILL_SWITCH` ;
  `BROKER_DISCONNECTED` → `DETERMINISTIC_CHECK` (réconcilier, pas liquider).
- **Scheduler** : reset journalier, réconciliation périodique (ferme P5-001),
  péremption des setups, cycle journalier (désactivé, P7-001). Processus
  autonome — l'audit a établi `cron/scheduler : NOT_SUPPORTED`.

### Gestion des positions (phase 10) — `apps/position_monitor/`, `engines/portfolio/excursion.py`, `engines/risk/positions.py`

- `PositionSnapshot` / `PositionExcursion` / `PositionHealth` (migration
  `0007`, table **append-only**).
- `update_excursion` **monotone**, prouvé par propriété hypothesis : un
  instantané en retard n'efface jamais un extrême déjà observé.
- MODIFY et CLOSE passent par le Risk Engine **avant** le Gateway (PLAN §97).
  Le stop ne peut jamais s'élargir — règle appliquée **deux fois**, au Risk
  Engine et au Gateway.
- Le moniteur **n'émet aucun événement** : « stop approché » ne figure ni dans
  le catalogue fermé de MASTER §14, ni dans PLAN §95.

### Post-Trade (phase 11) — `engines/post_trade/`, `apps/post_trade/`

- `TradeClosureSnapshot` **frozen**, tables `unique(position_id)` (migration
  `0008`) : une clôture rejouée ne produit jamais un second rapport.
- Le dossier est **gelé avant** l'exécution de l'agent : un agent en échec
  laisse l'archive intacte.
- `build_price_path` rend `None` + avertissements plutôt que d'interpoler.
- Rapport Markdown déterministe, portant toujours l'avertissement SYSTEM-017.

### Expérience et apprentissage (phases 12-13) — `engines/experience/`, `engines/learning/`, `mcp/experience/`

- `MIN_RELIABLE_SAMPLE = 20` ; `summarize` rend `None` — **jamais 0** — sur un
  échantillon vide, mais conserve les leçons validées (elles ne dépendent pas
  de la requête courante).
- Cycle de vie strict `OBSERVATION → HYPOTHESIS → UNDER_TEST → VALIDATED /
  REJECTED`, puis `BACKTEST → WALK_FORWARD → DEMO_SHADOW`, puis
  `StrategyProposal(approved=False)` : **aucune auto-modification possible**
  (invariant 9). Un seul trade ne change jamais une règle.
- `Lesson` a quitté `trading.py` pour `learning.py`, enrichi. Migration `0009`.
- Septième domaine MCP (`experience`), justifié par MASTER §8 (« MCP séparés
  par domaine »).

### Cockpit de supervision (phase 14) — `apps/control_api/`

Onze endpoints de lecture (§116), six actions auditées (§117), plus
`/charts/{pair}` et `/decisions/{id}/dossier`. Le dashboard **observe** : le
kill switch passe par le Risk Engine, une clôture demandée passe par Risk puis
Gateway, aucune route n'expose une limite ni n'atteint le broker (vérifié
structurellement). Une action sans motif réel est rejetée en `422` — un audit
sans motif est illisible six mois plus tard. Le drapeau `paused` est local :
une pause n'est pas un kill switch.

### Démarrage et exploitation (phase 15) — `apps/bootstrap/`, `apps/runtime.py`, `deploy/`

- **Séquence de démarrage** (PLAN §123) : sept vérifications avant tout
  `TRADING_ENABLED`, avec **quatre issues distinctes** — `OK`, `SKIPPED`
  (non câblé), `UNAVAILABLE` (on ne sait pas), `INCOHERENT` (contradiction
  constatée). Les trois dernières bloquent le trading ; **seule `INCOHERENT`
  engage le kill switch**, car ignorer n'est pas constater (FONCTIONNEMENT §7).
  Base injoignable → `halted`, sans prétendre au verrou : l'état du Risk Engine
  vit en base, se déclarer verrouillé sans pouvoir l'écrire serait un mensonge.
- **`PostgresReferenceClock`** : seconde horloge, `clock_timestamp()` plutôt
  que `now()`. Limite assumée si PostgreSQL partage l'hôte (P15-002).
- **`apps/runtime.py`** : racine de composition des trois services de fond, qui
  n'avaient aucun point d'entrée exécutable. **Une transaction par tour** ;
  `SIGTERM` relayé pour qu'un `docker stop` laisse le tour valider. **Aucun
  `MockBroker` en exploitation** — un mock fabriquerait des positions
  plausibles.
- **`deploy/`** : compose de production autonome (`restart: unless-stopped`,
  dépendances sur la **santé**, rotation des journaux, un seul port publié sur
  la boucle locale), unités et timers systemd, sauvegardes chiffrées avec test
  de restauration à chaque exécution, vérification des permissions de secrets,
  contrôle d'horloge. Runbook : `docs/runbooks/vps-operations.md`.
- Trois services de PLAN §120 sont **volontairement absents** : `broker-mcp` et
  `other-mcp` (serveurs stdio lancés par Hermes, pas des démons) et `hermes`
  (invocation *headless* par cycle, pas un processus résident).

### Enrichissement day trading — `engines/calendar/`, `fundamental/`, `intraday/`, `postnews/`, `apps/daily_routine/`, `apps/flat_manager/`

- **Calendrier** : source de vérité temporelle unique. Journée logique
  23h00→22h59:59 Europe/Paris (elle respire avec l'heure d'été : 23 h au
  passage, 25 h au retour), 16 phases, fenêtres d'entrée par groupe de devises,
  blackouts calculés sur l'horaire **réel** des publications, time stop.
  Un test structurel vérifie qu'**aucun autre module** n'importe `zoneinfo` ni
  ne nomme `Europe/Paris`.
- **Fondamental** : premier moteur déterministe du domaine. Driver du jour
  (proposé, jamais décidé — Hermes tranche), scores événementiel (36 h) et
  tactique (168 h) avec décroissance exponentielle en `Decimal`, delta-scores,
  biais de fond en **veto** (SOFT plafonne, HARD refuse), pricing gap, refuge,
  WTI/CAD, Chine/CNH, triangulation des crosses, tiers de liquidité
  (le tier 3 est exclu), calibration Brier et compression de confiance.
- **Intraday** : PDH/PDL sur la journée ouvrée précédente, range asiatique
  finalisé à 08h00, high/low de session, zones H4 nocturnes (cassure jugée sur
  la **clôture**), VWAP de session qui répond `VWAP_UNAVAILABLE` plutôt que de
  calculer sur un volume absent, quatre setups, stops au-delà des pools de
  liquidité, cibles atteignables **avant le flat**.
- **Post-news** : machine à huit états où **aucun état intermédiaire
  n'autorise l'exécution** — la garantie « Hermes ne trade jamais le spike »
  est structurelle, pas documentaire. Mesure de réaction devise + taux 2 ans,
  contradiction prix/taux, règle FOMC sans exécution le soir même.
- **Risk Engine enrichi** : journée logique Paris, cap de session asiatique
  (0,5 %), cran du vendredi, régulateur statistique 30/40 trades avec bootstrap
  déterministe, risque final gardant sa **valeur exacte** dans un ensemble
  atteignable *dérivé* (`{0,25 ; 0,375 ; 0,5 ; 0,75 ; 1,0}` = paliers de base ×
  coefficients du régulateur, jamais configuré), onze contrôles de session,
  `FLAT_VIOLATION`. Seule la taille de position est arrondie, aux contraintes
  du broker.

  Point de conception, et c'est le cœur du composant : **le Risk Engine ne fait
  confiance à rien de ce qu'on lui transmet.** Il recalcule la phase et la
  fenêtre, il recalcule le R/R au lieu de lire celui qu'Hermes déclare, il
  recalcule la qualité A+ (§11.3 la définit de façon déterministe — la laisser
  déclarer reviendrait à laisser Hermes s'ouvrir lui-même le creux de midi), et
  il **relit en base** watchlist, plan conditionnel, statut de journée, biais de
  fond, régulateur et tier de liquidité via `PersistedSessionContext`. Ces faits
  persistés sont appliqués **par-dessus** ce que l'appelant fournit : un
  contexte transmis ne peut jamais desserrer un contrôle.

  Ce que l'appelant transmet tient dans un type dédié, `AnalysisFacts` : devise
  porteuse, session et type du setup, triangulation. Quatre faits qui naissent
  du rapport lui-même, dont **aucun ne peut ouvrir une porte** — le type n'a
  pas de champ pour cela, ce qui rend la garantie structurelle plutôt que
  disciplinaire. Sans source persistée branchée, l'évaluation **refuse** au
  lieu de s'abstenir : ne pas pouvoir vérifier n'est pas une raison
  d'autoriser.

  L'union des fenêtres de devises (`pair_window_mode`) dit *qu'*une paire est
  ouverte, jamais *pour quel trade* : à 09h30 `EUR/USD` est tradable parce que
  l'euro l'est, et un setup porté par le dollar y emprunterait la légitimité de
  l'euro au moment où le spread du dollar est le plus large. Trois contrôles de
  cohérence ferment cet écart — devise porteuse dans sa propre session, session
  du setup, type de setup au plan du matin.
- **Routine** : machine à 19 états, Morning Brief obligatoire entre 07h00 et
  08h00, watchlist de 3 à 6 paires **verrouillée** en journée, plans
  conditionnels, entry lock, time stop, Flat Manager (Risk Engine → Gateway,
  jamais le broker en direct), journal du soir, revue du vendredi.
- **Règles** : sixième domaine `ROUTINE-001..036` avec registre exécutable, et
  `RISK-033..046`, tous synchronisés avec la matrice par test bidirectionnel.

### Outillage

- `make setup / test / lint / typecheck / migrate / up / down / ci`
  (+ `scripts/make.ps1` pour Windows sans `make`).
- CI GitHub Actions : lint, mypy strict (`engines/` inclus), tests,
  `alembic upgrade`/`check`/`downgrade` sur PostgreSQL réel, build Docker.
- `pre-commit` : ruff, mypy, `detect-private-key`, synchronisation des schémas.
- `schemas/*.json` : 37 contrats JSON générés depuis les modèles, plus
  `mcp-tools.json` (catalogue et permissions des **72 outils**) ; un test
  échoue s'ils sont désynchronisés.
- `scripts/technical_demo.py` : démonstration sans base + preuve de
  déterminisme ; `scripts/ingest_market_data.py` : ingestion mock → PostgreSQL.
- **1922 tests** (unit + intégration ASGI + property tests hypothesis +
  simulation de chaos + replays de journées), `make ci` vert.

---

## Ce qui n'existe pas encore

**Trois dépendances externes** — ce sont elles qui maintiennent le système en
`TRADING_DISABLED`, et aucune ne se comble par du code :

- **Aucun broker réel.** Seul le `MockBroker` existe, et il n'est **pas**
  branché en exploitation. L'API Capital.com est auditée ; le connecteur exige
  huit points nécessitant une clé API démo (`broker-audit.md` §8, P5-006).
- **Aucune invocation réelle du binaire Claude Code.** La commande est
  construite et vérifiée contre l'audit ; toute la mécanique tourne sur
  `ScriptedInvoker` (P7-001). Le réveil d'Hermes reste donc désactivé.
- **Aucune source de données macro.** Les neuf outils correspondants refusent
  en `SOURCE_UNAVAILABLE` (P6-005).

**Fonctionnalités non construites**, par choix documenté :

- Aucune donnée de marché **réelle** (mock/replay uniquement).
- Aucun moteur de backtest : les `ValidationRun` sont enregistrés, pas exécutés
  (P12-001). Sans lui, aucune leçon ne peut légitimement atteindre `VALIDATED`.
- Aucune émission d'événements de zone (`ZONE_BROKEN`, `PRICE_ZONE_ENTERED`)
  depuis le Zone Engine vers l'Event Bus (P3-003) ; aucune ingestion planifiée
  de bougies (P2-004).
- Aucun frontend de supervision ni authentification sur la Control API
  (P14-001, P14-002) : l'accès passe par un tunnel SSH.
- Aucune alerte sortante : la supervision est en *pull* (P15-003).
- Aucun sous-agent (MASTER §5-6) : déclarés en `planned_subagents`, à ajouter
  un par un avec mesure de coût (P8-001).
- Aucune reprise automatique des événements bloqués en `PROCESSING` après un
  crash : ils sont signalés au démarrage, jamais rejoués (P15-001, EXEC-012).
- MACD : non implémenté (déclaré non indispensable par la stratégie, candidat
  à l'ablation).
- Trailing stop : aucun document métier ne le décrit (P10-001).

**Base de données** : 45 tables, migrations `0001` à `0015`.

---

## Décisions techniques prises en phase 0

| Décision | Motif |
|---|---|
| Auditer **après** les phases 1-6 plutôt qu'avant | l'ordre du plan n'a pas été respecté, mais aucune phase n'a codé contre une API supposée : le mock et le protocole ont tenu lieu de garde-fou. L'audit confirme après coup que les choix étaient corrects |
| Empreintes de documents **vérifiées en CI** | un tableau de SHA256 recopié à la main pourrit en silence ; ici une règle métier modifiée casse la CI |
| Registre exécutable pour TECH, pas pour FUND/SYSTEM | un registre que personne n'importe est de la cérémonie ; le premier composant qui applique une règle crée son registre |
| Colonne `enforced_by` sur les règles techniques | distinguer ce qu'un moteur calcule de ce qu'un LLM interprète est une information de sécurité, pas une note d'organisation |
| Gates 8 à 11 marqués `RISK_ENGINE` | ces gates portent sur le risque : les laisser au LLM les priverait de toute garantie. Un test vérifie qu'ils ne peuvent pas basculer |
| Capital.com retenu | seul broker nommé par l'utilisateur ; l'audit confirme la compatibilité avec le `BrokerAdapter` sans distorsion |
| Idempotence broker abandonnée, idempotence locale conservée | Capital.com ne permet aucune clé client ; le refus de rejeu et la persistance avant appel restent les garanties actives |
| Scheduler hors framework | `cron/scheduler` est `NOT_SUPPORTED` — et devait de toute façon rester hors d'Hermes pour respecter les invariants 3 et 11 |

## Décisions techniques prises en phase 1

| Décision | Motif |
|---|---|
| Projet construit **en place** dans `forex-config/` | les documents métier y vivent déjà et forment le `docs/` du projet |
| `Decimal` sérialisé en **chaîne** JSON | préserve la précision ; un `float` fausserait la distance au stop, donc la taille de position |
| Colonnes énumérées en `VARCHAR` + `CHECK` | les types `ENUM` natifs PostgreSQL sont coûteux à faire évoluer en migration |
| Sonde de santé à capture large | le pilote peut lever hors hiérarchie SQLAlchemy ; une sonde ne doit jamais renvoyer 500 |
| Détail d'erreur limité au **type** d'exception | les messages des pilotes contiennent la DSN, mot de passe inclus |
| `docs/strategie/` non renommé en `docs/strategies/` | éviter de casser les références existantes vers les documents métier |

## Décisions techniques prises en phase 2

| Décision | Motif |
|---|---|
| Indicateurs en **pur Python `Decimal`** (pas pandas/numpy) | reproductibilité > performance (MASTER §55) : arithmétique exacte, aucun aléa de libm ; volumes largement suffisants (≤ quelques milliers de bougies par snapshot) |
| Barrière anti look-ahead **dans le moteur** (`prepare_series`) | l'invariant ne dépend d'aucune discipline d'appelant ; testé par propriété de préfixe |
| Aucune colonne `is_closed` en base | seules des bougies clôturées sont persistées ; la distinction vit dans le contrat `Candle` pour les providers |
| Mock : bougie = fonction pure de (seed, pair, tf, index) sur grille absolue | même bougie quelle que soit la fenêtre demandée → ingestion et tests reproductibles |
| Morning/evening star désactivées par défaut | la stratégie ne les retient « que si leur valeur est confirmée par les tests » |
| RSI d'une série plate = 50 | RS indéfini (0/0) ; 100 serait un contresens de momentum — convention documentée |
| Erreurs dépôt mappées en 503 à la frontière du fetch | `asyncpg.InvalidPasswordError` n'hérite ni de SQLAlchemyError ni d'OSError (leçon phase 1) ; type seul exposé |
| Force des patterns : heuristique v1 assumée | valeur documentée dans le code, versionnée, à calibrer par backtest (P2-003) |

---

## Décisions techniques prises en phase 3

| Décision | Motif |
|---|---|
| Cassure définie **en clôture**, jamais sur une mèche | stratégie technique §14.2 (« cassure + clôture hors zone ») ; une mèche qui traverse et revient est une réaction |
| `approach_side` retenu au dernier côté **décisif** | une bougie clôturant *dans* la zone ne redéfinit pas le côté d'approche ; évite de compter un aller-retour comme une rupture |
| Zones clusterisées par prix, tous rôles confondus | une ancienne résistance devenue support est la **même** zone (stratégie §5) ; le changement de rôle est porté par `role_flipped` et le statut FLIPPED |
| Type de zone relatif au prix de référence unique | sans référence commune, une même zone serait SUPPORT en H1 et RESISTANCE en D1 |
| Confluence par relation, jamais par fusion | exigence explicite du PLAN §41 |
| Expiration prioritaire sur les autres statuts | une zone sans interaction depuis 250 bougies n'est plus exploitable, quel que soit son passé ; les horodatages restent pour l'audit |
| `suggested_target` calculé mais aucune décision émise | la géométrie appartient au moteur, l'arbitrage (réduire le TP / WAIT / NO_TRADE) appartient à Hermes |
| ATR d'obstacle = celui du timeframe le plus fin | échelle de volatilité de l'exécution ; un ATR Weekly écraserait toutes les distances |
| Fixtures à marges asymétriques | avec `open = close précédent` et une marge constante, sommet et bougie suivante partagent le même plus-haut : la détection stricte de swings ne voit alors aucun retournement |

## Décisions techniques prises en phase 4

| Décision | Motif |
|---|---|
| Plafonds de sheet §58 gelés **par validation de config** | la surface de configuration fait partie de l'API publique ; « aucune violation possible via API publique » l'inclut |
| Toute clôture en perte compte comme perte du jour (stop touché ou non) | sheet §2 dit « stop-loss » mais la version initiale simple de §15 traite les gains symétriquement ; conservateur, documenté dans la matrice |
| Ordre annulé : budget libéré, slot de trade conservé (Q-006) | « 2 nouveaux trades initiés » ; empêche de recycler les slots par annulations |
| Score combiné = min(fondamental, technique) par défaut | non spécifié ; le maillon faible décide (configurable en moyenne) |
| Réservations du jour libérées au reset | le risque des positions héritées appartient au risque portefeuille (§27), pas au budget des nouveaux trades |
| Kill switch collant à travers le reset | sheet §57 : « jusqu'à validation du système » |
| Les pertes réalisées consomment le budget réel (pas le théorique) | un gap au-delà du stop doit réduire le budget restant (sheet §31) |
| Plafonds portefeuille/devise `None` par défaut | valeurs à définir avant le réel (Q-002/Q-005) : mécanisme codé et testé, valeur non inventée |

## Décisions techniques prises en phase 5

| Décision | Motif |
|---|---|
| Jeton signé en HMAC sur une **chaîne canonique explicite** | un ordre de champs figé, écrit à la main, ne peut pas changer silencieusement avec une refactorisation Pydantic |
| `domain/services/approval.py` plutôt que `gateways/` | primitive partagée Risk↔Gateway ; la placer dans `gateways/` créait une dépendance `infrastructure → gateways` contraire aux couches |
| Réponse broker perdue → `UNKNOWN`, jamais de rejeu | l'ordre est peut-être passé ; un retry aveugle doublerait la position (PLAN §64-65) |
| `unique(approval_id)` en base pour l'usage unique | seule la base tranche une course entre deux requêtes concurrentes |
| Bande d'entrée = fraction de la distance au stop | un fill trop éloigné change le R/R et le risque réellement pris : l'autorisation ne le couvre plus (MASTER §9) |
| Fill hors bande → kill switch, position conservée | « slippage extrême » est un déclencheur documenté (MASTER §24) ; fermer d'office serait une décision métier non spécifiée |
| Toute divergence de réconciliation est critique | « position not reconciled » (PLAN §136) et « unknown exposure » (MASTER §24) |
| Aucune valeur par défaut pour la clé de signature | une clé par défaut permettrait de forger une approbation |
| Le Gateway appelle le RiskService en direct | PLAN §58 fige 6 endpoints risk sans mutation ; passer par HTTP exigerait d'en inventer un (RISK-023) |

## Décisions techniques prises en phase 6

| Décision | Motif |
|---|---|
| Permissions déclarées **dans** le `ToolSpec` | impossible de déclarer un outil sans déclarer qui l'appelle ; la règle casse à l'import, pas en production |
| Ports étroits par serveur (`BrokerReadPort`…) | le moindre privilège devient une propriété de typage vérifiée par mypy, pas une convention |
| Permission vérifiée **avant** les arguments | un appel interdit ne doit pas même faire analyser sa charge utile |
| `list_tools` filtre par rôle | la visibilité est un droit : un analyste n'apprend pas l'existence d'un outil d'écriture |
| `evaluate_trade` retire le jeton d'approbation | le jeton est un moyen d'écrire chez le broker ; il n'a rien à faire dans un contexte LLM où il serait journalisé ou recopié |
| Aucun fournisseur macro « mock » | un consensus inventé deviendrait une thèse de trade ; les bougies mock sont inoffensives, un chiffre macro ne l'est pas |
| `broker-write` ne vérifie aucun jeton | la vérification appartient au Gateway, en amont ; la dupliquer créerait deux implémentations d'une même règle de sécurité |
| Serveur d'écriture non constructible hors DEMO | un tel serveur ne doit pas exister, pas même désactivé (MASTER §1.5) |
| `portfolio.get_positions` ≠ `broker-read.get_positions` | confondre l'état local et la vérité broker supprimerait l'écart que la réconciliation détecte |
| Exposition notionnelle asymétrique | acheter 100 000 EUR/USD à 1,08 expose 108 000 USD, pas 100 000 |
| Catalogue exporté en JSON versionné | une permission élargie devient un diff en revue et un échec de CI |
| Transport laissé ouvert | l'audit du framework Hermes (phase 0) doit dire ce qui est supporté ; interdiction de coder contre une primitive supposée |

## Décisions techniques prises en phases 7-8

| Décision | Motif |
|---|---|
| `execution_request_id` = UUID5(`decision_id`) | rejouer une décision après une panne retombe sur la même requête, dédoublonnée par le Gateway : l'idempotence traverse la chaîne |
| Le pipeline refuse, il ne décide jamais | transformer un TRADE invalide en WAIT serait décider à la place d'Hermes (invariant 1) ; le refus est un résultat, persisté |
| Identité d'agent attribuée par le runner | un agent qui s'auto-déclare pourrait usurper un autre rôle dans le dossier d'Hermes |
| Un `FACT` sans source rejeté par le schéma | c'est une hypothèse mal étiquetée (PLAN §83) — la distinction est structurelle, pas stylistique |
| Serveurs MCP d'un agent dérivés du rôle | aucun champ de configuration à élargir par erreur ; la matrice de la phase 6 reste l'unique vérité |
| Le processus MCP `risk` sans clé de signature | il peut évaluer, jamais émettre un jeton exécutable — un canal LLM ne transporte aucun moyen d'écriture |
| Review non bloquante mécaniquement | MASTER §4.4 : « le rapport revient à Hermes. Hermes décide » ; le cycle garantit seulement qu'elle a eu lieu avant tout TRADE |
| `TechnicalVerdict.VALID` → `TRADE_CANDIDATE` | MASTER §4.2 prime sur le choix local antérieur ; aucune utilisation existante |
| Skills = pointeurs vers les IDs de règles | MASTER §7 interdit de dupliquer les documents ; un test borne leur taille et vérifie chaque ID cité |

## Décisions techniques prises en phases 9-14

| Décision | Motif |
|---|---|
| `Unevaluable` distinct de « pas de déclenchement » | une condition qu'on ne sait pas évaluer et une condition non déclenchée mènent à des actions opposées ; les confondre rendrait une panne de source invisible |
| Table de routage exhaustive sur `EventType` | un type non routé est une erreur de configuration ; le deviner reviendrait à inventer une politique |
| `BROKER_DISCONNECTED` → réconciliation, pas liquidation | un incident technique ne doit jamais fermer des positions (invariant 11) |
| Le moniteur de positions n'émet aucun événement | « stop approché » n'est ni dans le catalogue fermé de MASTER §14 ni dans PLAN §95 ; l'ajouter serait inventer une règle |
| Stop non élargissable vérifié **deux fois** | le Gateway est le dernier rempart avant le broker : il ne fait confiance à personne, pas même au Risk Engine |
| Dossier post-trade gelé **avant** l'agent | l'archive ne doit pas dépendre de la réussite d'un LLM |
| `build_price_path` rend `None` plutôt qu'une interpolation | un chemin de prix inventé passerait pour une observation |
| `summarize` rend `None`, jamais 0, sur échantillon vide | « 0 % de réussite sur zéro trade » est faux ; « inconnu » est vrai |
| Les leçons validées survivent à un échantillon vide | une leçon validée a franchi backtest, walk-forward et shadow : elle ne dépend pas de la requête courante |
| `StrategyProposal.approved = False` par défaut | l'approbation est humaine (invariant 9) ; un défaut à `True` rendrait l'auto-modification possible par omission |
| Septième domaine MCP pour l'expérience | MASTER §8 s'ouvre sur « MCP séparés par domaine », ce qui prime sur l'entassement dans la liste figée du Portfolio MCP |
| `paused` local à la supervision | une pause n'est pas un kill switch ; confondre les deux serait dangereux dans les deux sens |
| Motif obligatoire (≥ 3 caractères) sur toute action | un audit sans motif est illisible six mois plus tard |

## Décisions techniques prises en phase 15

| Décision | Motif |
|---|---|
| Quatre issues de vérification, pas un booléen | `SKIPPED` / `UNAVAILABLE` / `INCOHERENT` mènent aux mêmes conséquences immédiates mais à des diagnostics opposés ; **ignorer n'est pas constater**, et seule une contradiction avérée engage le verrou |
| Base injoignable → `halted`, **sans** kill switch | l'état du Risk Engine vit en base : se déclarer verrouillé sans pouvoir l'écrire serait un mensonge |
| Aucun `MockBroker` en exploitation | un mock fabriquerait des positions plausibles — exactement le mensonge que tout le système est conçu pour empêcher |
| `clock_timestamp()` et non `now()` | `now()` rend l'heure de début de transaction : la comparaison mesurerait la durée de la transaction autant que la dérive |
| Une transaction par tour de service | un tour raté ne laisse jamais un demi-état ; une session empoisonnée ne survit pas à son tour |
| Compose de production **autonome**, pas une surcharge | la sémantique de fusion et le tag `!override` ne sont pas vérifiables sans Docker ici ; un fichier lisible d'un bout à l'autre vaut mieux qu'une fusion supposée |
| `broker-mcp`, `other-mcp`, `hermes` absents de la pile | ce ne sont pas des démons (stdio, invocation par cycle) ; en faire des conteneurs supposerait un transport HTTP inexistant |
| Rétention appliquée **après** le dump | purger avant un dump raté laisserait un VPS sans aucune sauvegarde |
| Test de restauration à chaque sauvegarde | une sauvegarde jamais restaurée n'est pas une sauvegarde |
| `unless-stopped` et non `always` | un service arrêté à la main après incident doit **rester** arrêté, y compris après un reboot |
| `DEAD_LETTER` critique par défaut, mais configurable | FONCTIONNEMENT §7 impose de vérifier les événements non traités sans fixer la sanction ; configurable parce que le document est muet, pas parce que la prudence serait optionnelle |
| Événements bloqués en `PROCESSING` signalés, jamais rejoués | rejouer un événement dont on ignore l'avancement est précisément ce qu'interdit EXEC-012 |
| Invariants de déploiement testés en CI | un compose dérive en silence : personne ne le relit tant que la pile monte |

## Écarts assumés vis-à-vis du plan

1. **Phase 0 réalisée après les phases 1-6.** L'ordre du plan la place en
   premier. Vérifié rétroactivement : aucune phase n'avait codé contre une API
   supposée — connecteur, source macro et transport MCP étaient délibérément
   absents.
2. **Arborescence `docs/`** : `docs/strategie/` conservé au lieu de
   `docs/strategies/`.
3. **Phase 15, §120** : trois des douze services listés sont absents de la
   pile, parce que ce ne sont pas des processus résidents. L'écart est
   documenté dans le compose et vérifié par test.
4. **Phase 16 hors périmètre** : le burn-in démo est une opération
   d'exploitation, prise en charge par l'exploitant.
