# Rapport de fin de phase 5 — MockBroker + Execution Gateway

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés / modifiés

### Domaine
- `domain/enums/execution.py` — `OrderSide`, `OrderType`, `OrderStatus` (avec
  l'état de sécurité `UNKNOWN`), `ExecutionOutcome`, `DiscrepancyKind`,
  `CloseReason`.
- `domain/models/execution.py` — **`ApprovalToken`**, **`ExecutionRequest`**,
  `ExecutionResult`, **`Order`**, `ModificationRequest`, `CloseRequest`,
  `BrokerAccount/Position/Order/OrderRequest`, `PositionDiscrepancy`,
  `ReconciliationReport`.
- `domain/services/approval.py` — signature/vérification HMAC. **Placé en
  `domain/services/`** (répertoire réservé par PLAN §3) : c'est une primitive
  partagée entre le Risk Engine (émission) et le Gateway (vérification), et
  la mettre dans `gateways/` créait une dépendance `infrastructure → gateways`
  contraire aux couches.
- `domain/models/risk.py` — `RiskEvaluation.approval` : le jeton voyage avec
  l'approbation (MASTER §9).

### Broker (`infrastructure/broker/`)
- `adapter.py` — **`BrokerAdapter`**, exactement les 8 méthodes du PLAN §9.
- `errors.py` — hiérarchie neutre, avec la distinction structurante
  `BrokerUnavailable` (issue **inconnue**, ne jamais rejouer) vs
  `OrderRejected` (refus explicite, rejeu sûr).
- `mock.py` — `MockBroker` : les 9 capacités du PLAN §60 (place, fill, cancel,
  modify, close, trigger SL, trigger TP, slippage, disconnect), pilotage
  explicite du prix, zéro aléatoire.

### Gateway (`gateways/execution/`)
- `gateway.py` — le pipeline de MASTER §9, avec **persistance avant appel
  broker** : si le processus meurt entre les deux, l'ordre reste visible et
  la réconciliation le retrouve.
- `reconciliation.py` — les 5 écarts du PLAN §65 + escalade kill switch.
- `rules.py` — registre **EXEC-001..020**, même dispositif que RISK.
- `versions.py`.

### Persistance et service
- Tables `orders` et `positions` + migration `0005_execution`, réversible.
- `infrastructure/execution/repository.py` — traduit les violations de
  contraintes en exceptions métier (le Gateway ne connaît pas SQLAlchemy).
- `apps/execution_gateway/` — service :8004, 5 endpoints.
- `infrastructure/risk/service.py` — émission du jeton après approbation.

### Outillage et documentation
- `scripts/execution_demo.py` — rejoue le critère de sortie et 4 garde-fous.
- `docs/architecture/business-rules-matrix.md` — section EXEC (20 règles).
- `schemas/` — 27 contrats (+ `approval_token`, `execution_request`,
  `execution_result`, `order`, `reconciliation_report`, `broker_position`).
- Compose : service `execution-gateway` ; `HERMES_EXECUTION_SIGNING_KEY`.
- mypy étendu à `gateways/` (Makefile, make.ps1, CI, pre-commit).

---

## 2. Architecture réalisée

```text
Hermes (phase 7)  ->  Risk Engine  ->  jeton signe  ->  Execution Gateway  ->  BrokerAdapter
                       (emet)                            (verifie)              (MockBroker)
                          \                                   /
                           domain/services/approval  (HMAC partage)
```

Le jeton est le **seul** moyen d'obtenir une écriture broker. Il est signé par
le Risk Engine sur une chaîne canonique explicite (ordre de champs figé, pas
de sérialisation automatique) et lie : décision, paire, direction, bande
d'entrée, stop, target, taille maximale, expiration.

---

## 3. Migrations

`0005_execution` (revises `0004_risk`). Trois contraintes d'unicité sur
`orders` portent l'idempotence de bout en bout (PLAN §64) :
`execution_request_id` (rejeu), `client_order_id` (broker), `approval_id`
(usage unique du jeton). Table `positions` avec `broker_position_id` unique.

---

## 4-5. Tests (569 au total, tous verts ; 112 nouveaux)

**Critère de sortie (MASTER §40)** — trade démo de bout en bout uniquement
après validation Risk Engine : proposition → APPROVED + jeton → Gateway →
MockBroker → fill → position locale + risque réservé → TP atteint → clôture
enregistrée → `LOCKED_WIN`.

**Le jeton ne peut pas être contourné** : signature vérifiée avant tout, et
6 champs testés individuellement (`max_quantity`, `stop`, `target`,
`risk_pct`, `entry_max`, `direction`) — modifier n'importe lequel invalide la
signature. Clé différente rejetée, jeton expiré rejeté, quantité supérieure à
l'approuvé rejetée, entrée hors bande rejetée, **absence de clé bloque tout**.

**Idempotence (PLAN §64)** : rejeu → `DUPLICATE` avec le même ordre, un seul
en base ; jeton réutilisé sur une nouvelle requête → `APPROVAL_ALREADY_USED` ;
`client_order_id` déterministe ; le broker refuse lui-même un doublon.

**Retry sûr (DoD §146)** : broker injoignable → `OrderStatus.UNKNOWN` +
`needs_reconciliation`, **aucun rejeu**, et un rejeu ultérieur reste
`DUPLICATE`. C'est la propriété la plus importante de la phase : un retry
aveugle doublerait la position.

**Réconciliation (§65)** : les 5 écarts détectés et testés, résultat
déterministe quel que soit l'ordre d'entrée, escalade kill switch pour
chacun, broker déconnecté lui-même critique, ordre à issue inconnue critique,
et vérification que le kill switch **coupe réellement** le flux (une nouvelle
évaluation renvoie `KILL_SWITCH_ENGAGED` sans jeton).

**Modes opérationnels** : OBSERVE et SHADOW refusent toute écriture ;
DEMO_MANUAL_APPROVAL exige `human_approved`.

**MockBroker** : les 9 capacités, slippage défavorable des deux côtés,
priorité du stop en cas d'ambiguïté, gap au stop, miroir SHORT, equity
suivant le PnL réalisé.

**Modification/clôture** : stop resserré accepté, stop élargi refusé
(EXEC-014/RISK-014), `ModificationRequest` **n'a pas de champ quantité** —
le pyramiding est structurellement impossible ; double clôture → `DUPLICATE`
sans double comptage.

---

## 6. Commandes

```bash
python scripts/execution_demo.py       # chaine complete + 4 garde-fous
make up                                # + execution-gateway :8004
curl -X POST localhost:8004/execution/reconcile | jq
curl localhost:8004/execution/positions | jq
make ci
```

## 7. Configuration nécessaire

`HERMES_EXECUTION_SIGNING_KEY` — **aucune valeur par défaut** : une clé par
défaut permettrait de forger une approbation. Sans elle, le service démarre
(utile en lecture) mais journalise `CRITICAL` et refuse toute exécution
avec `SIGNING_KEY_MISSING`. `HERMES_EXECUTION_PORT` (défaut 8004).

---

## 8. Limitations

1. **Connecteur démo réel absent** (§66) — bloqué par l'audit broker
   (P0-004). `BrokerAdapter` est prêt, `MockBroker` l'implémente ; aucune API
   broker n'a été supposée. C'est l'ordre exact du plan : mock d'abord.
2. **Réconciliation non planifiée** : déclenchée à la demande (endpoint). Le
   « toutes les X secondes » du §65 relève du Scheduler (phase 9) — P5-001.
3. **Pas de réparation automatique** d'un écart de stop/target : ce serait une
   décision métier non spécifiée. Escalade seulement — P5-003.
4. **Ordres LIMIT non suivis jusqu'au fill** : le MockBroker les laisse
   `SUBMITTED` ; le passage pending → filled relève du Watcher (phase 9).
5. **Un seul fill par ordre** : pas de fill partiel (le PLAN §61 modélise un
   `filled_price` unique) — P5-004.
6. Docker toujours non exécuté sur ce poste (P1-006).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Hermes forge ou modifie une approbation | HMAC sur chaîne canonique explicite ; 6 champs testés individuellement |
| Un jeton finance deux ordres | `unique(approval_id)` en base + test |
| Retry après timeout double la position | `UNKNOWN` + `needs_reconciliation`, jamais de rejeu, testé |
| Exposition inconnue | réconciliation des 5 écarts → kill switch, testée bout en bout |
| Écriture broker en mode OBSERVE/SHADOW | contrôle avant toute action, testé |
| Slippage extrême non détecté | bande d'entrée signée ; fill hors bande → kill switch |
| Clé de signature absente ou faible | pas de défaut, refus explicite, log CRITICAL au démarrage |
| Fuite de secret | `SecretStr` + rédaction des logs (phase 1) ; la clé n'apparaît nulle part |

---

## 10. Critères de sortie

| Critère | État |
|---|---|
| MockBroker avec les 9 capacités (§60) | fait |
| Modèle Order (§61) | fait |
| Approval token lié et signé (§62) | fait |
| ExecutionRequest (§63) | fait |
| Idempotence `unique(execution_request_id)` + `unique(client_order_id)` (§64) | fait, en base |
| Réconciliation des 5 écarts + kill switch (§65) | fait |
| Connecteur démo réel (§66) | **non fait** — audit broker requis |
| Hermes jamais connecté au broker write (MASTER §40) | fait — le Gateway est le seul chemin |
| **Trade démo de bout en bout après validation Risk** | **vérifié** |
| DoD §146 : approval, idempotence, réconciliation, mock, logs sans secrets, retry sûr | fait (demo broker excepté) |

**Phase 5 atteinte à l'exception du connecteur démo réel**, dont le plan
place lui-même la dépendance en phase 0.

---

## 11. Phase suivante

Deux options selon la priorité :

1. **Phase 0 — audit broker** (P0-004) : débloque le connecteur démo réel et
   ferme la phase 5. C'est aussi le prérequis de P4-001 (equity de référence)
   et P4-003 (métadonnées d'instrument), déjà en attente.
2. **Phase 6 — MCP** (PLAN §67-74) : les six serveurs MCP (market-data,
   macro-data, technical-analysis, portfolio, risk, broker) avec test explicite
   des permissions — « Technical Agent cannot place order », « broker write
   inaccessible aux analystes ». Ne dépend pas du broker réel puisque le
   MockBroker existe.

Le reste de la phase 0 (matrice FUND/TECH, audit Hermes) reste dû avant les
phases 7-8, où les prompts d'agents dépendront des IDs de règles.
