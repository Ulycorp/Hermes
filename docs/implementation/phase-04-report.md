# Rapport de fin de phase 4 — Risk Engine

> Format imposé par PLAN §141.
> Date : 2026-07-31.

---

## 1. Fichiers créés / modifiés

### Domaine
- `domain/models/risk.py` — `InstrumentMetadata`, **`TradeProposal`** (sans
  aucun champ de taille, sheet §50), `OpenPositionRisk`, `PortfolioContext`,
  `PositionSize`, **`RiskEvaluation`** (proposition embarquée, audit complet).
- `domain/models/trading.py` — `RiskState` étendu : registres d'idempotence
  (`reservations`, `registered_trade_ids`, `open_position_ids`,
  `processed_closure_ids`) et kill switch collant.

### Moteur (`engines/risk/`) — zéro LLM, zéro horloge murale
- `rules.py` — **registre RISK-001 à RISK-030**, synchronisé par test avec
  `docs/architecture/business-rules-matrix.md` (DoD PLAN §145 : règle par ID).
- `config.py` — calqué sur le JSON de sheet §48. Les plafonds de sheet §58
  sont **verrouillés par validation** : construire une config avec 5 % de
  budget ou `martingale_allowed=True` échoue (`Literal[False]` + validateur).
- `state.py` — machine journalière : `business_date_for` (reset à heure fixe
  UTC), `start_business_day` (reset atomique §48 : compteurs à zéro,
  positions préservées, kill switch conservé), transitions idempotentes par
  identifiant (placement/annulation/exécution/clôture), `resolve_lock`
  (priorité §47).
- `classifier.py` — bandes de qualité §9 (60/75/90, configurables) +
  plafonds volatilité/R/R/événement ; sortie ∈ {0,5, 0,75, 1,0, None}
  **prouvée par property test** (200 tirages).
- `sizing.py` — sens unique structure→stop→budget→taille (RISK-011), marge
  de slippage §31, conversion quote→compte déterministe, arrondi bas ;
  `stop_modification_allowed` (RISK-014, prêt pour la phase 10).
- `evaluate.py` — l'ordre de vérification de sheet §39, toutes les
  violations rapportées, motif principal = premier échec ; **le champ `rr`
  de la proposition n'est jamais lu** (recalcul systématique, PLAN §51).

### Persistance et service
- Tables `risk_states` (une ligne par journée, upsert) + `risk_evaluations`
  (chaque verdict, approbation ou refus) — migration `0004_risk`, réversible.
- `infrastructure/risk/` — dépôts PostgreSQL et mémoire, `RiskService`
  (bascule de journée paresseuse, persistance, **escalade kill switch sur
  STATE_MISMATCH**). Les transitions de compteurs sont des méthodes de
  service *sans endpoint HTTP*.
- `apps/risk_engine/` — service :8003, exactement les six endpoints du PLAN
  §58. Levée du kill switch sous confirmation littérale.

### Documentation et outillage
- `docs/architecture/business-rules-matrix.md` — section RISK complète
  (30 règles + hypothèses documentées) ; FUND/TECH/EXEC restent dus (P0-002).
- `scripts/risk_demo.py` — rejoue les journées types de sheet §41-46 et
  vérifie chaque conclusion.
- `schemas/` — 21 contrats (ajout `trade_proposal`, `risk_evaluation`,
  `instrument_metadata` ; `risk_state` régénéré).
- Compose : service `risk-engine` (:8003) ; settings
  `HERMES_RISK_REFERENCE_EQUITY` / `HERMES_RISK_ACCOUNT_CURRENCY`.

---

## 2. Architecture réalisée

```text
apps/risk_engine        6 endpoints HTTP — aucun override, aucune mutation de compteurs
        |
infrastructure/risk     RiskService : rollover, persistance, escalade kill switch
        |
engines/risk            pur : etat, classifieur, sizing, evaluation (ordre sheet §39)
        |
domain                  TradeProposal (sans taille) / RiskEvaluation (audit complet)
```

Le moteur réutilise `reward_risk_ratio` du Technical Engine — un seul
algorithme de R/R dans tout le système, appliqué par le Risk Engine sur ses
propres entrées.

---

## 3. Migrations

`0004_risk` (revises `0003_zones`). `risk_states` : une ligne par
`business_date` (unique), la veille reste en place comme snapshot (§48).
`risk_evaluations` : insertion pure, indexée par journée/paire/décision.

---

## 4-5. Tests (457 au total, tous verts ; 122 nouveaux — PLAN §59 exigeait 50+)

**Tous les cas obligatoires de PLAN §59** :

| Cas obligatoire | Test |
|---|---|
| 0,5 / 0,75 / 1 % | bandes §9 exactes, bornes 59/60/74/75/89/90 |
| > 1 % rejet | property test : aucun chemin d'entrée ne produit > 1 % ni un niveau intermédiaire |
| 2 % daily | §20 (reste 1,25 → plafond 1 %), §21 (0,25 → refus), §22 (après SL 1 %, second à 1 %) |
| 2 trades max | §19 et §23 (indépendant du budget restant) |
| 3 positions | direct + héritées (§25) |
| 1 gain | verrou même avec budget/slots restants (§24), même gain minime, même position héritée (RISK-029) |
| 1 SL → second possible | vert |
| 2 SL → verrou | vert |
| positions overnight | reset préserve les positions, compte les slots, libère le budget |
| pending risk | réservation au placement, libération à l'annulation (§30) |
| R/R 1,49 / 1,50 | frontière exacte, recalculée (1,49 refusé, 1,50 accepté) |
| broker mismatch | `STATE_MISMATCH` → refus **et kill switch engagé** (sheet §57) |
| duplicate close event | idempotence par identifiant : rejeu sans effet |

**Au-delà des obligatoires** : `rr` menteur jamais cru ; géométrie incohérente ;
proposition expirée (§156) ; données périmées (§157) ; politique événement
REJECT/CAP_MIN ; spread par paire ; exposition par devise (3 positions short
USD = une seule exposition, §28-29) ; plafond portefeuille §27 ; sizing exact
de l'exemple §10 (150 000 unités) ; slippage réduit la taille jamais le budget
(property test : perte nominale ≤ budget) ; conversion JPY exacte ; reset à
heure configurable (journée 22 h→22 h) ; kill switch traverse le reset, le
verrou gagnant non ; levée du kill switch restaure les verrous de compteurs ;
config inviolable (7 tentatives d'override → `ValidationError`) ; surface
OpenAPI = exactement 6 routes ; schéma refuse un champ `position_size`
introduit en fraude dans la proposition.

**Registre ↔ matrice** : chaque `RISK-xxx` du code est dans le document et
réciproquement ; chaque code de refus pointe vers une règle existante.

---

## 6. Commandes

```bash
python scripts/risk_demo.py          # rejoue les journees types de sheet §41-46
make up                              # + risk-engine :8003
curl -X POST localhost:8003/risk/evaluate -H 'content-type: application/json' -d '{...}'
curl localhost:8003/risk/budget | jq
curl -X POST localhost:8003/risk/kill-switch -d '{"engage":true,"reason":"incident"}'
make ci
```

## 7. Configuration nécessaire

`HERMES_RISK_REFERENCE_EQUITY` (défaut 100 000) et
`HERMES_RISK_ACCOUNT_CURRENCY` (défaut EUR) : equity de référence du reset
tant que le broker n'est pas branché (P4-001). Les règles elles-mêmes ne sont
**pas** dans l'environnement : les plafonds sont gelés dans le code versionné
(MASTER §10 : « jamais dans un prompt uniquement » — ni dans une variable
d'environnement).

---

## 8. Limitations

1. **Equity de référence statique** (configuration) jusqu'à l'audit broker —
   P4-001. Le reset lira alors l'equity du compte démo.
2. **Instrument fourni par l'appelant** (`pip_size`, taux de conversion) —
   même dépendance à l'audit broker ; le moteur reste pur. P4-003.
3. **Plafonds portefeuille et devise non actifs par défaut** (None) : le
   document exige leur définition *avant le réel* sans fixer de valeur
   (Q-002/Q-005). Mécanismes implémentés et testés avec valeurs explicites.
4. **Spread : seuil statique par paire** ; le seuil relatif à l'historique
   (sheet §32) attend l'historique de spread (audit broker). P4-004.
5. **Concurrence mono-instance** : verrouillage par `SELECT ... FOR UPDATE`
   sur l'état journalier ; pas de test multi-écrivains (une seule instance
   du service prévue jusqu'au durcissement VPS, phase 15). P4-005.
6. Docker toujours non exécuté sur ce poste (P1-006).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Contournement par configuration | plafonds gelés par validation + `Literal[False]` + 7 tests d'override |
| Contournement par API | surface = 6 routes vérifiée sur l'OpenAPI ; aucune route ne mute les compteurs ; proposition avec taille → 422 |
| R/R menti par l'appelant | champ `rr` jamais lu ; recalcul systématique testé |
| Événement broker rejoué | idempotence par identifiant dans l'état, testée |
| Perte > risque théorique (gap) | pertes réalisées consomment le budget réel ; démo « slippage au-delà du stop » |
| Incohérence d'état | `STATE_MISMATCH` → refus + kill switch collant, testé |
| Devise incohérente | `Money` refuse les opérations inter-devises ; PnL d'une autre devise → `ValueError` |

---

## 10. Critères de sortie (MASTER §39 : « aucune violation possible via API publique »)

| Vérification | État |
|---|---|
| Toutes les règles de sheet §58 codées et testées | fait |
| Règle par ID métier (PLAN §145) | fait — RISK-001..030 + matrice + tests croisés |
| Aucun override (endpoint, config, schéma) | fait — testé sur les trois surfaces |
| Reset journalier déterministe et testé (MASTER §32) | fait |
| ≥ 50 tests de scénarios (PLAN §59) | fait — 122 |
| Atomicité DB (PLAN §145) | upsert par journée + `FOR UPDATE` ; vérif. complète en CI migrations |
| Aucun LLM | fait |

**Phase 4 atteinte.**

---

## 11. Phase suivante

**Phase 5 — MockBroker + Execution Gateway** (PLAN §60-66). Prérequis
explicite : **l'audit broker de la phase 0** (P0-004) pour le connecteur démo
réel — mais le `MockBroker` et le Gateway (approval token lié à
`decision_id`, idempotence `execution_request_id`/`client_order_id`,
réconciliation) peuvent être construits sans lui, et c'est l'ordre exact du
plan : mock d'abord, broker réel ensuite. Le reste de la phase 0
(matrice FUND/TECH/EXEC, audit Hermes) reste dû avant les phases 7-8.
