# ADR 004 — Intégration d'Hermes : Claude Code en mode headless

- **Statut** : accepté — applicable à partir de la phase 7
- **Date** : 2026-07-31 (phase 0, après `hermes-framework-audit.md`)
- **Source** : MASTER §42, PLAN §8, §75-82

## Contexte

Les documents parlent d'« Hermes » sans nommer de produit. L'audit de la
phase 0 a établi que le runtime réellement installé est **Claude Code
2.1.220**, et a qualifié ses quinze primitives
(`docs/architecture/hermes-framework-audit.md`).

Trois besoins doivent être satisfaits sans supposer aucune API :

1. réveiller Hermes depuis l'extérieur, de façon non interactive ;
2. donner à chaque agent **exactement** les outils auxquels il a droit ;
3. obtenir une décision conforme à un schéma, pas du texte libre.

## Décision

**Hermes est invoqué en mode headless par processus** : `claude -p` avec
`--output-format json`. Le système appelle Hermes ; Hermes ne tourne jamais en
boucle.

Trois mécanismes vérifiés sont retenus :

| Besoin | Mécanisme | Verdict d'audit |
|---|---|---|
| Réveil externe | `claude -p` déclenché par `apps/scheduler/` et `apps/watcher/` | headless `SUPPORTED` |
| Outils par rôle | `--mcp-config <fichier>` + `--strict-mcp-config` | MCP `SUPPORTED` |
| Contrat de décision | `--json-schema` sur `HermesDecision` | `SUPPORTED` |

Les permissions deviennent **deux couches indépendantes** :

```text
couche 1 : le processus ne voit que ses serveurs   (--mcp-config + --strict-mcp-config)
couche 2 : le serveur refuse l'outil au rôle       (ToolSpec.allowed_roles, phase 6)
```

Une erreur de configuration dans l'une est rattrapée par l'autre.
`--allowedTools` / `--disallowedTools` ajoutent une troisième couche sur les
outils intégrés (Bash, Edit…), qu'aucun agent analyste ne doit posséder.

**Le scheduler n'utilise aucune primitive du framework.** L'audit a établi
que `cron / scheduler` est `NOT_SUPPORTED` : `apps/scheduler/` et
`apps/watcher/` sont des services Python autonomes, redémarrés par systemd.
Ce n'est pas un contournement — c'est ce qu'exigent les invariants 3 et 11 :
le Watcher et le kill switch doivent rester sans LLM et indépendants
d'Hermes.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| Session Hermes longue durée, en boucle | viole l'invariant 6 (autonomie événementielle) ; coûteux ; l'état dériverait |
| Piloter Hermes par une API HTTP | n'existe pas : l'audit classe « serveur / API » en `PARTIAL` (`claude mcp serve` expose Claude Code *comme* serveur MCP, il ne le pilote pas) |
| Faire porter la planification par une primitive d'agent | `NOT_SUPPORTED`, et mettrait la survie du watcher 24/7 sous la dépendance du framework |
| Un seul profil pour tous les agents | supprimerait le moindre privilège obtenu en phase 6 |

## Conséquences

- `hermes/config/` contiendra un fichier de configuration MCP **par rôle**,
  dérivé de `schemas/mcp-tools.json`.
- `hermes/SOUL.md` est injecté explicitement (`--append-system-prompt`) : ce
  n'est pas une primitive native, le fichier ne se charge pas tout seul.
- Le coût est borné par `--max-budget-usd` (PLAN §153).
- **La version doit être figée sur le VPS** : `autoUpdatesChannel` pourrait
  changer le comportement pendant un burn-in (P0-009).
- `--dangerously-skip-permissions` est interdit en déploiement.
- L'audit devra être rejoué sur le VPS Linux avant la phase 16.
