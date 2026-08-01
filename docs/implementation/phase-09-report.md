# Rapport de fin de phase 9 — Watcher et Event Bus

> Format imposé par PLAN §141. Date : 2026-08-01.

C'est la phase qui rend l'**autonomie événementielle** possible : jusqu'ici,
rien ne pouvait réveiller le système. Sans Watcher, une décision `WAIT` créait
une `WatchCondition` que personne n'évaluait, et Hermes dormait indéfiniment.

---

## 1. Fichiers créés / modifiés

### Event Bus — `infrastructure/events/`
- **`repository.py`** — outbox PostgreSQL (ADR 002). `claim_batch` réserve un
  lot avec `SELECT ... FOR UPDATE SKIP LOCKED` : deux workers concurrents ne
  se disputent jamais le même événement. `mark_failed` rend le nouveau statut
  (`PENDING` puis `DEAD_LETTER` après `max_attempts`) — un échec devient
  **visible**, jamais silencieux. L'idempotence vient de la contrainte
  d'unicité sur `deduplication_key`, pas du code applicatif.

### Watcher — `apps/watcher/`
- **`evaluators.py`** — sept évaluateurs **purs**, rendant
  `TriggerResult | Unevaluable | None`. La distinction est le cœur de la
  phase : *inévaluable* n'est pas *pas de déclenchement*.
  `evaluate_price_breaks_level` juge sur la **clôture** (TECH-011) — une mèche
  qui traverse et revient est une réaction. `evaluate_spread_threshold` et
  `evaluate_macro_event` renvoient `Unevaluable` en citant P6-004 / P6-005
  plutôt que d'inventer une valeur plausible.
- **`watcher.py`** — boucle 24/7, **sans LLM** (invariant 3). Trois propriétés
  voulues : une condition qui lève est journalisée et n'arrête pas les autres ;
  inévaluable et non-déclenché sont comptés séparément ; la santé des
  dépendances est elle-même surveillée (`BROKER_DISCONNECTED`,
  `DATA_FEED_FAILURE`).

### Consommateur — `apps/event_worker/`
- **`policy.py`** — table `ROUTING` **exhaustive** sur `EventType` (un type non
  routé est une erreur de configuration, pas une donnée à deviner) et
  `NEVER_WAKE_HERMES`. Trois arbitrages : `DATA_FEED_FAILURE` → `KILL_SWITCH`
  (décider sur des données mortes est pire que ne pas décider) ;
  `BROKER_DISCONNECTED` → `DETERMINISTIC_CHECK` (réconcilier, pas liquider) ;
  `SPREAD_ABNORMAL` → `DETERMINISTIC_CHECK`.
- **`worker.py`** — seul composant qui réveille Hermes, et seulement si le
  réveil est activé. Le kill switch ne passe par aucun LLM (invariant 11).

### Scheduler — `apps/scheduler/scheduler.py`
Quatre tâches déterministes : reset journalier, réconciliation périodique
(ferme P5-001), balayage des setups périmés (RISK-025), cycle journalier
(désactivé par défaut, P7-001). Processus autonome parce que l'audit de la
phase 0 a établi `cron / scheduler : NOT_SUPPORTED`.

## 2. Architecture réalisée

```text
Watcher (30 s)          Scheduler (60 s)
    │ évalue                │ reset / réconcilie / expire
    v                       v
  events (outbox PostgreSQL)
    │ claim_batch (FOR UPDATE SKIP LOCKED)
    v
EventWorker ── ROUTING ──> IGNORE | UPDATE_STATE | DETERMINISTIC_CHECK
                           | KILL_SWITCH | WAKE_HERMES
```

## 3. Migrations

`0006_events` — table `events` (outbox), unique sur `deduplication_key`.

## 4-5. Tests — 59

**Event Bus (22)** : doublon rejeté par la clé de déduplication ; `claim_batch`
ne rend jamais deux fois le même événement ; `PENDING` → `DEAD_LETTER` après
épuisement des tentatives ; comptage par statut.

**Watcher (26)** : cassure jugée en clôture (une mèche ne déclenche pas) ;
spread et macro sans source → `Unevaluable`, comptés à part ; un évaluateur qui
lève n'arrête pas le tour ; la boucle survit à une panne de base ; **test
structurel** : la source du Watcher ne contient ni `AnalysisCycle`, ni
`HermesInvoker`, ni `invoke(`.

**Scheduler (11)** : reset à l'heure dite ; réconciliation à la période
configurée ; `SETUP_EXPIRED` émis une seule fois ; cycle journalier sauté quand
la journée est verrouillée.

## 6. Commandes

```bash
python -m apps.watcher        # ajouté en phase 15
python -m apps.event_worker
python -m apps.scheduler
```

## 7. Configuration nécessaire

`WatcherConfig` (intervalle, péremption des données), `SchedulerConfig`
(période de réconciliation, heure du cycle), `WorkerConfig` (taille de lot,
`wake_enabled`). Aucune valeur ne provient d'un document métier.

## 8. Limitations

1. Le réveil d'Hermes est **désactivé** tant que P7-001 n'est pas levé.
2. Le spread et les événements macro restent inévaluables (P6-004, P6-005).
3. Pas d'ingestion continue de bougies (P2-004).
4. Suivi des ordres LIMIT jusqu'au fill non câblé (P5-005).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Le Watcher décide | aucune dépendance vers Hermes, vérifié structurellement |
| Un événement se perd | outbox persistée, `DEAD_LETTER` visible |
| Double traitement | livraison at-least-once + transitions idempotentes par identifiant |
| Le Watcher meurt sur une panne | exception avalée par tour, retentée au suivant |
| Un incident technique liquide des positions | `BROKER_DISCONNECTED` → réconciliation, jamais fermeture |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Outbox avec déduplication (§88) | fait |
| Watcher sans LLM (§91) | fait, vérifié structurellement |
| Politique de routage complète (§92) | fait, exhaustive sur `EventType` |
| `WAIT` devient un état actif | fait |
| Scheduler autonome (audit phase 0) | fait |

## 11. Phase suivante

**Phase 10 — gestion des positions** (PLAN §93-99) : suivre une position
ouverte, accumuler MAE/MFE, et faire passer modifications et clôtures par le
Risk Engine.
