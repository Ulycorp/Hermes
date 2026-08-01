# Rapport de fin de phase 0 — Audit

> Format imposé par PLAN §141.
> Date : 2026-08-01. Audit réalisé **après** les phases 1 à 6.

## Note préalable sur l'ordre

Le plan place cette phase en premier. Elle a été faite en dernier. Cet écart
mérite d'être nommé plutôt que masqué.

Ce qu'il a coûté : rien de mesurable. La règle qui comptait vraiment —
*« ne jamais coder contre une API supposée »* — a été respectée sans
interruption. Le connecteur broker réel, `BrokerMarketDataProvider` et le
transport MCP ont tous été **délibérément laissés vides** pendant six phases,
précisément parce que l'audit manquait. L'audit confirme aujourd'hui que ces
abstentions étaient justes, et qu'aucune décision prise entre-temps n'est à
défaire.

Ce que l'ordre correct aurait apporté : trois éléments de backlog n'auraient
jamais été ouverts (P6-002 sur l'heure d'été, P6-004 sur le spread, une partie
de P2-001), puisque le broker fournit ce qui manquait.

---

## 1. Fichiers créés / modifiés

### Livrables d'audit — `docs/architecture/`
- **`source-documents.md`** — les six documents métier : SHA256, nombre de
  lignes, rôle, ordre de résolution des conflits, et ce que chacun apporte
  réellement.
- **`business-rules-matrix.md`** — **146 règles** sur les cinq domaines.
- **`hermes-framework-audit.md`** — Claude Code 2.1.220, quinze primitives.
- **`broker-audit.md`** — Capital.com, API REST v1.

### ADR — `docs/adr/`
`001-database`, `002-event-bus`, `003-broker-adapter`,
`004-hermes-integration`, `005-time-series-storage`,
`006-risk-engine-boundary`. Quatre sont rétroactifs : ils formalisent des
décisions déjà appliquées, avec les alternatives réellement écartées.

### Code
- `engines/technical/rules.py` — registre **TECH-001..045**, avec une colonne
  `enforced_by` qui distingue ce qu'un moteur calcule de ce qu'un LLM
  interprète.
- `scripts/check_source_documents.py` — vérifie et met à jour les empreintes.
- `tests/unit/test_business_rules_matrix.py` — 29 tests d'intégrité.
- Outillage : cible `docs-check`, ajoutée à `make ci`, à la CI GitHub et au
  pre-commit.

---

## 2. Ce que l'audit a établi

### Le runtime est Claude Code 2.1.220

Les documents disent « Hermes » sans nommer de produit. La CLI réellement
installée a été interrogée, et ses quinze primitives qualifiées :

| Verdict | Primitives |
|---|---|
| `SUPPORTED` (9) | installation, CLI, headless, skills, MCP, sous-agents, sessions, hooks, permissions, configuration modèle |
| `PARTIAL` (2) | serveur/API, memory |
| `CUSTOM_REQUIRED` (2) | profiles, SOUL |
| `NOT_SUPPORTED` (1) | **cron / scheduler** |

Trois conséquences concrètes, détaillées dans l'ADR 004 :

1. **Le scheduler doit être externe.** Aucune sous-commande ne permet de
   réveiller Hermes depuis l'extérieur d'une session. `apps/watcher/` et
   `apps/scheduler/` restent des services Python sous systemd — ce qui était
   déjà l'architecture, et qui est aussi ce qu'exigent les invariants 3
   et 11.
2. **Le cloisonnement par rôle est réalisable au niveau du processus.**
   `--mcp-config` + `--strict-mcp-config` donnent à chaque agent exactement
   ses serveurs. La matrice de la phase 6 devient applicable en deux couches
   indépendantes, chacune rattrapant l'erreur de l'autre. **P6-006 est
   débloqué.**
3. **Le contrat de décision peut être imposé par la CLI.** `--json-schema`
   valide la sortie structurée : `HermesDecision` (PLAN §78) ne sera pas
   qu'une demande dans un prompt.

### Capital.com est compatible, avec un écart nommé

Les huit méthodes du `BrokerAdapter` ont toutes une correspondance, et aucun
concept propre au broker n'a besoin de traverser la frontière. L'environnement
démo est séparé par **URL**, pas par un drapeau — le verrou de sécurité reste
aligné sur la réalité.

Trois déblocages : les résolutions historiques couvrent exactement W1/D1/H4/H1
(P2-001), `bid`/`offer` donnent le spread (P6-004), `openingHours` et
`marketStatus` font autorité sur les sessions (P6-002, P6-003).

**L'écart majeur** : `dealReference` est généré par le serveur et l'API
n'accepte aucune clé d'idempotence client. EXEC-008 n'est donc pas applicable
telle quelle. Ce n'est pas une faille : la persistance avant appel, le refus
de rejeu sur issue inconnue et les trois contraintes d'unicité locales — tous
déjà implémentés et testés en phase 5 — restent les garanties actives. La
résolution d'un `UNKNOWN` se fera par corrélation temporelle, traitée comme un
incident. Reformulation suivie en P0-010.

Second point de modélisation : un ordre peut produire **plusieurs** deals
(`affectedDeals`). Recommandation retenue pour le MVP : traiter ce cas comme
une anomalie → réconciliation et kill switch, plutôt que de modéliser une
relation 1..n avec deux trades par jour.

### Les 146 règles ont un identifiant stable

| Domaine | Règles | Registre exécutable |
|---|---|---|
| FUND | 21 | — (documentaire) |
| TECH | 45 | `engines/technical/rules.py` |
| RISK | 30 | `engines/risk/rules.py` |
| EXEC | 20 | `gateways/execution/rules.py` |
| SYSTEM | 30 | — (documentaire) |

La décision la plus utile de cette extraction est la colonne **`enforced_by`**
du domaine TECH. Elle dit sans détour lesquelles des règles sont *calculées*
et lesquelles sont *interprétées par un LLM*. Une règle interprétée ne
bénéficie d'aucune garantie déterministe — et quand elle porte sur le risque,
elle est doublée : les gates 8 à 11 (R/R, événement macro, spread,
portefeuille) sont marqués `RISK_ENGINE`, et un test empêche qu'ils basculent
silencieusement vers `HERMES`.

---

## 3. Migrations

**Aucune.** La phase ne produit que de la documentation, un registre et des
vérifications.

---

## 4-5. Tests (739 au total, tous verts ; 29 nouveaux)

- **Intégrité de la matrice** : les cinq domaines présents et peuplés, IDs
  uniques, numérotation sans trou (une règle supprimée doit être marquée, pas
  effacée), et **chaque ligne cite une source avec un numéro de section** —
  une règle sans source est une règle inventée (SYSTEM-027).
- **Synchronisation document ↔ code** dans les deux sens pour RISK, EXEC et
  TECH : un ID ajouté d'un seul côté fait échouer la CI.
- **Registre technique** : onze hard gates exactement, numérotés dans l'ordre
  du document, gates 8-11 obligatoirement `RISK_ENGINE`, aucune règle
  d'analyse revendiquée par le Gateway, et partition stricte entre règles
  interprétées et règles calculées.
- **Traçabilité documentaire** : les six documents sont conformes à leurs
  empreintes, et l'inventaire les liste tous.

---

## 6. Commandes

```bash
python scripts/check_source_documents.py            # vérifie les empreintes
python scripts/check_source_documents.py --update   # après un changement assumé
make docs-check
make ci
```

## 7. Configuration nécessaire

**Aucune.** Trois secrets Capital.com (clé API, identifiant, mot de passe)
seront à ajouter avec le connecteur, pas avant.

---

## 8. Limitations

1. **L'audit broker repose sur la documentation publique**, pas sur un compte.
   Huit points ne s'observent qu'en exécution et doivent être vérifiés avant
   la première ligne du connecteur (`broker-audit.md` §8) — au premier rang
   desquels la charge utile exacte des erreurs, qui commande la distinction
   entre « refus explicite » et « issue inconnue ».
2. **L'audit Hermes a été fait sur Windows**, la production visera Linux :
   à rejouer avant le burn-in (P0-008).
3. **Capacités du VPS non auditées** (PLAN §5) : aucun VPS n'est provisionné.
4. **FUND et SYSTEM restent documentaires** : aucun composant ne les applique
   en code aujourd'hui (P0-006).
5. Les documents métier ne portent **ni version ni date interne** ; le SHA256
   en tient lieu (P0-007).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Un document métier modifié sans que les règles extraites soient relues | `check_source_documents.py` en CI et en pre-commit : la chaîne casse |
| Un ID de règle réutilisé ou supprimé en silence | tests d'unicité et de continuité de numérotation |
| Une règle « appliquée par Hermes » prise pour une garantie | colonne `enforced_by`, avertissement en tête de matrice, doublement systématique des règles de risque |
| Mise à jour automatique de Claude Code pendant un burn-in | **P0-009**, priorité haute : figer la version sur le VPS |
| Le connecteur codé sur les seules suppositions de l'audit | huit points explicitement listés comme exigeant un compte démo |
| Doublement d'une position après un timeout broker | refus de rejeu + persistance avant appel (phase 5) ; réconciliation par corrélation temporelle |

---

## 10. Critères de sortie (PLAN §11)

| Critère | État |
|---|---|
| Tous les documents sont identifiés | fait — six documents, empreintes vérifiées en CI |
| Les règles sont extraites | fait — 146 règles, cinq domaines, IDs stables |
| La version Hermes est connue | fait — Claude Code 2.1.220 |
| Les primitives disponibles sont vérifiées | fait — quinze primitives, contre la CLI réelle |
| Le broker démo est compris | fait — Capital.com ; huit points restent à confirmer sur compte |
| Aucune API fondamentale n'est supposée | fait — et vérifié rétroactivement sur les phases 1-6 |
| Les choix techniques majeurs sont documentés | fait — ADR 001 à 006 |

**Phase 0 atteinte.** La seule réserve porte sur le broker : l'audit va aussi
loin que le permet la documentation publique, et nomme précisément ce qui
exige un compte.

---

## 11. Phase suivante

Deux chemins sont désormais ouverts, et ils ne dépendent plus l'un de l'autre.

1. **Fermer la phase 5 — connecteur Capital.com** (§66). Demande une clé API
   démo, puis la vérification des huit points, puis le connecteur. C'est ce
   qui rend le système capable de toucher un vrai broker démo, et ce qui
   débloque en cascade P2-001, P6-002/003/004 et P4-003.
2. **Phase 7 — orchestrateur Hermes** (PLAN §75-82). Plus rien ne la bloque :
   profil, SOUL, skills, schéma de décision et cloisonnement MCP par rôle sont
   tous réalisables avec des primitives vérifiées, et l'ADR 004 en fixe le
   mode d'intégration.

Recommandation : **le connecteur d'abord**. Il est plus petit, il ferme une
phase entamée, et il fait tomber quatre entrées de backlog. Surtout, il permet
de valider la chaîne complète sur un broker réel *avant* d'introduire un
décideur non déterministe au-dessus.
