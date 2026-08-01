# Rapport de fin de phase 1 — Fondation du projet

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés

### Racine
`pyproject.toml`, `Makefile`, `docker-compose.yml`, `alembic.ini`,
`.env.example`, `.gitignore`, `.dockerignore`, `.pre-commit-config.yaml`,
`README.md`.

### Domaine
- `domain/clock.py`
- `domain/enums/{common,lifecycle}.py`
- `domain/models/{common,events,health,strategy_version,trading}.py`

### Infrastructure
- `infrastructure/config/{settings,safety}.py`
- `infrastructure/logging/setup.py`
- `infrastructure/metrics/registry.py`
- `infrastructure/db/{base,models,session,health}.py`

### Applications
- `apps/control_api/{main,health,middleware}.py`

### Base de données
- `db/migrations/{env.py,script.py.mako}`
- `db/migrations/versions/0001_foundation.py`

### Outillage
- `scripts/{export_schemas.py,check_safety.py,make.ps1}`
- `.github/workflows/ci.yml`
- `deploy/docker/Dockerfile`
- `schemas/*.schema.json` (13 contrats générés)

### Documentation
- `docs/architecture/current-state.md`
- `docs/implementation/backlog.md`
- `docs/runbooks/local-development.md`
- ce rapport

### Tests
- `tests/conftest.py`
- `tests/unit/` : `test_settings_safety.py`, `test_domain_common.py`,
  `test_domain_entities.py`, `test_events.py`, `test_logging.py`,
  `test_db_health.py`, `test_migrations.py`, `test_enums_match_specification.py`,
  `test_schemas_export.py`
- `tests/integration/test_control_api.py`

L'arborescence complète du PLAN §3 est créée ; les répertoires des phases
suivantes contiennent un `.gitkeep`.

---

## 2. Architecture réalisée

Trois couches, sans dépendance inversée :

```text
apps/            services deployables (control-api)
   |
infrastructure/  config, DB, logs, metriques
   |
domain/          contrats et vocabulaire, sans infrastructure
```

`domain/` ne dépend d'aucun composant technique et ne contient aucun secret.
Aucune règle métier de trading n'a été écrite : la phase 1 pose les contrats et
les invariants transverses (UTC, `Decimal`, UUID, `correlation_id`,
idempotence, versionnement).

---

## 3. Migrations

`0001_foundation` — réversible.

| Table | Rôle |
|---|---|
| `strategy_versions` | version + SHA256 des documents métier ; `UNIQUE(area, version)` |
| `events` | Event Bus / outbox ; `UNIQUE(deduplication_key)` |
| `system_health` | historique des contrôles de santé |
| `audit_log` | piste d'audit |

Toutes les tables portent `id` (UUID), `created_at`, `updated_at` en
`timestamptz`. Les colonnes énumérées sont contraintes par `CHECK` généré
depuis les énumérations du domaine.

---

## 4. Tests unitaires

94 tests, tous verts. Points couverts en priorité :

- **verrou démo** : valeurs par défaut, refus du réel même avec tous les
  contrôles réunis, refus d'un seul drapeau, phrase de confirmation erronée,
  configuration incohérente, non-fuite des secrets ;
- **types financiers** : `Decimal` exact, prix strictement positifs, refus des
  valeurs non finies, addition inter-devises interdite ;
- **temps** : refus des datetimes naïfs, normalisation UTC des décalages ;
- **idempotence** : format de la clé de déduplication, stabilité entre deux
  émissions du même fait, indépendance au fuseau ;
- **journalisation** : présence des champs obligatoires, rédaction par nom de
  clé, par type `SecretStr`, et dans les dictionnaires imbriqués ;
- **sonde de santé** : toute panne devient `DOWN`, jamais une exception ;
- **vocabulaire** : conformité des énumérations aux documents métier ;
- **migrations** : émission du DDL hors ligne, couverture de toutes les tables,
  réversibilité.

---

## 5. Tests d'intégration

`tests/integration/test_control_api.py` — l'application est sollicitée via ASGI :
liveness indépendante de la base, readiness à `503` quand PostgreSQL est
injoignable, absence de fuite d'identifiants dans la réponse, identité du
service, exposition Prometheus, propagation du `X-Correlation-ID`.

---

## 6. Commandes d'exécution

```bash
make setup                 # environnement de développement
make ci                    # lint + typecheck + contrats + tests
make up                    # postgres + migrations + control-api
make safety                # état du verrou démo
```

Sous Windows sans `make` : `.\scripts\make.ps1 <cible>`.

---

## 7. Configuration nécessaire

Copier `.env.example` vers `.env`. Toutes les variables ont un défaut sûr :
`demo_mode=true`, `broker_environment=DEMO`, `trading_mode=OBSERVE`,
`broker_base_url` **vide** (aucune API broker n'est supposée avant l'audit de
la phase 0). Les secrets ne transitent que par l'environnement.

---

## 8. Limitations

1. **Docker non vérifié sur ce poste** : ni Docker ni `make` n'y sont
   installés. `Dockerfile` et `docker-compose.yml` sont écrits selon PLAN
   §120-122 mais n'ont pas été exécutés (backlog P1-006). La CI les construit.
2. **Migrations non appliquées sur une vraie base** : validées hors ligne
   (génération du DDL) et par comparaison des noms de contraintes entre ORM et
   migration. `alembic upgrade head` + `alembic check` + `downgrade base`
   tournent en CI sur un PostgreSQL réel.
3. **Phase 0 non réalisée** : audits documents/Hermes/broker et ADR restent à
   produire (backlog P0-001 à P0-005).
4. **`system_health` n'est pas encore alimentée** : la table existe, aucun
   service n'y écrit (backlog P1-005).
5. **Aucune logique métier** : ni indicateur, ni zone, ni règle de risque, ni
   broker — conforme au périmètre de la phase.

---

## 9. Risques connus

| Risque | Mitigation en place |
|---|---|
| Passage au réel par accident | cinq contrôles cumulatifs + refus inconditionnel tant que la procédure n'existe pas ; journal `CRITICAL` au démarrage ; test dédié |
| Fuite de secrets par les logs | rédaction par processeur (indépendante de la discipline d'appel) + `SecretStr` + `detect-private-key` en pre-commit |
| Fuite de la DSN par un endpoint public | la sonde n'expose que le **type** d'exception ; test de non-régression |
| Perte de précision monétaire | `Decimal` imposé par les types du domaine ; `float` impossible à injecter via les contrats |
| Dérive entre modèles et migrations | `alembic check` en CI + test de couverture des tables |
| Dérive entre modèles et contrats JSON | `--check` en CI et en pre-commit |
| Datetime naïf en base | refusé à la validation, pas seulement déconseillé ; lint `DTZ` |

---

## 10. Critères de sortie

> PLAN §20 : « le projet peut être cloné sur une machine vierge et lancé avec
> quelques commandes ».

| Critère | État |
|---|---|
| Repository initialisé, `.gitignore`, pre-commit | fait |
| Docker Compose | écrit, non exécuté sur ce poste |
| PostgreSQL + migrations Alembic | fait (application réelle vérifiée en CI) |
| Schémas Pydantic + contrats JSON versionnés | fait |
| Configuration centrale, `demo_mode` par défaut | fait |
| Gestion des secrets | fait |
| Logs JSON | fait |
| Endpoints de santé | fait |
| CI (lint, typecheck, tests, migration check, docker build) | fait |
| Objets fondamentaux (MASTER §36) | fait |

**Atteint**, à la réserve n°1 près : la vérification Docker demande une machine
équipée.

---

## 11. Phase suivante

Deux options, dans cet ordre de préférence :

1. **Phase 0** (recommandé) — le plan la place avant tout le reste, et la
   phase 2 en dépend : sans `business-rules-matrix.md`, le Technical Engine
   coderait des règles sans identifiants stables ; sans audit broker, la
   phase 5 est bloquée.
2. **Phase 2 — Market Data + Technical Engine** : modèle `Candle`, ingestion
   OHLC, distinction bougie clôturée / bougie vivante, indicateurs purs
   (EMA/ATR/RSI/Bollinger), détection de swings avec `confirmed_at`, moteur
   Dow, patterns de chandeliers, moteur de confirmation, état de volatilité,
   extension de prix, API interne de snapshot technique.
   Critère de sortie : mêmes entrées = mêmes sorties, sans look-ahead.
