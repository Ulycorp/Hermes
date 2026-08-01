# Runbook — environnement de développement local

> Pour l'exploitation sur VPS (secrets, systemd, sauvegardes chiffrées,
> horloge, incidents), voir `vps-operations.md`.

## Prérequis

- Python 3.12 ou supérieur
- PostgreSQL 16 (ou Docker, qui le fournit)
- `make` (facultatif sous Windows : voir `scripts/make.ps1`)

## Installation

```bash
make setup
cp .env.example .env
```

`make setup` crée `.venv/`, installe le projet en mode éditable avec ses
dépendances de développement, et installe les hooks `pre-commit`.

## Vérifier le verrou de sécurité avant tout démarrage

```bash
make safety
```

Sortie attendue en développement :

```text
environment        : dev
demo_mode          : True
broker_environment : DEMO
trading_mode       : OBSERVE
status             : TRADING_ENABLED
broker writes      : False
```

Le code de retour vaut `1` si le statut est `TRADING_DISABLED`. Ce script est
le premier réflexe en cas d'incident : il explique en clair pourquoi le
système refuse de trader.

## Démarrer

Avec Docker :

```bash
make up          # postgres -> migrations -> control-api
make logs
make down
```

Sans Docker, avec un PostgreSQL local :

```bash
make migrate
.venv/bin/python -m uvicorn apps.control_api.main:app --reload
```

## Contrôler l'état du service

```bash
curl -s localhost:8000/           | jq   # identité + verrou démo
curl -s localhost:8000/health/live | jq  # liveness
curl -i localhost:8000/health/ready      # readiness (503 si la base est KO)
curl -s localhost:8000/metrics | grep hermes_
```

Toute requête accepte et renvoie un en-tête `X-Correlation-ID`, repris dans
les logs.

## Diagnostiquer

### `/health/ready` renvoie 503

Lire le champ `components` de la réponse : `state=DOWN` sur `postgresql` avec
un `detail` donnant le **type** d'erreur.

| `detail` | Cause probable |
|---|---|
| `ConnectionRefusedError` | PostgreSQL n'écoute pas sur l'hôte/port de `HERMES_DATABASE_URL` |
| `InvalidPasswordError` | identifiants erronés dans `HERMES_DATABASE_URL` |
| `InvalidCatalogNameError` | base inexistante (créer la base ou lancer `make up`) |
| `timeout apres 2.0s` | base saturée ou réseau dégradé |

Le message complet n'est jamais exposé : il contiendrait la DSN, mot de passe
inclus.

### Le service journalise `TRADING_DISABLED` au démarrage

Le champ `reasons` liste tous les contrôles en échec. Aucune action n'est
requise en développement tant qu'aucun broker n'est branché ; en démo, corriger
la configuration jusqu'à ce que `make safety` retourne `TRADING_ENABLED`.

## Technical Engine (phase 2)

Démonstration sans base de données (déterminisme inclus) :

```bash
.venv/bin/python scripts/technical_demo.py            # résumé par timeframe
.venv/bin/python scripts/technical_demo.py --json     # snapshot complet
```

Avec PostgreSQL (via `make up` ou une base locale migrée) :

```bash
.venv/bin/python scripts/ingest_market_data.py --pair EUR_USD --timeframe H1 --days 90
curl "localhost:8001/technical/EUR_USD/H1/snapshot" | jq
curl "localhost:8001/technical/EUR_USD/multi-timeframe" | jq '.timeframes | keys'
```

Le script d'ingestion est rejouable : une seconde exécution insère 0 ligne et
compte les conflits (idempotence portée par la base).

Codes de réponse du service :

| Code | Signification |
|---|---|
| 404 `NO_MARKET_DATA` | aucune bougie pour cette paire à cet `as_of` — ingérer d'abord |
| 422 | paire/timeframe invalide, `as_of` naïf, `count` hors [50, 2000] |
| 503 `DATABASE_UNAVAILABLE: <type>` | base injoignable ; voir le tableau de diagnostic ci-dessus |

`as_of` accepte l'ISO 8601 timezone-aware ; en query string utiliser le
suffixe `Z` (un `+00:00` serait décodé comme une espace).

## Zone Engine (phase 3)

Validation visuelle (PLAN §43) — rendu de debug, sans base :

```bash
.venv/bin/python scripts/zones_chart.py --timeframe H4 --out zones.html
```

Ouvrir `zones.html` : bougies + rectangles de zones colorés par statut
(vert = ACTIVE, violet = FLIPPED, jaune = CANDIDATE, rouge = BROKEN,
gris = EXPIRED), plus le tableau des scores et origines.

Avec PostgreSQL :

```bash
.venv/bin/python scripts/refresh_zones.py --pair EUR_USD    # recalcul + persistance
curl "localhost:8002/zones/EUR_USD" | jq '.timeframes | keys'
curl "localhost:8002/zones/EUR_USD/H4" | jq '.zones[0]'
curl -X POST localhost:8002/zones/EUR_USD/obstacles   -H 'content-type: application/json'   -d '{"direction":"LONG","entry":"1.0800","target":"1.0900","stop":"1.0750"}' | jq
```

La réponse d'obstacles contient `nearest`, `strongest`, `suggested_target`
(l'objectif géométrique avant le premier obstacle) et, si un stop est fourni,
`original_rr` / `suggested_rr`. **Aucune décision** n'en sort : l'arbitrage
réduire le TP / attendre / renoncer appartient à Hermes.

`refresh_zones.py` est rejouable : l'écriture est un upsert sur `zone_id`.

## Risk Engine (phase 4)

Démonstration sans base — rejoue les journées types du document de risk :

```bash
.venv/bin/python scripts/risk_demo.py
```

Avec PostgreSQL (payload minimal) :

```bash
curl -X POST localhost:8003/risk/evaluate -H 'content-type: application/json' -d '{
  "proposal": {
    "pair": "EUR_USD", "direction": "LONG",
    "entry": "1.0820", "stop": "1.0770", "target": "1.0920",
    "quality_score": 95,
    "strategy_versions": {"fundamental": "1.0.0", "technical": "1.0.0", "risk": "1.0.0"}
  },
  "instrument": {
    "pair": "EUR_USD", "pip_size": "0.0001",
    "quote_to_account_rate": "1", "account_currency": "EUR"
  }
}' | jq '{approved, risk_pct, reason, failed_rules}'

curl localhost:8003/risk/budget | jq
curl localhost:8003/risk/slots | jq
```

Kill switch (l'engagement est immédiat ; la levée exige la confirmation) :

```bash
curl -X POST localhost:8003/risk/kill-switch -H 'content-type: application/json' -d '{"engage": true, "reason": "incident manuel"}'
curl -X POST localhost:8003/risk/kill-switch -H 'content-type: application/json' -d '{"engage": false, "reason": "systeme valide", "confirm_release": "RELEASE_KILL_SWITCH"}'
```

Un refus liste toujours `reason` (motif principal, ordre de priorité sheet
§39), `rejected_codes` (tous les échecs) et `failed_rules` (IDs RISK-xxx de
`docs/architecture/business-rules-matrix.md`). Chaque évaluation — acceptée
ou refusée — est persistée dans `risk_evaluations`.

## Execution Gateway (phase 5)

Chaîne complète sans base de données (Risk → jeton → Gateway → MockBroker) :

```bash
.venv/bin/python scripts/execution_demo.py
```

Le script vérifie le critère de sortie de la phase et quatre garde-fous :
rejeu sans second ordre, jeton à usage unique, jeton falsifié refusé,
réconciliation d'un écart.

### Clé de signature — obligatoire

```bash
# Générer une clé et la placer dans .env (jamais dans le dépôt)
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Sans `HERMES_EXECUTION_SIGNING_KEY`, le service démarre, journalise
`CRITICAL` et refuse toute exécution avec `SIGNING_KEY_MISSING` — c'est
volontaire : une clé par défaut permettrait de forger une approbation.

### Endpoints

```bash
curl -X POST localhost:8004/execution/reconcile | jq
curl localhost:8004/execution/positions | jq
```

Un refus d'exécution est un **résultat**, pas une erreur HTTP : la réponse
est un 200 portant `outcome`, `reason`, `rejected_codes` et `failed_rules`
(IDs `EXEC-xxx`). Seule une dépendance indisponible produit un 503.

### Modes opérationnels

L'écriture broker n'est possible qu'en `DEMO_MANUAL_APPROVAL` (avec
`human_approved: true` dans la requête) ou `DEMO_AUTONOMOUS`. En `OBSERVE` et
`SHADOW`, toute exécution est refusée avec `WRITES_NOT_ALLOWED`.

## Serveurs MCP (phase 6)

Matrice de permissions et garde-fous, sans base de données :

```bash
.venv/bin/python scripts/mcp_demo.py
```

Le script affiche qui voit quoi, puis rejoue les trois tests du PLAN §74
(*Technical Agent cannot place order*, *Fundamental Agent cannot close
position*, *Hermes cannot call raw broker write*) et trois garde-fous
supplémentaires.

### Catalogue versionné

```bash
python scripts/export_mcp_catalogue.py          # regénère schemas/mcp-tools.json
python scripts/export_mcp_catalogue.py --check  # utilisé par la CI
```

`schemas/mcp-tools.json` contient les 52 outils, leurs schémas JSON **et la
matrice de permissions**. Toute modification d'un droit d'accès apparaît donc
en diff dans la revue, et la CI échoue si le fichier n'a pas été régénéré.

### Appeler un outil

Il n'y a **pas encore de transport** : les serveurs s'appellent en processus.

```python
from mcp.common import Role, tools_call
from mcp.market_data import build_market_data_server

server = build_market_data_server(candle_repository)
result = await tools_call(server, "get_quote", {"pair": "EUR_USD"}, role=Role.HERMES)
```

Un refus est un **résultat** (`isError: true` + code stable), jamais une
exception traversant le transport. Codes usuels : `PERMISSION_DENIED`,
`SOURCE_UNAVAILABLE`, `INVALID_ARGUMENTS`, `DEPENDENCY_UNAVAILABLE`.

### Ce qui refuse volontairement

`SOURCE_UNAVAILABLE` n'est pas une panne : c'est l'état réel du système.
Les neuf outils macro, `get_spread` et `get_fills` n'ont aucune source. Ils
échouent bruyamment plutôt que de rendre une valeur plausible, qu'un LLM ne
saurait distinguer d'une donnée réelle.

## Traçabilité des règles métier (phase 0)

Les six documents métier sont inventoriés avec leur SHA256 dans
`docs/architecture/source-documents.md`. La CI vérifie qu'ils n'ont pas
changé :

```bash
python scripts/check_source_documents.py            # vérifie
python scripts/check_source_documents.py --update   # après un changement assumé
```

Si un document métier est modifié, la CI échoue **volontairement**. La
procédure est : relire la matrice des règles pour vérifier que l'extraction
reste exacte, corriger si besoin, puis regénérer les empreintes.

Les 146 règles portent des IDs stables (`FUND-`, `TECH-`, `RISK-`, `EXEC-`,
`SYSTEM-`) dans `docs/architecture/business-rules-matrix.md`. Trois domaines
ont un registre exécutable :

| Domaine | Registre |
|---|---|
| `RISK-xxx` | `engines/risk/rules.py` |
| `EXEC-xxx` | `gateways/execution/rules.py` |
| `TECH-xxx` | `engines/technical/rules.py` |

`tests/unit/test_business_rules_matrix.py` vérifie la synchronisation dans les
deux sens, l'unicité des IDs, l'absence de trou dans la numérotation et la
présence d'une source pour chaque règle.

## Orchestrateur et agents (phases 7-8)

Scénario complet (PLAN §80) sans LLM ni base de données — toute la mécanique
déterministe est réelle, les réponses LLM sont scriptées :

```bash
.venv/bin/python scripts/hermes_demo.py
```

### Servir un outil MCP sur stdio

```bash
python scripts/serve_mcp.py --server market-data --role HERMES
```

Un processus = un serveur = un rôle. Les configurations par rôle
(`hermes/config/mcp/<ROLE>.json`) sont générées :

```bash
python scripts/export_hermes_config.py          # regénère
python scripts/export_hermes_config.py --check  # CI
```

### Invoquer Hermes pour de vrai (P7-001, à faire en OBSERVE d'abord)

La commande exacte est construite par
`infrastructure/hermes/invoker.py::build_headless_command` — elle vaut la
documentation :

```bash
claude -p "<dossier JSON>" \
  --output-format json \
  --json-schema "$(python -c 'import json; from domain.models import HermesDecision; print(json.dumps(HermesDecision.model_json_schema()))')" \
  --append-system-prompt "$(cat hermes/SOUL.md)" \
  --mcp-config hermes/config/mcp/HERMES.json --strict-mcp-config \
  --tools "" --model opus --max-budget-usd 3.0
```

`--tools ""` est volontaire : ni Bash ni Edit — les capacités viennent
exclusivement des serveurs MCP du rôle.

### Modèles et budgets

`hermes/config/models.json` : un profil par rôle (modèle, repli, effort,
budget par invocation, timeout, persistance de session). Hermes garde sa
session entre deux réveils ; les analystes sont éphémères.

## Migrations

```bash
make migrate                      # applique jusqu'à head
make migration m="ajout table x"  # génère une révision (base accessible requise)
make downgrade                    # revient d'une révision
```

Relire le SQL sans toucher à la base :

```bash
.venv/bin/python -m alembic upgrade head --sql
```

## Avant de committer

```bash
make ci      # lint + typecheck + contrats JSON + tests
```

Après toute modification de `domain/models/`, régénérer les contrats :

```bash
make schemas
```

Le hook `pre-commit` et la CI refusent des schémas désynchronisés.
