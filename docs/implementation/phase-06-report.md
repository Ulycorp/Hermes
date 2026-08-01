# Rapport de fin de phase 6 — MCP

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés / modifiés

### Noyau (`mcp/common/`)
- `permissions.py` — `Role` (8 identités d'appelant), `AccessLevel`,
  et les ensembles `ANALYST_ROLES` / `WRITE_FORBIDDEN_ROLES` /
  `WRITE_ALLOWED_ROLES`.
- `registry.py` — **`ToolSpec`** : nom, serveur, description, schémas
  d'entrée/sortie, niveau d'accès **et rôles autorisés**. Les permissions
  vivent dans la déclaration : il n'existe aucun moyen de déclarer un outil
  sans déclarer qui peut l'appeler. `__post_init__` refuse à la construction
  tout outil d'écriture accordé à autre chose que l'Execution Gateway.
- `ports.py` — ports étroits (`CandleReadPort`, `PositionReadPort`,
  **`BrokerReadPort`**, `RiskReadPort`) : le moindre privilège est vérifié par
  mypy, pas seulement par les permissions.
- `server.py` — `MCPServer` : ordre des contrôles, validation stricte,
  timeout, journal, métriques.
- `protocol.py` — descripteurs et enveloppes `tools/list` / `tools/call`.
  **Seule couche à rebrancher** le jour où le transport sera fixé.
- `errors.py` — codes stables et `source_unavailable()`.

### Les sept serveurs
| Serveur | Outils | Source |
|---|---|---|
| `market-data` | 6 | dépôt de bougies (phase 2) + calendrier de sessions |
| `macro-data` | 9 | `MacroDataProvider` — **aucune source branchée** |
| `technical-analysis` | 12 | moteurs technique et zones (phases 2-3) |
| `portfolio` | 9 | dépôt d'exécution + Risk Engine + `engines/portfolio` |
| `risk` | 7 | `RiskService` via un port en lecture |
| `broker-read` | 4 | `BrokerReadPort` (sans méthode d'écriture) |
| `broker-write` | 5 | `BrokerAdapter`, **DEMO uniquement** |

### Ailleurs
- `engines/portfolio/` — moteur d'exposition (répertoire jusque-là vide) :
  agrégation par devise de sheet §28, exposition notionnelle, relation entre
  positions. **Le Risk Engine s'y branche** : une seule implémentation de la
  règle, pas deux qui dérivent.
- `domain/models/macro.py` — `DataProvenance` (source, published_at,
  effective_at, retrieved_at, revision) et les quatre contrats macro.
- `infrastructure/macro_data/` — protocole point-in-time +
  `NullMacroDataProvider`.
- `infrastructure/execution/repository.py` — `list_positions`, `list_orders`
  (lectures pures) et `ACTIVE_ORDER_STATUSES`.
- `infrastructure/metrics/` — `mcp_tool_calls_total`, `mcp_tool_duration_seconds`.
- `scripts/export_mcp_catalogue.py` → `schemas/mcp-tools.json` ;
  `scripts/mcp_demo.py` ; cible `make mcp`.
- mypy étendu à `mcp/` ; le catalogue est vérifié en CI et en pre-commit.

---

## 2. Architecture réalisée

```text
   analystes                    Hermes                Execution Gateway
       |                          |                          |
       +---- market-data ---------+                          |
       +---- macro-data ----------+                          |
       +---- technical-analysis --+                          |
       +---- portfolio -----------+---- broker-read ---------+
                                  +---- risk                 |
                                                             +-- broker-write
                                                                    |
                                                                 broker
```

Un rôle ne voit que ses outils : `list_tools` filtre, et un appel interdit
est refusé avant toute analyse d'argument. La visibilité et le droit d'appel
sont **la même chose** — un analyste ne doit pas apprendre l'existence d'un
outil d'écriture broker.

---

## 3. Migrations

**Aucune.** La phase n'ajoute aucune table : elle expose l'existant.

---

## 4-5. Tests (710 au total, tous verts ; 141 nouveaux)

**Critère de sortie (MASTER §41)** — « chaque rôle ne voit que les outils
nécessaires » : la matrice complète est testée rôle par rôle, et gelée dans
`schemas/mcp-tools.json` avec vérification CI — un élargissement de droit
devient un diff en revue.

**Les trois tests nommés par PLAN §74** ouvrent `test_mcp_permissions.py` :
*Technical Agent cannot place order*, *Fundamental Agent cannot close
position*, *Hermes cannot call raw broker write* — chacun vérifiant à la fois
le refus **et** l'invisibilité de l'outil. S'y ajoute la propriété générale :
aucun des six rôles interdits d'écriture ne voit un seul outil `WRITE`, et
déclarer un tel outil pour un analyste **casse à l'import**.

**Noyau** : permission contrôlée avant les arguments (un appel interdit
n'atteint jamais le handler — vérifié par espion), arguments inconnus
rejetés, refus métier conservant son code, panne de dépendance n'exposant que
le *type* d'exception (test avec une DSN complète : elle ne fuit pas),
timeout, résultat hors contrat, catalogue désynchronisé.

**Sources absentes** : les neuf outils macro et `get_spread` et `get_fills`
échouent en `SOURCE_UNAVAILABLE`. C'est testé comme une propriété voulue, pas
toléré comme un manque.

**Déterminisme** (MASTER §8.3) : deux appels identiques rendent le même JSON
octet pour octet, et la sortie d'un outil est comparée à celle du moteur
appelé directement — un outil ne peut pas diverger de son moteur.

**Risk MCP** : le verdict ne contient jamais le jeton d'approbation ; le
sizing utilise l'equity de référence et non celle du caller ; un niveau de
risque hors 0,5/0,75/1,0 est refusé avec `RISK-003` ; aucun outil de mutation
n'existe (`set_kill_switch` renvoie `UNKNOWN_TOOL`).

**Broker** : `OBSERVE` et `SHADOW` refusent les cinq écritures ; un broker
non-DEMO ne permet même pas de **construire** le serveur d'écriture ; les
vues broker et locale restent distinctes (une position fantôme apparaît chez
l'un et pas chez l'autre — c'est ce que la réconciliation détecte).

**Portfolio Engine** : convention de signe, accumulation, annulation,
exposition brute, tri reproductible, propriété hypothesis (une jambe seule est
toujours nette nulle), et **égalité stricte avec ce que lit le Risk Engine**.

---

## 6. Commandes

```bash
python scripts/mcp_demo.py                    # matrice + 6 garde-fous
make mcp                                      # idem
python scripts/export_mcp_catalogue.py        # regenere schemas/mcp-tools.json
make schemas                                  # contrats + catalogue
make ci
```

## 7. Configuration nécessaire

**Aucune nouvelle variable.** Le serveur d'écriture lit `HERMES_TRADING_MODE`
et l'environnement broker, déjà présents. Le calendrier de marché est
configurable (`MarketCalendarConfig`) et une taxonomie de thèmes peut être
fournie au Portfolio MCP — les deux ont des valeurs par défaut documentées.

---

## 8. Limitations

1. **Aucun transport branché.** Les serveurs sont appelables en processus ;
   le binding stdio/HTTP/SSE attend l'audit du framework Hermes (P0-003), qui
   doit dire ce qui est réellement supporté. `mcp/common/protocol.py` isole la
   seule couche concernée — P6-006.
2. **Aucune source macro** : les neuf outils du Macro Data MCP refusent. Le
   contrat et l'enveloppe point-in-time existent ; l'alimentation reste à
   choisir — P6-005.
3. **`get_spread` et `get_fills` sans source** : ni flux bid/ask ni capacité
   de fills dans le `BrokerAdapter`. Bloqués par l'audit broker (P0-004).
4. **Sessions sans heure d'été** : fenêtres fixes en UTC ; `dst_aware=True`
   est refusé plutôt que faussement supporté — P6-002. Aucun calendrier de
   jours fériés n'est fourni — P6-003.
5. **`get_theme_exposure` sans taxonomie** : aucun document métier n'en
   définit ; la configuration est vide par défaut et l'outil le déclare.
6. **Conflit de nom `mcp`** avec le SDK Python officiel du protocole : les
   deux ne peuvent pas cohabiter dans un même interpréteur — P6-001.
7. Aucun agent n'appelle encore ces outils : Hermes n'existe pas (phase 7).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Un analyste obtient une écriture broker | `ToolSpec` refuse la déclaration à l'import ; matrice testée pour les 8 rôles ; catalogue gelé en CI |
| Un élargissement de droit passe inaperçu | `schemas/mcp-tools.json` contient la matrice ; CI et pre-commit échouent si désynchronisé |
| Un jeton d'approbation fuit dans un contexte LLM | `evaluate_trade` retire le jeton du verdict ; testé |
| Un LLM confond donnée réelle et donnée simulée | aucune valeur inventée : `SOURCE_UNAVAILABLE` explicite, provenance sur chaque réponse |
| Confusion entre état local et vérité broker | deux serveurs distincts, noms non fusionnés, test dédié |
| Un outil expose une DSN dans une erreur | seul le *type* d'exception remonte ; testé avec un mot de passe complet |
| Un outil lent bloque un agent | timeout par appel, `DEPENDENCY_UNAVAILABLE` |
| Divergence entre un outil et son moteur | les outils appellent les moteurs, ils ne recalculent rien ; égalité testée |
| Écriture broker en environnement réel | le serveur d'écriture **refuse d'être construit** hors DEMO |

---

## 10. Critères de sortie

| Critère | État |
|---|---|
| Market Data MCP, read-only (§68) | fait — 6 outils |
| Macro Data MCP (§69) | contrat fait, **aucune source** |
| Technical Analysis MCP, déterministe (§70) | fait — 12 outils |
| Portfolio MCP (§71) | fait — 9 outils |
| Risk MCP, sans modification des limites (§72) | fait — 7 outils, aucun outil de mutation |
| Broker MCP séparé read/write (§73) | fait — 4 + 5 outils |
| Tests de permissions (§74) | fait — les 3 nommés + matrice complète |
| Broker MCP write inaccessible aux analystes (MASTER §41) | fait, structurellement |
| **Chaque rôle ne voit que les outils nécessaires** | **vérifié** |

**Phase 6 atteinte.** Deux capacités restent déclarées sans source (macro,
spread/fills) : ce n'est pas un raccourci mais l'état réel du système, rendu
visible par un refus explicite plutôt que masqué par une valeur plausible.

---

## 11. Phase suivante

**Phase 0 — audit** devient le point de passage obligé, et pour la première
fois il bloque *deux* phases d'affilée :

- `hermes-framework-audit.md` (P0-003) conditionne le transport MCP **et**
  toute la phase 7 (profil, SOUL, skills, sessions) : le PLAN §75 interdit
  explicitement de coder contre une primitive supposée ;
- `broker-audit.md` (P0-004) débloque le connecteur démo réel (phase 5),
  `get_spread` et `get_fills` ;
- la matrice FUND/TECH/SYSTEM (P0-002) doit exister avant les prompts
  d'agents, qui citeront ces IDs.

Ensuite seulement, **phase 7 — orchestrateur Hermes** (PLAN §75-82) :
profil, SOUL, skills, schéma de décision, persistance avant action.
