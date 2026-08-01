# Backlog

> PLAN §143 — chaque TODO porte un ID, une priorité, une phase, une dépendance,
> une raison et un statut.

Statuts : `OPEN`, `IN_PROGRESS`, `DONE`, `DROPPED`.

---

## Phase 0 — audit (terminée)

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P0-001 | haute | 0 | — | `docs/architecture/source-documents.md` : six documents inventoriés, SHA256 vérifiés en CI par `scripts/check_source_documents.py`. | DONE |
| P0-002 | haute | 0 | P0-001 | `docs/architecture/business-rules-matrix.md` : les cinq domaines renseignés (FUND 21, TECH 45, RISK 30, EXEC 20, SYSTEM 30 règles). Registres exécutables pour RISK, EXEC et TECH, synchronisés par test. | DONE |
| P0-003 | haute | 0 | — | `docs/architecture/hermes-framework-audit.md` : Claude Code 2.1.220, quinze primitives qualifiées contre la CLI réelle. | DONE |
| P0-004 | haute | 0 | — | `docs/architecture/broker-audit.md` : Capital.com API REST v1 auditée sur documentation publique ; `BrokerAdapter` confirmé sans méthode orpheline. | DONE |
| P0-005 | moyenne | 0 | P0-003, P0-004 | ADR 001 à 006 rédigés. | DONE |
| P0-006 | basse | 7 | — | Registres exécutables pour FUND et SYSTEM : à créer quand un composant appliquera ces règles en code. Aujourd'hui documentaires. | OPEN |
| P0-007 | basse | 0 | — | Aucun des six documents métier ne porte d'en-tête `version:` / `date:`. Le SHA256 en tient lieu. Ajouter un en-tête exigerait de modifier des documents validés : à décider. | OPEN |
| P0-008 | moyenne | 15 | — | Capacités du VPS (PLAN §5) non auditées : aucun VPS n'est provisionné. Rejouer l'audit Hermes sur Linux avant le burn-in. | OPEN |
| P0-009 | **haute** | 15 | P0-003 | **Figer la version de Claude Code sur le VPS** et désactiver `autoUpdatesChannel` : une mise à jour automatique peut changer le comportement pendant un burn-in. | OPEN |
| P0-010 | moyenne | 5 | P0-004 | Reformuler **EXEC-008** : Capital.com ne permet aucune clé d'idempotence client (`dealReference` serveur). L'unicité de `client_order_id` reste locale ; sa transmission au broker devient conditionnelle. | OPEN |

## Phase 1 — dette résiduelle



| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P1-001 | moyenne | 1 | — | ADR sur la sérialisation `Decimal` en chaîne JSON : choix pris pour la précision, il diverge des exemples numériques des documents et mérite d'être tracé. | OPEN |
| P1-002 | moyenne | 1 | P0-001 | Alimenter `strategy_versions` avec les versions initiales des trois documents métier (seed `db/seeds/`). | OPEN |
| P1-003 | basse | 1 | — | Tests d'intégration sur PostgreSQL réel (insertion, violation d'unicité de `deduplication_key`, `CHECK`). Aujourd'hui couverts uniquement par la CI via `alembic check`. | OPEN |
| P1-004 | moyenne | 15 | — | Épingler les versions de dépendances (lockfile). Non fait en phase 15 : `pyproject.toml` fixe des bornes, pas un verrou reproductible. MASTER §50 l'exige (« dependency pinning »). | OPEN |
| P1-005 | basse | 1 | — | Persister les contrôles de santé dans `system_health` (la table existe, personne n'écrit dedans). | OPEN |
| P1-006 | moyenne | 1 | P0-003 | Vérifier l'image Docker et `docker compose` sur une machine disposant de Docker : non testés (Docker absent du poste de développement). | OPEN |

## Phase 2 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P2-001 | haute | 5 | P0-004 | `BrokerMarketDataProvider` : implémentation bloquée par l'audit broker (interdiction de coder contre une API supposée). Le protocole `MarketDataProvider` est prêt. | OPEN |
| P2-002 | moyenne | 2 | — | Calibrer par backtest les seuils sans source métier chiffrée : percentiles de volatilité (0.25/0.75/0.95), fenêtre et seuil de squeeze (90/0.15). | OPEN |
| P2-003 | basse | 2 | — | Calibrer l'heuristique de force des patterns (v1 : ratio de corps / fraction de mèche). | OPEN |
| P2-004 | moyenne | 9 | — | Ingestion planifiée/continue des bougies (scheduler + détection de trous de données → `DATA_FEED_FAILURE`). Aujourd'hui : script à la demande. | OPEN |
| P2-005 | basse | 2 | — | Décider du sort du MACD après tests d'ablation (stratégie technique §7 : à supprimer s'il est redondant). Non implémenté à ce stade. | OPEN |

## Phase 3 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P3-001 | moyenne | 3 | — | Calibrer par backtest les coefficients du Zone Engine : `merge_distance_atr` (0,5), `atr_buffer_factor` (0,25), poids du score, seuils consolidation/impulsion/réaction. Le document impose explicitement de valider `k` expérimentalement (stratégie technique §5). | OPEN |
| P3-002 | basse | 3 | — | Lignage de zone : `zone_id` dérive du niveau fondateur ; en cas de fusion de deux clusters, l'identifiant du plus ancien l'emporte et l'autre disparaît. Tracer les fusions/scissions pour le suivi long terme. | OPEN |
| P3-003 | moyenne | 9 | — | Émission des événements de zone (`PRICE_ZONE_ENTERED`, `ZONE_BROKEN`, `RETEST_DETECTED`) : le moteur détecte ces transitions, le Watcher devra les publier sur l'Event Bus. | OPEN |
| P3-004 | basse | 3 | — | Le Confirmation Engine (phase 2) accepte un `PriceInterval` ; le brancher sur les vraies zones du Zone Engine dans le snapshot technique (aujourd'hui `zone=None`). | OPEN |

## Phase 4 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P4-001 | haute | 5 | P0-004 | Equity de référence du reset : lue depuis la configuration ; à remplacer par l'equity du compte broker démo au reset. | OPEN |
| P4-002 | basse | 4 | — | Calibrer la marge de slippage du sizing (0,05 initial, sans source chiffrée — sheet §31). | OPEN |
| P4-003 | haute | 5 | P0-004 | `InstrumentMetadata` (pip, pas, taux de conversion) fourni par l'appelant ; à servir en interne depuis les métadonnées broker. | OPEN |
| P4-004 | moyenne | 5 | P0-004 | Seuil de spread relatif à l'historique de la paire (sheet §32) : nécessite l'historique de spread ; seuils statiques par paire en attendant. | OPEN |
| P4-005 | moyenne | 15 | — | Concurrence multi-instances du Risk Engine : `FOR UPDATE` en place, pas de test multi-écrivains (mono-instance jusqu'au durcissement VPS). | OPEN |

## Phase 5 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P5-001 | moyenne | 9 | — | Réconciliation planifiée (« toutes les X secondes », PLAN §65) : aujourd'hui à la demande via endpoint. Relève du Scheduler. | OPEN |
| P5-002 | basse | 5 | — | Calibrer la tolérance de bande d'entrée (0,2 × distance au stop) et le TTL du jeton (300 s). | OPEN |
| P5-003 | basse | 10 | — | Réparation automatique d'un écart de stop/target à la réconciliation : décision métier non spécifiée, escalade seulement aujourd'hui. | OPEN |
| P5-004 | basse | 5 | P0-004 | Fills partiels : un seul fill par ordre aujourd'hui (PLAN §61 ne modélise qu'un `filled_price`). À revoir selon le broker réel. | OPEN |
| P5-005 | moyenne | 9 | — | Suivi des ordres LIMIT jusqu'au fill (pending → filled) : relève du Watcher. | OPEN |
| P5-006 | haute | 5 | — | **Connecteur démo réel** Capital.com. L'audit est fait ; restent les huit points du `broker-audit.md` §8, qui exigent une clé API démo. C'est l'étape suivante concrète. | OPEN |

## Phase 6 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P6-001 | moyenne | 6 | P0-003 | Conflit de nom : le paquet local `mcp/` (arborescence PLAN §3) et le SDK Python officiel du protocole ne peuvent pas cohabiter. Arbitrage à prendre avec l'audit Hermes, qui dira si ce SDK est nécessaire. | OPEN |
| P6-002 | basse | 6 | P0-004 | Heure d'été non gérée : fenêtres de session fixes en UTC. **L'audit ouvre une meilleure voie** : `openingHours` et `marketStatus` de Capital.com font autorité et remplaceront la convention interne. | OPEN |
| P6-003 | basse | 6 | — | Aucun calendrier de jours fériés : la liste est configurable et vide. Un calendrier inventé serait pire que pas de calendrier. | OPEN |
| P6-004 | moyenne | 6 | P0-004 | `get_spread` et `get_fills` sans source. **Débloqué par l'audit** : Capital.com expose `bid`/`offer` sur `/markets/{epic}` et l'historique via `/history/activity`. À livrer avec le connecteur. | OPEN |
| P6-005 | haute | 6 | — | **Aucune source macro** : les neuf outils du Macro Data MCP refusent. Le contrat point-in-time existe ; l'alimentation reste à choisir. Bloque l'analyse fondamentale (phase 8). | OPEN |
| P6-006 | haute | 6 | P0-003 | Transport MCP : **fermé en phase 7** — stdio JSON-RPC (`mcp/common/stdio.py` + `scripts/serve_mcp.py`), un processus = un serveur = un rôle, configs générées dans `hermes/config/mcp/`. | DONE |
| P6-007 | basse | 6 | — | Taxonomie de thèmes macro (`get_theme_exposure`) : non définie par les documents, configurable et vide par défaut. | OPEN |

## Phases 7-8 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P7-001 | **haute** | 7 | — | **Première invocation réelle du binaire Claude Code** : la commande est vérifiée contre l'audit, `ClaudeCodeInvoker` n'a jamais rencontré le binaire. À faire en conditions contrôlées (mode OBSERVE), avant la phase 9. Valide aussi l'enveloppe exacte de `--output-format json`. | OPEN |
| P7-002 | moyenne | 9 | — | Reprise d'une décision persistée sans issue (panne entre persistance et traitement) — PLAN §155. Le pipeline persiste avant d'agir ; la reprise automatique reste à câbler. | OPEN |
| P7-003 | moyenne | 9 | — | Budgets par jour et par cycle d'analyse (PLAN §153) : seul le plafond par invocation existe. | OPEN |
| P8-001 | basse | 8+ | — | Sous-agents (MASTER §5-6) : déclarés en `planned_subagents`, à ajouter un par un avec mesure de coût/valeur (PLAN §87). | OPEN |
| P8-002 | moyenne | 8 | P7-001 | Calibrer les missions d'agents face à un vrai LLM (qualité des sorties, respect spontané des contrats). | OPEN |
| P8-003 | basse | 8 | — | Mesure de coût par agent (PLAN §87) au-delà du plafond par invocation. | OPEN |

## Phases 9-11 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P9-001 | moyenne | 9 | P7-001 | Réveil d'Hermes désactivé (`wake_enabled=False`) : la politique de routage est complète, seule l'invocation réelle manque. | OPEN |
| P9-002 | basse | 9 | — | Les conditions de surveillance périmées sont ignorées au tour courant mais jamais désactivées en base : le balayage relève du Scheduler. | OPEN |
| P10-001 | basse | 10 | — | Pas de trailing stop : aucun document métier ne le décrit. À ne pas inventer. | OPEN |
| P10-002 | moyenne | 10 | P4-003 | PnL latent exprimé en devise de cotation : la conversion vers la devise de compte exige un taux de change fiable. | OPEN |
| P11-001 | moyenne | 11 | P8-002 | Qualité des interprétations post-trade : jamais confrontée à un vrai LLM. | OPEN |

## Phases 12-13 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P12-001 | **haute** | 12+ | — | Aucun moteur de backtest : les `ValidationRun` sont **enregistrés**, pas exécutés. Sans lui, aucune leçon ne peut légitimement atteindre `VALIDATED`. | OPEN |
| P12-002 | basse | 12 | — | Similarité de trades sur critères exacts, sans notion de distance. | OPEN |
| P13-001 | basse | 13 | P12-001 | Aucune leçon réelle : il n'existe pas encore de trades clos. | OPEN |

## Phase 14 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P14-001 | moyenne | 14 | — | Aucune authentification sur la Control API : l'accès passe par un tunnel SSH sur la boucle locale. À revoir avant tout accès distant direct. | OPEN |
| P14-002 | basse | 14 | — | Pas de frontend : l'API est consommée en HTTP brut. MASTER §49 ne l'exige pas. | OPEN |
| P14-003 | basse | 14 | — | `/charts/{pair}` sans constructeur branché : renvoie `AUCUN_MOTEUR_DE_GRAPHIQUE_CONFIGURE`. Les zones doivent venir du Zone Engine, jamais du frontend (§118). | OPEN |

## Phase 15 — dette résiduelle

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| P15-001 | moyenne | 15 | — | Événements bloqués en `PROCESSING` après un crash : signalés au démarrage, jamais requeués automatiquement. Rejouer un événement dont on ignore l'avancement est ce qu'interdit EXEC-012 ; la reprise sûre demande un marqueur de progression. | OPEN |
| P15-002 | basse | 15 | — | La sonde d'horloge compare le processus à PostgreSQL : vaine si les deux partagent l'hôte. La garantie NTP réelle est au niveau système (`hermes-clock-check.timer`). | OPEN |
| P15-003 | moyenne | 15 | — | Aucune alerte sortante : la supervision est en *pull*. MASTER §50 mentionne « alertes » sans en fixer le canal. | OPEN |
| P15-004 | basse | 15 | — | Surveillance disque manuelle (MASTER §50 : « disk monitoring »). | OPEN |
| P15-005 | moyenne | 15 | — | Les scripts d'exploitation (`backup.sh`, `restore-test.sh`, `check-permissions.sh`, `clock-check.sh`) ne sont pas exécutés en CI : ni hôte POSIX, ni PostgreSQL. Leurs invariants sont testés, pas leur exécution. | OPEN |
| P15-006 | moyenne | 15 | P1-006 | `docker compose config` jamais validé sur `docker-compose.prod.yml` : Docker absent du poste de développement. | OPEN |
| P15-007 | basse | 15 | — | `MemoryDenyWriteExecute` retiré des unités systemd : durcissement réel mais non vérifiable ici, connu pour interagir avec certaines extensions C. À valider sur le VPS puis réintroduire. | OPEN |
| P15-008 | moyenne | 16 | P5-006, P7-001 | Aucune rotation de secrets automatisée (MASTER §50 : « secret rotation ») : procédure manuelle documentée au runbook. | OPEN |

## Enrichissement day trading — dette résiduelle

**Règle de tri** (posée par le propriétaire) : *« toute dette touchant au
risque, aux hard gates, à l'exécution, au flat, à l'idempotence ou à la
cohérence du portefeuille doit être résolue avant de déclarer l'implémentation
terminée »*. La colonne `Tri` applique cette règle littéralement — elle ne
mesure pas la gêne, elle répond à une seule question : cette dette touche-t-elle
l'une des six catégories ?

- **BLOQUANT** — touche l'une des six. Résolu avant clôture, sans exception.
- **IMPORTANT** — dégrade une décision ou une mesure sans jamais laisser passer
  un trade qui aurait dû être refusé.
- **NON_BLOQUANT** — confort, traçabilité, ou limitation assumée et documentée.

Trois entrées étaient BLOQUANTES ; les trois sont résolues. Aucune dette
ouverte ne touche plus le risque, les hard gates, l'exécution, le flat,
l'idempotence ou la cohérence du portefeuille.

| ID | Tri | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|---|
| PE-001 | IMPORTANT | **haute** | enrichissement | P6-005 | **Taux 2 ans et repricing overnight** : aucune source. Le pricing gap (§6.6), la lecture post-news (§10.5) et la contradiction prix/taux restent dégradés. Les quatre outils macro ajoutés répondent `SOURCE_UNAVAILABLE`. | OPEN |
| PE-002 | **BLOQUANT** | **haute** | enrichissement | — | **Contexte métier de session non câblé** : les contrôles de watchlist, plan conditionnel, tier de liquidité, veto de fond, régulateur et statut de journée restaient « visibles mais non évaluables ». **Résolu** : `RiskService` relit ces faits en base (`PersistedSessionContext`) et les applique **par-dessus** ce que l'appelant transmet ; le pipeline ne transmet plus que des `AnalysisFacts`, dont aucun champ ne peut desserrer une porte ; la qualité A+ est recalculée par le moteur ; sans source branchée, l'évaluation **refuse** au lieu de s'abstenir. | RÉSOLU |
| PE-003 | NON_BLOQUANT | moyenne | enrichissement | — | **Tick volume** : le modèle `Candle` n'a qu'un champ `volume`, de fiabilité non établie. Le VWAP répond `VWAP_UNAVAILABLE` plutôt que de calculer sur rien (§9.6). Fiabilité à qualifier avec le connecteur broker. | OPEN |
| PE-004 | IMPORTANT | moyenne | enrichissement | — | **Seuils initiaux sans source chiffrée** : demi-vies 36 h / 168 h, pricing gap 10 pb, amplitude minimale de réaction, tolérance de retest, buffer de stop, seuils d'alerte marché, `MIN_SEGMENT_SAMPLE=30`. Tous configurables, tous à calibrer par backtest. | OPEN |
| PE-005 | NON_BLOQUANT | moyenne | enrichissement | PE-004 | **Estimateur d'intervalle non injecté** : sans lui, `is_cuttable` reste faux et la revue hebdomadaire ne coupe aucune session, paire ou setup. Délibéré — l'absence de mesure ne doit pas autoriser une décision durable. | OPEN |
| PE-006 | **BLOQUANT** | moyenne | enrichissement | — | **13 champs de contexte post-trade perdus à l'écriture** : présents dans `TradeFeatures`, absents de `trade_features`. `by_weekday` segmentait donc sur un `day_of_week` toujours nul — statistiques d'apparence normale, segmentation entièrement `UNKNOWN`, et le régulateur mesure sur ces statistiques. **Résolu** : colonnes réelles (migration `0015`), mapping aller-retour, test de non-régression. | RÉSOLU |
| PE-007 | **BLOQUANT** | basse | enrichissement | — | **Trois implémentations du contrôle de flat**, divergentes sur le seuil, l'ancrage et la source. Le seuil surtout : `check_flat_compliance` comparait à la fin de la journée logique (23h00) au lieu de l'échéance du flat (22h45) — quinze minutes pendant lesquelles une position ouverte violait le flat obligatoire tout en passant le contrôle. **Résolu** : une seule implémentation, journée vérifiée passée en paramètre, démarrage et reset y sont routés. | RÉSOLU |
| PE-008 | NON_BLOQUANT | basse | enrichissement | — | Les identifiants `ROUTINE-xxx` cités dans les skills ne sont pas vérifiés par `tests/unit/test_hermes_assets.py` : sa regex ignore ce domaine. Les 10 nouveaux skills ne figurent pas non plus dans `REQUIRED_SKILLS`. | OPEN |
| PE-009 | NON_BLOQUANT | basse | enrichissement | — | `WeeklyReview.decisions` ne porte que des enums, sans cible : la revue peut dire `DISABLE_PAIR` sans dire laquelle. `cuttable_segments()` rend les noms, mais l'information n'est pas dans le contrat persisté. | OPEN |
| PE-010 | NON_BLOQUANT | moyenne | enrichissement | P5-006 | La routine tourne en mode dégradé assumé : sondes de santé broker, spread et réconciliation à `None`, donc la journée ne s'ouvre jamais en `OPEN`. C'est le comportement voulu tant que le connecteur manque. | OPEN |
| PE-011 | IMPORTANT | basse | enrichissement | — | `first_vs_second_trade` ordonne par `closed_at` faute d'instant d'entrée dans `TradeFeatures` : deux positions qui se chevauchent peuvent être rangées dans le mauvais ordre. | OPEN |
| PE-012 | NON_BLOQUANT | basse | enrichissement | — | `pair_window_mode` : l'union est retenue (D-02), l'intersection reste configurable. Seule la mesure tranchera lequel est le bon. | OPEN |

## Points métier à trancher (identifiés à la lecture des documents)

| ID | Prio | Phase | Dépendance | Raison | Statut |
|---|---|---|---|---|---|
| Q-001 | moyenne | 4 | P0-002 | Heure exacte du reset journalier. `sheet.md` §4 recommande `00:00 UTC` sans l'imposer. À rendre configurable et à documenter. | OPEN |
| Q-002 | moyenne | 4 | P0-002 | Plafond de risque **portefeuille** global, distinct du plafond journalier de 2 %. `sheet.md` §27 exige qu'il soit défini explicitement avant tout passage au réel, sans en fixer la valeur. | OPEN |
| Q-003 | basse | 4 | P0-002 | Seuils du Trade Quality Score (`sheet.md` §9 : 0-59 / 60-74 / 75-89 / 90-100) présentés comme non universellement optimaux : à valider par backtest, donc configurables. | OPEN |
| Q-004 | basse | 2 | P0-002 | Paramètres `N` de détection des swings et coefficient `k` du buffer ATR : à valider par backtest (stratégie technique §4 et §17). | OPEN |
| Q-005 | moyenne | 4 | P0-002 | Plafond d'exposition nette par devise (sheet §28-29) : mécanisme implémenté, valeur à définir avant le réel. | OPEN |
| Q-006 | basse | 4 | — | Un ordre annulé avant exécution conserve-t-il son slot de « trade initié » ? Hypothèse conservatrice retenue : oui (budget libéré, slot conservé). | OPEN |
