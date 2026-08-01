# hermes-forex

Système de trading Forex autonome, orchestré par **Hermes**, destiné à
fonctionner pendant des semaines sur un **compte démo** hébergé sur VPS.

> Les spécialistes analysent, **Hermes décide**, le **Risk Engine protège**,
> le **Gateway exécute**, le **Watcher surveille**, le **Post-Trade Engine**
> transforme chaque expérience en connaissance exploitable.

**État actuel : phases 0 à 15 terminées — l'implémentation logicielle est
complète.** La chaîne entière existe : watcher → événements → routage → cycle
d'analyse → Hermes → persistance → Risk Engine → jeton signé → Gateway →
broker, puis post-trade, base d'expérience et cycle de leçons, sous
supervision, avec une séquence de démarrage qui vérifie l'état avant
d'autoriser quoi que ce soit. 1174 tests, `make ci` vert.

**Le système démarre en `TRADING_DISABLED`, et c'est correct.** Trois
dépendances externes manquent, et aucune n'est du code à écrire : le
connecteur démo Capital.com (une clé API démo est requise), la première
invocation réelle du binaire Claude Code, et une source de données macro.
Aucune n'est comblée par un substitut — pas de broker simulé en exploitation,
pas de chiffre macro inventé. Une source absente répond `SOURCE_UNAVAILABLE`
ou `SKIPPED`, jamais une valeur plausible.

Voir `docs/architecture/current-state.md` pour le détail, et
`docs/runbooks/vps-operations.md` pour l'exploitation.

---

## Documents de référence

Les documents de `docs/` sont la **source de vérité métier**. Le code ne
réinvente jamais une règle : il l'applique.

| Document | Rôle |
|---|---|
| `docs/strategie/strategie_fondamentale_forex_hermes.md` | stratégie fondamentale |
| `docs/strategie/strategie_analyse_technique_forex_hermes.md` | stratégie technique |
| `docs/strategie/sheet.md` | risk & money management |
| `docs/implementation/HERMES_FOREX_MASTER_IMPLEMENTATION_SPEC.md` | architecture cible |
| `docs/implementation/HERMES_FOREX_PLAN_IMPLEMENTATION_DETAILLE.md` | plan d'implémentation |
| `docs/implementation/HERMES_FOREX_FONCTIONNEMENT_COMPLET.md` | fonctionnement opérationnel |

Ordre de résolution des conflits :

```text
règles de sécurité
> documents métier validés
> MASTER_IMPLEMENTATION_SPEC
> PLAN_IMPLEMENTATION_DETAILLE
> choix d'implémentation local
```

---

## Démarrage rapide

### Avec Docker (recommandé)

```bash
cp .env.example .env       # adapter si besoin
make up                    # postgres + migrations + control-api
curl http://localhost:8000/health/ready
make down
```

### En local, sans Docker

```bash
make setup                 # venv + dépendances + hooks pre-commit
cp .env.example .env
make migrate               # nécessite un PostgreSQL accessible
.venv/bin/python -m uvicorn apps.control_api.main:app --reload
```

Sous Windows sans `make`, utiliser le script équivalent :

```powershell
.\scripts\make.ps1 setup
.\scripts\make.ps1 ci
```

### Commandes

| Commande | Effet |
|---|---|
| `make setup` | environnement virtuel, dépendances, hooks |
| `make test` | suite de tests complète |
| `make lint` | ruff (style + formatage) |
| `make typecheck` | mypy strict |
| `make ci` | lint + typecheck + contrats + tests |
| `make migrate` | applique les migrations |
| `make migration m="..."` | crée une migration |
| `make schemas` | régénère `schemas/*.json` |
| `make safety` | affiche le verrou de sécurité démo |
| `make up` / `make down` | démarre / arrête la stack Docker |

Services exposés par `make up` : `control-api` (8000), `technical-engine`
(8001), `zone-engine` (8002), `risk-engine` (8003), `execution-gateway`
(8004).

Services de fond (processus autonomes, pas des services HTTP) :

```bash
python -m apps.bootstrap        # séquence de vérification seule
python -m apps.watcher          # surveillance 24/7
python -m apps.scheduler        # tâches périodiques
python -m apps.event_worker     # consommation de l'outbox
```

Lancer un seul test :

```bash
.venv/bin/python -m pytest tests/unit/test_settings_safety.py::test_defaults_are_demo
```

### Exploitation VPS

```bash
docker compose -f deploy/docker/docker-compose.prod.yml --project-directory . up -d
```

Procédure complète (secrets, systemd, sauvegardes chiffrées, horloge,
incidents) : `docs/runbooks/vps-operations.md`.

---

## Sécurité : le verrou démo

Le système est verrouillé sur un compte démo (MASTER §1.5). `demo_mode` vaut
`true` par défaut et le passage au réel exige **plusieurs contrôles explicites
simultanés** — aucune variable unique ne peut l'activer. Tant qu'une procédure
de passage au réel n'a pas été implémentée et validée, toute configuration
`broker_environment=LIVE` produit `TRADING_DISABLED`.

```bash
make safety     # affiche l'état du verrou et les motifs de refus
```

Les modes opérationnels progressent dans cet ordre, sans saut d'étape :

```text
OBSERVE → SHADOW → DEMO_MANUAL_APPROVAL → DEMO_AUTONOMOUS → (LIVE, non activé)
```

---

## Structure

```text
domain/          contrats, vocabulaire et règles métier (sans infrastructure)
infrastructure/  configuration, base de données, logs, métriques, dépôts
apps/            services et processus déployables + bootstrap et runtime
engines/         moteurs déterministes (technical, zones, risk, portfolio,
                 post-trade, experience, learning)
gateways/        Execution Gateway — seul composant autorisé à écrire au broker
mcp/             serveurs MCP par domaine (moindre privilège)
agents/          agents analystes (aucun pouvoir d'exécution)
schemas/         contrats JSON versionnés, générés depuis domain/models
db/migrations/   migrations Alembic (0001 à 0009)
tests/           unit, integration, simulation (chaos), regression
deploy/          Docker, systemd, sauvegardes, logrotate, secrets
```

---

## Invariants du système

1. Hermes est le **seul** décideur métier ; les agents sont des analystes.
2. Le Risk Engine possède un **veto absolu**, sans aucune voie de contournement.
3. Aucun LLM dans les chemins déterministes (watcher, risk, indicateurs, sizing).
4. Seul l'Execution Gateway écrit chez le broker, sur présentation d'un jeton
   d'approbation valide et non expiré.
5. Toute décision est persistée **avant** action.
6. Toute action critique est idempotente.
7. Aucune stratégie ne se modifie d'elle-même.
8. Données point-in-time : aucun look-ahead.
9. Tout est horodaté en **UTC** ; les calculs monétaires utilisent `Decimal`.
10. Aucun secret dans le dépôt, les logs, les prompts ou les images Docker.
