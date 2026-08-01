# Rapport de fin de phase 7 — Orchestrateur Hermes + Skills

> Format imposé par PLAN §141.
> Date : 2026-08-01.

---

## 1. Fichiers créés / modifiés

### Profil Hermes (`hermes/`) — PLAN §75
- **`SOUL.md`** — les invariants comportementaux de MASTER §21, en pointant
  vers les règles versionnées (`SYSTEM-`, `TECH-`, `FUND-xxx`) plutôt qu'en
  les recopiant. Injecté par `--append-system-prompt`.
- **`skills/`** — les **douze skills** de MASTER §7, chacun avec les huit
  rubriques de PLAN §77 (objet, entrées, procédure, outils, sortie,
  conditions d'arrêt, actions interdites, version de stratégie). Aucun ne
  duplique un document métier : ils citent des IDs de règles, et un test
  vérifie que chaque ID cité existe.
- **`config/models.json`** — gouvernance des modèles (FONCTIONNEMENT §45) :
  un profil par rôle, budget par invocation (`--max-budget-usd`, PLAN §153),
  modèle de repli (PLAN §152), persistance de session pour Hermes seul.
- **`config/mcp/<ROLE>.json`** — six configurations `--mcp-config`
  **générées** depuis le catalogue de la phase 6
  (`scripts/export_hermes_config.py`, vérifiées en CI). Ni le Watcher ni le
  Gateway n'en ont : ce sont des services sans LLM (invariant 3).
- **`prompts/wake.md`** — gabarit de réveil (FONCTIONNEMENT §13).

### Invocation headless — `infrastructure/hermes/invoker.py` (ADR 004)
- `build_headless_command()` — fonction **pure** construisant la commande
  `claude -p` exacte : `--output-format json`, `--json-schema` (le contrat
  `HermesDecision` imposé par la CLI), `--append-system-prompt` (SOUL),
  `--mcp-config` + `--strict-mcp-config`, `--tools ""` (aucun outil intégré,
  MASTER §22), `--model/--fallback-model/--effort/--max-budget-usd`,
  sessions (`--session-id`/`--resume`). Chaque drapeau vérifié dans l'audit.
- `ClaudeCodeInvoker` (sous-processus, mince) et `ScriptedInvoker` (tests).

### Pipeline de décision — `apps/orchestrator/pipeline.py` (PLAN §79)
La séquence figée : validation → **persistance** → contrôles → Risk →
Gateway. `execution_request_id` est **dérivé du `decision_id`** (UUID5) :
rejouer une décision après une panne retombe sur la même requête, que le
Gateway dédoublonne — l'idempotence traverse la chaîne entière.

### Transport MCP stdio — `mcp/common/stdio.py` (ferme **P6-006**)
JSON-RPC 2.0 délimité par lignes : `initialize`, `tools/list`, `tools/call`,
`ping`, notifications. Un processus = un serveur = un rôle
(`scripts/serve_mcp.py --server X --role Y`) : le client ne négocie pas son
rôle, et le serveur applique en plus ses propres permissions — deux couches.
Le processus MCP `risk` **ne reçoit pas la clé de signature** : il peut
évaluer, jamais émettre un jeton exécutable.

### Persistance — migration `0006_hermes`
Tables `decisions` (PK = `decision_id`, payload JSONB d'audit, `outcome`
renseigné après traitement), `setups`, `watch_conditions`. Dépôts Postgres et
mémoire dans `infrastructure/hermes/repository.py`.

### Domaine
`HermesDecision` complété conformément aux documents : `summary` (PLAN §78 —
le texte explicatif est un champ du JSON), `quality_score` (technique §21),
`position_id` (MODIFY/CLOSE), `watch_conditions` (SYSTEM-013 : WAIT crée des
conditions de surveillance).

---

## 2. Architecture réalisée

```text
scheduler/watcher (phase 9)          Claude Code (headless)
        |                                  ^
        v                                  | claude -p --json-schema --strict-mcp-config
  AnalysisCycle ── agents ────────────────>+
        |                                  |
        v         decision JSON validée    v
  DecisionPipeline <───────────────── HermesDecision
        |  1. persist (PK = decision_id)
        |  2. Risk Engine (veto)
        |  3. Execution Gateway -> MockBroker
```

## 3. Migrations

`0006_hermes` (revises `0005_execution`), réversible. DDL vérifié hors ligne.

## 4-5. Tests (854 au total ; 115 nouveaux avec la phase 8)

**Critère de sortie (MASTER §42)** — *« Hermes est le seul composant
produisant la décision métier finale »* : sans réponse d'Hermes, il n'existe
aucune décision nulle part (testé) ; une sortie hors schéma est un échec
(`SCHEMA_MISMATCH`), jamais interprétée (PLAN §78) ; le pipeline refuse, il
ne fabrique jamais un WAIT de substitution.

**Séquence §79** : un TRADE refusé par le Risk laisse sa décision persistée
avec l'issue `RISK_REJECTED` ; rien n'atteint le broker sans approbation ;
le jeton n'apparaît jamais dans le résultat rendu.

**Idempotence** : re-soumettre la même décision → `DUPLICATE`, un seul ordre
en base ; `execution_request_id` déterministe.

**Scénario complet du PLAN §80** (`scripts/hermes_demo.py`, aussi en test) :

```
acte1 WATCHING (1 watch), acte2 EXECUTED (revue=oui, ordre FILLED)
```

**Transport stdio** : handshake, filtrage par rôle (le Gateway voit 0 outil
market-data), refus d'outil = résultat `isError` et non erreur protocole,
méthode inconnue = -32601, JSON invalide = -32700.

**Commande headless** : `--strict-mcp-config` toujours présent avec
`--mcp-config`, `--tools ""` toujours, schéma embarqué = contrat exact.

**Actifs** : SOUL porte chaque invariant de MASTER §21 ; les 12 skills ont
leurs 8 rubriques et ne citent que des règles existantes ; les configs MCP
par rôle restent ⊆ de la visibilité du catalogue ; Hermes seul garde sa
session.

## 6. Commandes

```bash
python scripts/hermes_demo.py     # scenario §80 + 2 garde-fous
make hermes                       # idem
make schemas                      # contrats + catalogue + configs par role
python scripts/serve_mcp.py --server market-data --role HERMES   # serveur stdio
```

## 7. Configuration nécessaire

Aucune nouvelle variable d'environnement. `hermes/config/models.json` fixe
modèles, budgets et timeouts — valeurs par défaut à ajuster à l'usage.

## 8. Limitations

1. **`ClaudeCodeInvoker` n'a jamais rencontré le binaire réel** : la commande
   est vérifiée contre l'audit, le parsing accepte les enveloppes plausibles,
   mais la première invocation réelle se fera en conditions contrôlées
   (P7-001). Rien d'autre dans le système n'en dépend : tout est testé via
   `ScriptedInvoker`.
2. **Personne n'appelle encore le cycle en production** : le Scheduler et le
   Watcher (phase 9) sont les déclencheurs prévus. Le cycle est une
   bibliothèque prête, exercée par tests et démo.
3. La reprise d'une décision persistée sans issue (panne entre persistance et
   traitement) n'est pas encore automatisée (PLAN §155) — P7-002.
4. Budgets par jour et par cycle (PLAN §153) : seuls les budgets **par
   invocation** existent — P7-003.

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Hermes produit du texte libre | `--json-schema` côté CLI + validation Pydantic ; échec explicite, jamais interprété |
| Une décision agit avant d'être persistée | ordre du pipeline figé et testé ; PK = decision_id |
| Un TRADE fondé sur une analyse en échec | drapeau `analysis_complete` → refus déterministe `ANALYSIS_INCOMPLETE` |
| Le jeton d'approbation fuit vers un LLM | retiré des résultats du pipeline ; le serveur MCP risk n'a pas la clé |
| Un agent voit plus que son rôle | configs générées ⊆ catalogue + `--strict-mcp-config` + permissions serveur |
| Un shell chez un agent | `--tools ""` dans chaque commande, testé |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Profil Trading : SOUL, skills, MCP config, model config, sessions (§75) | fait |
| SOUL avec les invariants (§76, MASTER §21) | fait, testé |
| Skills complets (§77, MASTER §7 : 12 skills) | fait, testés |
| Schéma de décision strict (§78) | fait — imposé par la CLI et revalidé |
| Persistance avant action (§79) | fait, testé |
| Scénario §80 (WAIT → wake → TRADE → risk → fill) | **vérifié** |
| **Hermes seul producteur de la décision finale (MASTER §42)** | **vérifié** |

## 11. Phase suivante

Phase 9 — Watcher + Event Bus : brancher les déclencheurs réels sur le cycle
(la table `events` et les `watch_conditions` existent déjà). Voir aussi le
rapport de phase 8 pour la partie agents.
