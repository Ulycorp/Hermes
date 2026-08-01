# Matrice d'impact — enrichissement day trading

> Livrable de l'étape 1.4 du
> `docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`.
>
> Point de restauration : tag Git `pre-enrichissement-daytrading`, branche de
> travail `feature/enrichissement-strategies-routine`. Baseline enregistrée :
> 1174 tests verts, `make ci` vert, 19 tables, migrations `0001`-`0009`.

---

## Ce que l'enrichissement change, en une phrase

La stratégie ne devient pas une seconde stratégie : elle **absorbe** une
couche intraday. Le fondamental gagne un driver du jour et un moteur
post-news, le technique gagne des niveaux intraday et des fenêtres de
session, et le tout se plie à une routine qui va de 23h00 à 23h00 avec un
flat obligatoire chaque soir.

---

## Conflits avec les règles déjà figées

Ce sont les points où le nouveau document **contredit** le socle. Ils sont
tranchés en faveur du document le plus récent sur le point qu'il traite
explicitement, conformément à l'ordre de résolution.

| Règle du socle | Nouvelle règle | Arbitrage |
|---|---|---|
| Journée = date UTC, reset à heure UTC fixe (`daily_reset_hour_utc`) | Journée = 23h00 → 22h59:59 **Europe/Paris** | Le nouveau document l'impose (§3.4). `RiskEngineConfig.daily_reset_hour_utc` est remplacé par le calendrier ; `business_date_for` délègue. |
| `max_open_positions = 3`, **positions héritées comprises** | Flat obligatoire chaque soir : plus aucune position héritée en fonctionnement normal | Le plafond de 3 reste (sheet §58 non modifié) ; les positions héritées deviennent un **incident**, pas un cas normal. `FLAT_VIOLATION` → kill switch. |
| Risque par trade ∈ {0,5 ; 0,75 ; 1,0}, « aucun intermédiaire » | « Le risque final peut être 0,25 %. Cette valeur devient valide » | Les paliers de **base** restent gelés. Le risque **final** en dérive et garde sa **valeur mathématique exacte** ; seule la taille de position est arrondie, aux contraintes du broker. Voir la décision D-03. |
| Weekly = timeframe de setup, hiérarchie W1/D1/H4/H1 | Weekly = repérage des zones qui bloquent un TP ; setup sur H1, exécution M15 | Le nouveau document l'impose (§8.2). Le Weekly reste calculé, il cesse d'être une base de setup. |
| TP = prochaine structure Daily | TP = prochaine zone intraday atteignable **avant le flat** | Nouvelle contrainte de temps : `estimated_time_to_target` vs `time_to_flat`. |
| Filtre de stop sur ATR du timeframe de setup | Filtre de stop sur **ATR(H1)** | §8.5. |

---

## Décisions d'implémentation

| ID | Ambiguïté | Décision | Motif |
|---|---|---|---|
| D-01 | Le plan crée `services/trading_calendar/`, `services/daily_routine/`, `services/flat_manager/` — le dépôt n'a pas de répertoire `services/` | `engines/calendar/` (pur, déterministe, versionné), `apps/daily_routine/`, `apps/flat_manager/` | L'arborescence de PLAN §3 est appliquée par l'outillage (isort, mypy, Dockerfile). Un sixième répertoire racine aurait cassé les trois. Les noms de classes du plan sont conservés (`TradingCalendarService`). |
| D-02 | Fenêtre d'une paire : union ou intersection des fenêtres de ses deux devises ? | **Union**, configurable via `pair_window_mode`, **complétée par trois contrôles de cohérence** | L'intersection rend `EUR/USD` intradable avant 14h00 et interdit donc le setup phare (rupture du range asiatique à l'open de Londres, §9.7). Mais l'union seule autoriserait un setup dollar à 9h30 en empruntant la fenêtre ouverte par l'euro. L'union dit *que* la paire est ouverte, jamais *pour quel trade* : le Risk Engine vérifie donc en plus que la **devise porteuse** est dans sa propre session, que la **session du setup** est celle du moment, et que le **type de setup** figure au plan conditionnel du matin. |
| D-03 | `risk_final = base × session × friday × statistical` produit 0,375 (0,75 × 0,5), valeur citée nulle part | **Valeur exacte conservée.** L'ensemble atteignable `{0,25 ; 0,375 ; 0,5 ; 0,75 ; 1,0}` est **dérivé** des paliers de base et des coefficients du régulateur, jamais configuré ; seule la taille de position est arrondie | *Décision révisée.* Le premier arbitrage arrondissait vers le bas sur une échelle fixe, ce qui rendait 0,25 % au lieu de 0,375 % : un tiers du risque disparaissait dans un arrondi qu'aucun document ne demande, et la réservation du budget journalier s'en trouvait faussée à chaque réduction du régulateur. « Aucun palier intermédiaire » (sheet §7) borne le risque de **base** ; le risque final en dérive. Quantifier des unités est une contrainte du broker, quantifier un pourcentage est une perte d'information. |
| D-04 | Le vendredi est décrit comme un « cran » et le régulateur comme un « multiplicateur » | Vendredi = descente d'un cran sur l'échelle de base ; Asie = plafond ; régulateur = vrai multiplicateur | C'est la lettre de §11.4 (table explicite), §11.3 (« risque max ») et §11.6 (table de multiplicateurs). |
| D-05 | La configuration est donnée en YAML | `StrategyConfig` en Pydantic figé, valeurs et noms de champs identiques | Le dépôt n'a aucun mécanisme YAML ; en introduire un aurait créé deux sources de vérité. |
| D-06 | `StrategyVersionSet` n'a que trois champs | Ajout de `routine`, avec défaut `0.0.0` | Les trades antérieurs restent lisibles : ils ont été pris sans routine. |
| D-07 | Phase `US_NEWS_BLACKOUT` (14h00-15h15) : blackout global ou seulement USD/CAD ? | Aucune entrée pendant la phase, toutes paires | C'est le nom que le document donne lui-même à la phase (§3.5), et « blackout events > tout setup ». Le blackout **par devise** s'y superpose. |
| D-08 | Domaine des nouvelles règles métier | Nouveau domaine **`ROUTINE-xxx`**, registre exécutable `engines/calendar/rules.py` | Ce ne sont ni des règles fondamentales, ni techniques, ni des plafonds de risque : les ranger ailleurs les rendrait introuvables. |
| D-09 | Les trois documents `update/` | Déplacés dans `docs/strategie/` et `docs/implementation/`, empreintes SHA256 enregistrées, vérifiées en CI | Ce sont des sources de vérité métier : les laisser hors inventaire laisserait la CI valider un système dont la moitié des règles n'est plus tracée. |

---

## Impact par composant

### Calendrier — **nouveau** (`engines/calendar/`)

| | |
|---|---|
| Comportement actuel | Aucun. Zéro occurrence de `ZoneInfo`, `Europe/Paris` ou DST dans le dépôt. |
| Règles ajoutées | ROUTINE-001, 002, 008 à 013, 016, 017, 019, 034, 035 |
| Contrats | `TradingGateEvaluation` |
| Tables | — |
| Tests requis | DST hiver/été, désynchronisation Europe/US, frontière 22h59→23h00, vendredi, fenêtres par paire, blackouts, jour férié |
| Risque | `tzdata` était **absent des dépendances** : `ZoneInfo("Europe/Paris")` échouait. Ajouté. |

### Risk Engine (`engines/risk/`)

| | |
|---|---|
| Comportement actuel | Journée UTC, trois paliers de risque, huit verrous, veto absolu, registre RISK-001..032 |
| Règles conservées | Budget 2 %, 2 trades/jour, 3 positions, win-lock, 2 SL, R/R ≥ 1,5, interdictions absolues, veto absolu, sizing structure→stop→budget→taille |
| Règles ajoutées | Journée logique Paris, cap session asiatique 0,5 %, cran vendredi, veto de fond SOFT/HARD, régulateur 30/40, risque final 0,25 %, 11 contrôles de session, `FLAT_VIOLATION` |
| Règles retirées | `daily_reset_hour_utc` comme source de la journée |
| Contrats | `RiskEngineConfig` (+`calendar`, +`allowed_final_risk_levels`), `RiskRegulatorState`, `SessionGateContext` |
| Tables | `risk_regulator_states` |
| Tests requis | Asie ≤ 0,5 %, vendredi réduit, 0,25 % autorisé et 0,375 refusé, régulateur 30/40, flat violation, fenêtre fermée |

### Fondamental — **nouveau moteur** (`engines/fundamental/`)

| | |
|---|---|
| Comportement actuel | Aucun moteur déterministe : un agent LLM et un MCP macro qui répond `SOURCE_UNAVAILABLE` |
| Règles conservées | Score relatif `PairScore(A/B) = Score(A) − Score(B)`, pricing-gap, fonction de réaction des banques centrales, calibration Brier, validation forward |
| Règles ajoutées | Driver du jour, scores événementiel (36 h) et tactique (168 h), delta-scores, biais de fond en veto, module refuge, CAD/WTI, Chine/CNH, triangulation des crosses, tiers de liquidité |
| Règles retirées du chemin actif | Value/REER intraday, carry comme moteur d'entrée, score structurel multi-semaines |
| Contrats | `FundamentalReportV2`, `CurrencyIntradayScore`, `BackgroundBias`, `PricingGap`, `CrossTriangulation` |
| Tables | `currency_intraday_scores`, `background_biases`, `drivers_of_day` |
| Tests requis | Décroissance, delta, veto, pricing gap, refuge, WTI, Chine, triangulation, calibration |

### Technique (`engines/technical/`, `engines/intraday/`)

| | |
|---|---|
| Comportement actuel | Dow, zones multi-TF, EMA/ATR/RSI/Bollinger, chandeliers, confirmation, R/R, obstacles |
| Règles conservées | Tous les piliers ci-dessus, R/R ≥ 1,5, TP avant obstacle, stop derrière l'invalidation réelle |
| Règles ajoutées | Hiérarchie D1/H4/H1/M15, ATR(H1) pour le stop, régime range, Quality Score décorrélé 25/25/20/30, PDH/PDL, range asiatique, high/low de session, zones H4 nocturnes, VWAP de session, quatre setups intraday, `time_to_flat` |
| Règles retirées du chemin actif | Weekly comme timeframe de setup, cible Daily distante |
| Contrats | `TechnicalSnapshot` (+9 champs), `IntradayLevel`, `IntradayMap`, `SessionVwap`, `IntradaySetupCandidate`, `SessionRange` |
| Tables | `intraday_levels`, `session_ranges`, `session_vwap_snapshots` |
| Tests requis | PDH/PDL, range Asie, breakout/retest, sweep/reclaim, VWAP indisponible, M15, régime range, stop ATR, temps avant flat |

### Post-news — **nouveau** (`engines/postnews/`)

| | |
|---|---|
| Règles ajoutées | Machine d'état à huit états, mesure de réaction devise + taux 2 ans, contradiction prix/taux, niveaux post-news, FOMC sans exécution le soir même |
| Contrats | `MarketReaction`, `PostNewsLevels`, `PostNewsPlan` |
| Tables | `market_reactions`, `post_news_levels`, `event_blackouts` |
| Tests requis | Aucun état intermédiaire n'autorise l'exécution ; blackout hard gate ; FOMC |

### Routine — **nouveau** (`apps/daily_routine/`, `apps/flat_manager/`)

| | |
|---|---|
| Règles ajoutées | Machine à 19 états, Morning Brief obligatoire, watchlist 3-6 verrouillée, plans conditionnels, entry lock, time stop, flat obligatoire, journal, revue hebdomadaire |
| Contrats | `TradingDay`, `DailyRoutineState`, `MorningBrief`, `DailyWatchlist`, `ConditionalPlan`, `TimeStopPolicy`, `FlatOperation`, `DailyPlanReview`, `WeeklyReview` |
| Tables | `trading_days`, `daily_routines`, `asia_session_summaries`, `morning_briefs`, `daily_watchlists`, `watchlist_entries`, `conditional_plans`, `time_stop_policies`, `flat_operations`, `no_trade_decisions`, `daily_plan_reviews`, `weekly_reviews` |
| Tests requis | Brief unique, watchlist 3-6, aucune entrée 08h-09h, midi bloqué, entry lock, flat, journal, revue vendredi |

### Watcher / Event Bus / Scheduler

| | |
|---|---|
| Comportement actuel | 19 `EventType`, table `ROUTING` exhaustive, cron interne |
| Règles ajoutées | ~19 événements temporels, ~10 événements marché, Scheduler piloté par `next_boundary` du calendrier |
| Risque | `set(ROUTING) == set(EventType)` est asserté : **tout nouvel `EventType` sans route casse la CI**. C'est voulu. |

### Hermes / agents / skills / MCP

| | |
|---|---|
| Règles ajoutées | SOUL enrichie, rapports enrichis, 10 skills nouveaux, 19 outils MCP nouveaux |
| Invariant préservé | **Aucun agent ne reçoit de pouvoir d'exécution** (§15.8). Les nouveaux outils sont tous en lecture. |

### Post-trade / statistiques / dashboard

| | |
|---|---|
| Règles ajoutées | 15 champs de contexte par trade, 13 codes de NO_TRADE, métriques segmentées, Ulcer Index, Brier, ablation, A/B confirmation, 17 vues |
| Tables | `session_statistics`, `pair_statistics`, `setup_statistics`, `weekday_statistics`, `calibration_snapshots` |

---

## Procédure de rollback

```bash
git checkout master
git reset --hard pre-enrichissement-daytrading   # code
alembic downgrade 0009                            # schéma
```

Les trades pris sous la version 2 conservent leurs `strategy_versions` : ils
restent lisibles, mais ne sont pas comparables à ceux de la version 1.
