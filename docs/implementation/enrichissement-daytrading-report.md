# Rapport d'enrichissement — stratégie day trading

> Format imposé par la section 8 du
> `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`.
> Date : 2026-08-01. Branche `feature/enrichissement-strategies-routine`,
> point de restauration `pre-enrichissement-daytrading`.

---

## Ce qui a été fait, en une phrase

La stratégie existante n'a pas été doublée : elle a **absorbé** une couche
intraday. Il n'existe qu'une configuration active,
`hermes_forex_daytrading@v2`, sans aucun drapeau d'activation — et un test
structurel refuse qu'un tel drapeau réapparaisse.

---

## 1. Fichiers créés

### Nouveaux moteurs déterministes

| Paquet | Rôle |
|---|---|
| `engines/calendar/` | **Source de vérité temporelle unique.** Journée logique 23h00→22h59:59 Europe/Paris, 16 phases, fenêtres par groupe de devises, blackouts, jours fériés, registre `ROUTINE-001..036`. |
| `engines/fundamental/` | Premier moteur fondamental déterministe du projet : driver du jour, scores événementiel (36 h) et tactique (168 h) avec décroissance exponentielle en `Decimal`, delta-scores, veto de biais, pricing gap, refuge, WTI/CAD, Chine/CNH, triangulation des crosses, tiers de liquidité, calibration Brier. |
| `engines/intraday/` | PDH/PDL, range asiatique, high/low de session, zones H4 nocturnes, VWAP de session, les quatre setups intraday, stops et cibles. |
| `engines/postnews/` | Machine d'état à huit états, mesure de réaction devise + taux 2 ans, contradiction prix/taux, niveaux post-news, règle FOMC. |

### Extensions de moteurs existants

`engines/technical/` : `quality.py` (score décorrélé 25/25/20/30),
`regime.py` (hard gate de range), `intraday_context.py` (filtre de stop
ATR H1, pression temporelle), `sensitivity.py` (détection de curve-fitting).
`engines/risk/` : `multipliers.py`, `regulator.py`, `gates.py`.
`engines/experience/` : `segments.py`, `ablation.py`, `weekly.py`,
`features.py`.
`engines/post_trade/` : `no_trade.py`, `plan_review.py`.

### Applications

`apps/daily_routine/` (machine à 19 états, orchestrateur, jalons, time stop),
`apps/morning_brief/` (composeur, watchlist, dépendance au brief),
`apps/flat_manager/` (séquence de fermeture obligatoire).

### Contrats et persistance

`domain/enums/routine.py` (22 énumérations), `domain/models/routine.py`,
`intraday.py`, `fundamental.py`, `postnews.py`.
`infrastructure/routine/`, `infrastructure/intraday/`,
`infrastructure/statistics/`.
`infrastructure/config/strategy.py` — la configuration active.

### Profil Hermes

SOUL enrichie, **10 skills nouveaux** (morning-brief, driver-of-the-day,
intraday-level-map, asia-range-setups, session-vwap, post-news-reaction,
session-trading-gates, daily-flat-protocol, weekly-trading-review,
cross-triangulation), 12 skills existants enrichis, prompts des cinq agents
adaptés.

---

## 2. Règles conservées

Aucun invariant du socle n'a été touché :

- Hermes reste **le seul décideur métier** ; les agents analysent.
- Le Risk Engine conserve son **veto absolu**, sans endpoint d'override.
- L'**Execution Gateway** reste le seul composant avec un accès broker en
  écriture ; les 19 outils MCP ajoutés sont **tous en lecture**, et un test
  vérifie que le nombre d'outils d'écriture est toujours exactement cinq.
- Les plafonds de `sheet.md` §58 restent gelés par validation : 2 % de budget
  journalier, paliers de base 0,5 / 0,75 / 1,0, deux trades, trois positions,
  R/R ≥ 1,5, interdictions absolues.
- Persistance avant action, idempotence partout, point-in-time, UTC interne,
  `Decimal` pour la monnaie, aucune stratégie auto-modifiante.
- Une source absente répond `SOURCE_UNAVAILABLE` / `MISSING` / `SKIPPED` —
  **jamais une valeur plausible**.

---

## 3. Règles ajoutées

**36 règles `ROUTINE-xxx`** (nouveau domaine, registre exécutable dans
`engines/calendar/rules.py`) et **14 règles `RISK-033..046`**, toutes
synchronisées avec `docs/architecture/business-rules-matrix.md` par test
bidirectionnel.

Les plus structurantes :

| Règle | Énoncé |
|---|---|
| ROUTINE-001 | La journée court de 23h00 à 22h59:59 **Europe/Paris** |
| ROUTINE-002 | Jamais d'offset UTC fixe — `ZoneInfo` exclusivement |
| ROUTINE-005/006 | Watchlist de 3 à 6 paires, verrouillée en journée |
| ROUTINE-011/012 | Entry lock 21h30, flat obligatoire 22h45 |
| ROUTINE-013/014 | Vendredi : lock 17h00, flat 21h00, risque réduit d'un cran |
| ROUTINE-016/018 | Blackout hard gate ; Hermes ne trade jamais le spike |
| ROUTINE-022 | À 23h00, `open_positions == 0` ou `FLAT_VIOLATION` → kill switch |
| ROUTINE-023 | Tier 3 exclu |
| RISK-039 | Risque final quantifié vers le bas sur 0,25 / 0,5 / 0,75 / 1,0 |
| RISK-036/037 | Régulateur statistique 30 / 40 trades |

---

## 4. Règles retirées du chemin de décision actif

Value/REER comme signal intraday, carry/swap comme moteur d'entrée, score
structurel multi-semaines comme moteur principal, conservation overnight
normale, Weekly comme timeframe de setup, cible Daily distante, workflow de
position héritée. Elles sont listées dans
`RETIRED_BEHAVIOURS` (`infrastructure/config/strategy.py`) et le code de
lecture historique reste en place — les anciens trades restent lisibles.

---

## 5. Migrations

Cinq migrations additives et réversibles, chaînées à partir de `0009` :

| Migration | Tables |
|---|---|
| `0010_trading_calendar` | `trading_days`, `daily_routines` |
| `0011_morning_brief` | `asia_session_summaries`, `morning_briefs`, `drivers_of_day`, `currency_intraday_scores`, `background_biases`, `daily_watchlists`, `watchlist_entries`, `conditional_plans` |
| `0012_intraday` | `intraday_levels`, `session_ranges`, `session_vwap_snapshots`, `event_blackouts`, `market_reactions`, `post_news_levels`, `post_news_plans` |
| `0013_routine_ops` | `time_stop_policies`, `flat_operations`, `no_trade_decisions`, `daily_plan_reviews` |
| `0014_statistics` | `session_statistics`, `pair_statistics`, `setup_statistics`, `weekday_statistics`, `risk_regulator_states`, `weekly_reviews`, `calibration_snapshots` |

Aucun champ historique n'a été supprimé.

---

## 6. Contrats

Une trentaine de contrats Pydantic ajoutés, tous `extra="forbid"`. Les plus
importants portent leurs invariants **dans le modèle**, pas dans l'appelant :

- `DailyWatchlist` refuse à la construction moins de 3 ou plus de 6 paires,
  un doublon, un rang manquant, ou une modification sans justification ;
- `TradingGateEvaluation` refuse d'être « autorisée avec des motifs de
  refus » ou « refusée sans motif » ;
- `PostNewsPlan` refuse un état `READY` sans niveaux, sans setup autorisé ni
  invalidation — la garantie anti-spike est structurelle ;
- `FundamentalReportV2` refuse une confiance calibrée supérieure à la
  confiance brute, et une qualité dégradée sans avertissement ;
- `TimeStopPolicy.effective_deadline` ne peut jamais dépasser le flat.

`StrategyVersionSet` gagne un champ `routine`, avec un défaut `0.0.0` pour
que les trades antérieurs restent lisibles.

---

## 7. Décisions d'implémentation

Neuf ambiguïtés tranchées et documentées dans
`docs/migrations/enrichissement-daytrading/impact-matrix.md`. Les trois qui
comptent :

**D-02 — fenêtre d'une paire : union, pas intersection.** L'intersection des
fenêtres des deux devises rend `EUR/USD` intradable avant 14h00 et interdit
donc le setup phare du document (rupture du range asiatique à l'open de
Londres). Elle contredisait le texte ; l'union le suit. Configurable par
`pair_window_mode`, parce que seule la mesure tranchera.

**D-03 — risque final.** Le document valide 0,25 % mais la formule produit
aussi 0,375 (0,75 × 0,5), valeur citée nulle part et contraire à l'esprit
« aucun palier intermédiaire ». Le risque final est donc quantifié **vers le
bas** sur une échelle gelée `(0,25 ; 0,5 ; 0,75 ; 1,0)` ; sous 0,25 →
`NO_TRADE`. L'arrondi bas est toujours le côté sûr.

**D-01 — arborescence.** Le plan crée `services/trading_calendar/`,
`services/daily_routine/`, `services/flat_manager/`. Le dépôt n'a pas de
répertoire `services/`, et son arborescence est appliquée par l'outillage
(isort, mypy, Dockerfile). Mappés respectivement sur `engines/calendar/`
(pur et déterministe), `apps/daily_routine/` et `apps/flat_manager/`. Les
noms de classes du plan sont conservés.

---

## 8. Défaut bloquant découvert et corrigé

**`tzdata` n'était pas dans les dépendances.** Sans lui,
`ZoneInfo("Europe/Paris")` lève `ZoneInfoNotFoundError` sur Windows — donc la
journée de trading, les fenêtres, l'entry lock et le flat étaient tous
impossibles à calculer. Le dépôt ne contenait aucune occurrence de `ZoneInfo`
avant cet enrichissement, ce qui explique que le manque soit passé inaperçu.
Ajouté aux dépendances de production avec la justification en commentaire.

Deux défauts de conception ont également été corrigés en cours de route,
révélés par un test de fumée du calendrier : `EUR/USD` n'était tradable à
aucun moment de l'open de Londres (voir D-02), et la session `ASIA` s'arrêtait
à 07h00 alors que la fenêtre asiatique court jusqu'à 09h00 — un trade ouvert
à 08h30 tombait hors session et recevait un time stop faux.

---

## 8 bis. Corrections issues de la relecture du propriétaire

Quatre points ont été relevés à la relecture. Aucun n'était une préférence de
style : tous portaient sur des endroits où le système paraissait sûr sans
l'être.

### 1. L'union des fenêtres ne suffisait pas

L'union (D-02) reste le bon mode — l'intersection interdit le setup phare de
l'open de Londres. Mais elle répond à la question « cette paire est-elle
ouverte ? » alors que la question qui autorise un trade est « cette paire
est-elle ouverte **pour ce trade-là** ? ». À 09h30, `EUR/USD` est tradable
parce que l'euro l'est ; un setup porté par le dollar y empruntait la
légitimité de l'euro, précisément au moment où le spread du dollar est le plus
large.

Trois contrôles de cohérence ferment l'écart, dans `_setup_coherence_reasons` :
la **devise porteuse** doit appartenir à la paire et être dans sa propre
session ; la **session du setup** doit être celle du moment (un setup d'open de
Londres n'a plus de thèse à 17h30) ; le **type de setup** doit figurer au plan
conditionnel du matin (l'y ajouter en cours de journée reviendrait à réécrire
le plan pour le faire coller au marché). Les trois exemples du propriétaire
sont couverts par des tests nommés.

### 2. Le risque final était arrondi, et ne devait pas l'être

D-03 quantifiait le risque final vers le bas sur une échelle fixe : 0,75 %
réduit de moitié par le régulateur donnait **0,25 %** au lieu de 0,375 %. Un
tiers du risque disparaissait dans un arrondi qu'aucun document ne demande, et
la réservation du budget journalier s'en trouvait faussée à chaque réduction du
régulateur.

Les trois paliers de `sheet.md` bornent le risque de **base**. Le risque final
en dérive et garde sa valeur mathématique exacte. `floor_to_final_scale` est
supprimée ; `allowed_final_risk_levels` — un champ de configuration — est
remplacé par `achievable_final_risk_levels`, une propriété **dérivée** des
paliers de base et des coefficients du régulateur, donc impossible à élargir
par configuration. Seule la taille de position est arrondie, aux contraintes du
broker : quantifier des unités est une contrainte réelle, quantifier un
pourcentage est une perte d'information.

### 3. PE-002 : les hard gates de session étaient « visibles mais non évaluables »

C'était le point le plus grave. `evaluate_trade` savait appliquer les onze
contrôles ; `RiskService.evaluate` — seul émetteur du jeton signé — n'avait
aucun paramètre pour les lui transmettre. Sur la chaîne qui autorise réellement
une exécution, `session_gates` valait donc **toujours** `None`.

La correction ne s'est pas arrêtée à « ajouter un paramètre », qui aurait
manqué le problème suivant : un appelant capable de fournir un
`SessionGateContext` complet peut y écrire `watchlist_entry_id`,
`liquidity_tier` ou `is_a_plus_setup` — c'est-à-dire se délivrer lui-même les
autorisations que le contrôle était censé vérifier. Quatre mesures :

- `PersistedSessionContext` **relit en base** watchlist, plan conditionnel,
  statut de journée, brief validé, biais de fond et régulateur, et ces faits
  sont appliqués **par-dessus** ce que l'appelant transmet ;
- le service n'accepte plus qu'un type dédié, `AnalysisFacts` — quatre champs
  qui ne peuvent qu'**ajouter** un refus. La garantie est structurelle : le
  type n'a aucun champ capable d'ouvrir une porte ;
- la **qualité A+** est recalculée par le moteur (`is_a_plus_setup_from`).
  §11.3 la définit de façon déterministe, et c'est le seul attribut qui
  desserre une porte — la laisser déclarer aurait permis à Hermes de s'ouvrir
  le creux de midi, l'après-midi new-yorkaise et la session asiatique ;
- sans source branchée, l'évaluation **refuse** au lieu de s'abstenir. Le
  drapeau `business_context_known` garde un sens dans l'outil MCP, qui
  *informe* Hermes ; sur le chemin de la signature, la seule question est
  d'autoriser ou non, et un Risk Engine qui ne lit pas ce qu'il doit vérifier
  est en panne, pas permissif.

Les trois montages de production (`risk_engine`, `execution_gateway`,
`runtime`) branchent la source ; le `DecisionPipeline` transmet les faits
d'analyse.

### 4. Non-régression et dette bloquante

`tests/regression/test_daytrading_hard_gates.py` (48 tests) couvre les six
situations demandées, sur la chaîne qui signe et non sur le moteur pur. Le
contre-test compte autant que les autres : un jeu de règles qui refuse tout
serait trivialement sûr et parfaitement inutile, donc un vrai trade `EUR/USD` à
l'open de Londres doit rester approuvable.

Le triage PE-001..012 figure au backlog. Trois entrées touchaient les catégories
déclarées bloquantes, toutes résolues :

- **PE-002** — hard gates, ci-dessus ;
- **PE-006** — 13 champs de contexte post-trade existaient dans `TradeFeatures`
  sans colonne dans `trade_features` : ils étaient perdus à l'écriture, en
  silence. `by_weekday` segmentait donc sur un `day_of_week` toujours nul, si
  bien que la segmentation par jour de semaine retombait entièrement sur
  `UNKNOWN` tout en produisant des statistiques d'apparence normale — et le
  régulateur, qui module le risque, mesure sur ces statistiques. Colonnes
  réelles (migration `0015`), mapping aller-retour, test de non-régression ;
- **PE-007** — trois implémentations du contrôle de flat, divergentes sur le
  seuil, l'ancrage et la source du comptage. Le seuil surtout :
  `check_flat_compliance` comparait à la fin de la journée logique (23h00) au
  lieu de l'échéance du flat (22h45), soit **quinze minutes** pendant
  lesquelles une position ouverte violait le flat obligatoire tout en passant
  le contrôle. Une seule implémentation désormais, la journée vérifiée passée
  en paramètre parce qu'aucun défaut n'est correct pour les deux appelants (au
  reset, `at` appartient déjà à la journée suivante).

---

## 9. Résultats

`make ci` vert : ruff, `ruff format --check`, mypy strict, schémas et catalogue
MCP synchronisés, empreintes des neuf documents métier vérifiées, suite
complète — **1969 tests passés, 4 xfailed**.

| Indicateur | Avant | Après |
|---|---|---|
| Tables | 19 | 45 |
| Migrations | 0001-0009 | 0001-0015 |
| Outils MCP | 54 | 72 |
| Moteurs déterministes | 7 | 11 |
| Processus de fond | 3 | 4 |
| Domaines de règles | 5 | 6 |
| Skills Hermes | 12 | 22 |

---

## 10. Limitations

1. **Les trois dépendances externes du socle restent absentes** : connecteur
   Capital.com (P5-006), invocation réelle de Claude Code (P7-001), source
   macro (P6-005). L'enrichissement en ajoute une quatrième catégorie : les
   **taux 2 ans** et le **repricing overnight**, sans lesquels le pricing gap
   et la lecture post-news restent dégradés. Les quatre nouveaux outils macro
   répondent `SOURCE_UNAVAILABLE`, comme les neuf existants.
2. Le **VWAP** dépend d'un tick volume broker dont la fiabilité n'est pas
   établie : le modèle `Candle` n'a qu'un champ `volume`. Le moteur répond
   `VWAP_UNAVAILABLE` plutôt que de calculer sur rien.
3. Les **seuils initiaux** sans source chiffrée sont nombreux (demi-vies,
   seuil de pricing gap, amplitude minimale de réaction, tolérance de retest,
   ratio de buffer de stop, seuils d'alerte marché). Tous sont configurables
   et documentés comme « à calibrer ».
4. Le **régulateur statistique** ne peut rien couper tant qu'aucun estimateur
   d'intervalle n'est injecté : c'est délibéré, l'absence de mesure ne doit
   jamais autoriser une décision durable.
5. Les **15 champs de contexte post-trade** sont dans le contrat mais leur
   persistance complète reste à vérifier bout en bout.
6. La routine tourne en mode dégradé assumé tant que le connecteur broker
   manque : les sondes de santé broker, de spread et de réconciliation sont
   `None`, donc la journée ne s'ouvre pas en `OPEN`.

---

## 11. Procédure de rollback

```bash
git checkout master
git reset --hard pre-enrichissement-daytrading   # code
alembic downgrade 0009                            # schéma
```

Les trades pris sous la version 2 conservent leurs `strategy_versions` : ils
restent lisibles, mais ne sont pas comparables à ceux de la version 1.

---

## 12. Étape suivante

Aucune activation n'est nécessaire : **la stratégie enrichie est déjà celle
qu'exécute le code**. Les modes (`OBSERVE` → `SHADOW` →
`DEMO_MANUAL_APPROVAL` → `DEMO_AUTONOMOUS`) ne concernent que le droit
d'envoyer des ordres, pas le choix de la stratégie.

Le prochain travail réel est le déblocage des dépendances externes, qui
demandent un compte ou une clé plutôt que du code — puis le burn-in démo,
qui appartient à l'exploitant.
