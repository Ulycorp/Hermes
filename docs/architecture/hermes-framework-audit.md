# Audit du framework Hermes

> Livrable de la phase 0, étape 0.3 (PLAN §8, MASTER §35).
> Règle qui gouverne ce document : **« ne jamais coder contre une API
> supposée »**. Chaque verdict ci-dessous s'appuie sur une sortie réellement
> observée sur la machine, pas sur une documentation ni sur une mémoire.

---

## 1. Version auditée

| | |
|---|---|
| Produit | **Claude Code** |
| Version | **2.1.220** (`claude --version`) |
| Plateforme d'audit | Windows 11, PowerShell |
| Date de l'audit | 2026-07-31 |
| Répertoire de configuration | `%USERPROFILE%\.claude\` |
| Authentification | `.credentials.json` présent (OAuth) ; `claude setup-token` disponible pour un jeton longue durée |
| Plugins installés | `dev-workflows@0.10.8`, `dev-workflows-frontend@0.10.8`, `metronome@0.1.3`, `frontend-design` |

« Hermes » n'est donc pas un framework à part : **c'est Claude Code**. Les
documents métier emploient un nom générique ; l'implémentation doit viser
cette CLI et ses primitives réelles.

> **Cet audit vaut pour la 2.1.220 sur Windows.** La cible de production est
> un VPS Linux (phase 15) : l'audit devra être rejoué là-bas avant le
> burn-in, notamment pour l'authentification headless et le scheduler.

---

## 2. Verdict par primitive

Les quinze primitives listées par PLAN §8, avec la preuve retenue.

| Primitive | Verdict | Preuve observée |
|---|---|---|
| installation | `SUPPORTED` | `claude --version` → 2.1.220 ; sous-commande `claude install [stable\|latest\|version]` |
| CLI | `SUPPORTED` | surface complète relevée : `agents`, `auth`, `doctor`, `mcp`, `plugin`, `project`, `setup-token`, `update` |
| mode headless | `SUPPORTED` | `-p/--print`, `--output-format text\|json\|stream-json`, `--input-format stream-json`, `--json-schema`, `--max-budget-usd`, `--no-session-persistence` |
| serveur / API | `PARTIAL` | `claude mcp serve` expose Claude Code **comme serveur MCP**, mais il n'existe aucune API HTTP pour *piloter* Hermes. Le pilotage reste par processus (`-p`). |
| profiles | `CUSTOM_REQUIRED` | aucune primitive nommée « profile ». Équivalent à assembler : `--settings`, `--setting-sources`, `--agents`, `--system-prompt`, `CLAUDE.md` |
| SOUL | `CUSTOM_REQUIRED` | aucune primitive nommée « SOUL ». Injection via `--system-prompt` / `--append-system-prompt` ou `CLAUDE.md` |
| skills | `SUPPORTED` | `--disable-slash-commands` documenté « Disable all skills » ; les plugins installés exposent un répertoire `skills/` ; résolution `/nom-du-skill` |
| MCP | `SUPPORTED` | `claude mcp add --transport http\|sse\|stdio`, `add-json`, `list`, `get`, `login`, `remove` ; `--mcp-config`, `--strict-mcp-config` |
| delegation / subagents | `SUPPORTED` | `--agents <json>`, `--agent <nom>`, `claude agents` (agents d'arrière-plan), `--bg` |
| sessions | `SUPPORTED` | `--resume`, `--continue`, `--session-id <uuid>`, `--fork-session`, `--name` ; persistance observée sous `~/.claude/projects/<slug>/*.jsonl` |
| memory | `PARTIAL` | découverte automatique de `CLAUDE.md` (`--bare` la désactive) et répertoire `memory/` observé sous `~/.claude/projects/<slug>/`. Stockage **fichier**, non requêtable : insuffisant pour le Lessons Store (MASTER §18) |
| cron / scheduler | `NOT_SUPPORTED` | **aucune sous-commande de planification** dans la CLI. Rien ne permet de réveiller Hermes depuis l'extérieur d'une session |
| hooks / events | `SUPPORTED` | clé `hooks` des settings ; `--include-hook-events` ; `--bare` documenté « skip hooks » |
| permissions / outils | `SUPPORTED` | clé `permissions` **présente** dans `~/.claude/settings.json` ; `--allowedTools`, `--disallowedTools`, `--tools`, `--permission-mode` |
| configuration modèle | `SUPPORTED` | `--model`, `--fallback-model`, `--effort <low..max>`, `--betas`, `--max-budget-usd` |

---

## 3. Les trois conséquences qui changent l'implémentation

### 3.1. Le scheduler doit être externe — le plan avait raison

`cron / scheduler` est **`NOT_SUPPORTED`** : la CLI n'offre aucun moyen de
déclencher une session depuis l'extérieur. Or l'invariant 6 exige une
autonomie événementielle 24/7, et le Watcher (phase 9) doit tourner en
permanence.

Conséquence : `apps/watcher/` et `apps/scheduler/` sont des **services
Python autonomes** — ils ne délèguent rien à une primitive du framework — et
c'est `deploy/systemd/` (déjà prévu par PLAN §3) qui garantit leur
redémarrage. Hermes est réveillé par ces services via `claude -p`, jamais
l'inverse.

C'est aussi une garantie de sécurité : le Watcher et le Risk Engine restent
sans LLM (invariant 3) parce qu'ils ne sont pas *dans* Hermes.

### 3.2. Les permissions MCP par rôle sont réalisables

`--mcp-config <fichiers>` combiné à `--strict-mcp-config` (« only use MCP
servers from --mcp-config, ignoring all other MCP configurations ») permet de
lancer chaque agent avec **exactement** les serveurs dont il a le droit.

La matrice de la phase 6 (`schemas/mcp-tools.json`) devient donc applicable
en deux couches indépendantes :

```text
couche 1 : le processus ne voit que ses serveurs   (--mcp-config + --strict-mcp-config)
couche 2 : le serveur refuse l'outil au rôle       (ToolSpec.allowed_roles)
```

Une erreur de configuration dans l'une est rattrapée par l'autre. Ceci
débloque P6-006 : le transport existe, il est `stdio` ou `http`.

`--allowedTools` / `--disallowedTools` ajoutent une troisième couche sur les
outils **intégrés** (Bash, Edit…), qu'un agent analyste ne doit pas avoir.

### 3.3. Le schéma de décision peut être imposé au niveau du processus

`--json-schema <schema>` valide la sortie structurée. `HermesDecision`
(PLAN §78) peut donc être **imposé par la CLI**, pas seulement demandé dans
un prompt. Combiné à `--output-format json`, la frontière entre Hermes et le
reste du système redevient un contrat vérifiable.

C'est la réponse concrète à PLAN §151 (« gestion des erreurs LLM ») : une
sortie non conforme est rejetée par l'outil, pas interprétée au jugé.

---

## 4. Ce qui doit être construit par le projet

| Besoin des documents | Primitive disponible | À construire |
|---|---|---|
| Profil « Trading » (MASTER §42) | aucune | fichier de settings + `--agents` + `CLAUDE.md`, assemblés dans `hermes/config/` — **fait en phase 7** |
| SOUL (MASTER §21) | aucune | `hermes/SOUL.md` injecté par `--append-system-prompt` (le contenu, pas un chemin : aucun drapeau `-file` n'existe en 2.1.220) — **fait en phase 7** |
| Scheduler 24/7 (MASTER §15) | aucune | `apps/scheduler/` + unité systemd |
| Watcher 24/7 (MASTER §13) | aucune | `apps/watcher/` + unité systemd |
| Event Bus (MASTER §14) | aucune | outbox PostgreSQL + worker (PLAN §2 : éviter Kafka) |
| Lessons Store requêtable (MASTER §18) | mémoire fichier seulement | tables PostgreSQL + retrieval (phases 12-13) |
| Kill switch indépendant d'Hermes (invariant 11) | aucune | déjà implémenté dans le Risk Engine (phase 4) — **ne doit jamais dépendre du framework** |

Aucun de ces éléments n'est un manque du framework : ce sont des composants
métier, et les faire porter par une primitive d'agent violerait les
invariants 3 et 11.

---

## 5. Risques identifiés

| Risque | Gravité | Mitigation |
|---|---|---|
| **Mise à jour automatique** : `autoUpdatesChannel` est présent dans les settings ; une version peut changer le comportement sous un système en cours de burn-in | haute | figer la version sur le VPS et désactiver l'auto-update avant la phase 16 ; rejouer cet audit à chaque montée de version. Backlog **P0-009** |
| `--dangerously-skip-permissions` / `--allow-dangerously-skip-permissions` contourne tous les contrôles | haute | interdiction absolue dans le déploiement ; à vérifier dans les unités systemd. Le verrou démo et le jeton d'approbation restent en aval, donc un contournement ne suffit pas à passer un ordre |
| Authentification OAuth non adaptée à un VPS headless | moyenne | `claude setup-token` produit un jeton longue durée ; à valider en phase 15 |
| Non-déterminisme du LLM | moyenne | déjà traité par l'architecture : aucun calcul métier dans Hermes (invariant 3), `--json-schema` en sortie, Risk Engine en veto |
| Coût non borné | moyenne | `--max-budget-usd` (uniquement avec `--print`), cohérent avec PLAN §153 |
| Audit réalisé sur Windows, production sur Linux | moyenne | rejouer l'audit sur le VPS avant le burn-in (phase 15) |
| Dépendance à des plugins tiers installés sur la machine | basse | `--safe-mode` et `--bare` permettent un démarrage sans personnalisation ; la production doit lister explicitement ce qu'elle charge |

---

## 6. Conclusion

Les primitives nécessaires aux phases 6 à 8 existent réellement :
**MCP, sous-agents, sessions, hooks, permissions, headless, schéma de sortie
et configuration de modèle sont tous `SUPPORTED`**.

Les trois manques — profils, SOUL, scheduler — sont soit du sucre syntaxique
que le projet assemble lui-même, soit, pour le scheduler, un composant qui
**devait de toute façon vivre hors d'Hermes** pour respecter les invariants.

Aucune API supposée n'a été utilisée dans les phases 1 à 6 : la seule
dépendance au framework introduite jusqu'ici est la forme du protocole MCP,
isolée dans `mcp/common/protocol.py`, et cet audit confirme qu'elle est
correcte.
