# HERMES FOREX — PLAN D’IMPLÉMENTATION TECHNIQUE DÉFINITIF  
## Enrichissement des stratégies fondamentale et technique + instauration de la routine quotidienne

---

# 0. Statut et objectif du document

Ce document remplace les précédents plans relatifs aux modifications day trading.

Il constitue la **spécification d’implémentation technique complète et autonome** destinée à l’agent de développement.

Le système Hermes Forex existe déjà et fonctionne. Il possède notamment :

- Hermes Orchestrator comme unique décideur métier ;
- un Fundamental Agent ;
- un Technical Agent ;
- un Portfolio Agent ;
- un Review Agent ;
- un Post-Trade Agent ;
- un Technical Engine déterministe ;
- un Zone Engine ;
- un Risk Engine ;
- un Watcher ;
- un Event Bus ;
- un Scheduler ;
- des MCP spécialisés ;
- un Execution Gateway ;
- un Broker MCP ;
- une base PostgreSQL ;
- une boucle post-trade et une mémoire d’expérience.

Le travail demandé n’est **ni une nouvelle stratégie**, ni un deuxième profil concurrent.

Le travail consiste à :

> **enrichir directement les stratégies fondamentale et technique déjà implémentées, puis ajouter à cette même configuration la routine quotidienne complète qu’Hermes devra suivre.**

À la fin de l’implémentation, il ne doit exister qu’une seule stratégie active :

```text
stratégie actuelle
+
améliorations fondamentales
+
améliorations techniques intraday
+
routine quotidienne
=
stratégie Hermes enrichie
```

---

# 1. Règle absolue : application immédiate des modifications

Aucun feature flag métier ne doit être créé.

Ne pas ajouter :

```yaml
enabled: false
```

Ne pas créer :

```text
legacy_strategy_active
daytrading_v2_inactive
dual_strategy_mode
```

Ne pas maintenir deux moteurs de décision en parallèle.

La configuration active devient directement :

```yaml
strategy:
  name: hermes_forex_daytrading
  version: 2
```

Dès que les modifications sont développées dans la branche de travail :

- les tests utilisent la stratégie enrichie ;
- les replays utilisent la stratégie enrichie ;
- le mode observation utilise la stratégie enrichie ;
- le mode shadow utilise la stratégie enrichie ;
- le compte démo utilise la stratégie enrichie après validation technique.

L’ancienne version est conservée uniquement sous la forme :

- d’un tag Git ;
- d’un historique de migrations ;
- des versions de stratégie attachées aux anciens trades ;
- d’une procédure de rollback technique.

Elle ne doit pas être exécutable en parallèle comme une seconde stratégie.

---

# 2. Sources métier intégrées dans ce document

Ce plan intègre directement toutes les règles nécessaires à l’implémentation.

L’agent ne doit pas avoir besoin d’un document complémentaire pour comprendre :

- la nouvelle logique fondamentale ;
- la nouvelle logique technique ;
- les horaires ;
- les sessions ;
- les niveaux ;
- les setups ;
- les blackouts ;
- le Morning Brief ;
- la watchlist ;
- le time stop ;
- le flat quotidien ;
- la revue journalière ;
- le régulateur statistique ;
- la revue hebdomadaire.

Les documents métier d’origine restent la référence de validation, mais toutes les règles à coder sont explicitement reprises ici.

---

# 3. Invariants existants à conserver

Les modifications ne doivent jamais remettre en cause les règles suivantes.

## 3.1. Décision

```text
Tous les agents analysent.
Tous les rapports reviennent à Hermes.
Hermes est le seul décideur métier.
```

Les agents ne peuvent jamais :

- ouvrir une position ;
- fermer une position ;
- modifier un stop ;
- modifier un TP ;
- contourner Hermes.

## 3.2. Risque

```text
Hermes décide.
Le Risk Engine autorise ou refuse.
```

Le Risk Engine conserve un veto absolu.

## 3.3. Exécution

```text
Hermes
→ Trade Proposal
→ Risk Engine
→ Approval
→ Execution Gateway
→ Broker MCP
→ Broker
```

Aucun agent ne possède un accès direct en écriture au broker.

## 3.4. Calculs déterministes

Les éléments suivants restent calculés par du code :

- indicateurs ;
- swings ;
- Dow ;
- zones ;
- niveaux intraday ;
- VWAP ;
- ATR ;
- R/R ;
- horaires ;
- blackouts ;
- sizing ;
- limites de risque ;
- statistiques ;
- time stops ;
- deadlines.

## 3.5. Apprentissage

Les observations post-trade ne modifient jamais automatiquement une règle de production.

---

# 4. Résultat fonctionnel cible

La configuration enrichie doit fonctionner selon ce cycle :

```text
23h00 Paris
→ reset de la journée de trading

01h00–07h00
→ sentinelle asiatique

07h00–08h00
→ Morning Brief

08h00–09h00
→ préparation de Londres, aucune entrée

09h00–11h30
→ fenêtre prime Londres

11h30–14h00
→ gestion, aucune entrée sauf setup A+

14h00–15h15
→ blackout et digestion des données US

15h15–17h30
→ fenêtre prime Londres/New York

17h30–20h00
→ gestion, entrée exceptionnelle uniquement

20h00–21h30
→ fenêtre FOMC uniquement les jours concernés

21h30
→ interdiction de toute nouvelle entrée

22h45
→ flat obligatoire

22h45–23h00
→ journal, statistiques et régulateur
```

Le vendredi :

```text
17h00
→ interdiction de toute nouvelle entrée

21h00
→ flat obligatoire

après 21h00
→ revue hebdomadaire
```

Le système tourne en UTC en interne.

Toutes les heures affichées et les règles de journée sont calculées avec :

```text
Europe/Paris
```

Le système ne doit jamais utiliser un offset UTC fixe.

---

# 5. Ordre des grandes étapes d’implémentation

L’agent doit suivre cet ordre :

```text
Étape 1  — Audit ciblé et sauvegarde technique
Étape 2  — Mise à jour directe de la configuration active
Étape 3  — Trading Calendar, sessions, journée logique et DST
Étape 4  — Migration des modèles de données et contrats
Étape 5  — Extension des données marché, macro et intermarket
Étape 6  — Enrichissement complet de l’analyse fondamentale
Étape 7  — Morning Brief, Driver du jour, watchlist et plans
Étape 8  — Enrichissement complet de l’analyse technique
Étape 9  — Carte des niveaux intraday et nouveaux setups
Étape 10 — Protocole blackout et moteur post-news
Étape 11 — Adaptation du Risk Engine
Étape 12 — Routine quotidienne et machine d’état
Étape 13 — Watcher, Scheduler, hooks et Event Bus
Étape 14 — Time Stop, Entry Lock et Flat Manager
Étape 15 — Adaptation d’Hermes, des agents, skills et MCP
Étape 16 — Post-trade, journaux et statistiques
Étape 17 — Régulateur statistique et revue hebdomadaire
Étape 18 — Dashboard, contrôle et alertes
Étape 19 — Tests unitaires, intégration et replays
Étape 20 — Déploiement de la stratégie enrichie en démo
```

Il ne doit pas être nécessaire d’activer ensuite une stratégie V2 : les modifications constituent directement la nouvelle version active du code.

---

# ÉTAPE 1 — AUDIT CIBLÉ ET SAUVEGARDE TECHNIQUE

## 1.1. Objectif

Identifier précisément les composants existants à enrichir et créer un retour arrière technique.

## 1.2. Branche et tag

Créer :

```bash
git checkout -b feature/enrichissement-strategies-routine
git tag pre-enrichissement-daytrading
```

## 1.3. Inventaire obligatoire

Recenser :

```text
Fundamental Engine
Fundamental Agent
Technical Engine
Technical Agent
Zone Engine
Portfolio Engine
Review Agent
Risk Engine
Watcher
Scheduler
Event Bus
Execution Gateway
Position Manager
Post-Trade Engine
Hermes SOUL
Hermes skills
MCP
tables PostgreSQL
contrats Pydantic/JSON
tests existants
```

## 1.4. Matrice de modification

Créer :

```text
docs/migrations/enrichissement-daytrading/impact-matrix.md
```

Pour chaque composant :

```text
comportement actuel
règles conservées
règles ajoutées
règles retirées
contrats touchés
tables touchées
tests requis
```

## 1.5. Baseline

Avant modification :

```bash
make test
make integration-test
make simulation-test
```

Enregistrer :

- commit ;
- schéma DB ;
- couverture ;
- résultats E2E ;
- temps de réponse ;
- versions de stratégie.

## 1.6. Critères de fin

- baseline verte ;
- tag créé ;
- composants concernés identifiés ;
- aucun comportement encore modifié.

---

# ÉTAPE 2 — MISE À JOUR DIRECTE DE LA CONFIGURATION ACTIVE

## 2.1. Objectif

Faire de la stratégie enrichie la seule configuration métier du code modifié.

## 2.2. Configuration

Mettre à jour le fichier principal existant.

Exemple :

```yaml
strategy:
  name: hermes_forex_daytrading
  version: 2

versions:
  fundamental: fundamental_strategy_v2
  technical: technical_strategy_v2
  risk: risk_strategy_v2
  routine: routine_daytrading_v1

time:
  internal_timezone: UTC
  business_timezone: Europe/Paris
  trading_day_reset_local: "23:00"
  global_entry_lock_local: "21:30"
  mandatory_flat_local: "22:45"
  friday_entry_lock_local: "17:00"
  friday_flat_local: "21:00"
```

Ne pas ajouter de champ :

```text
enabled
active_profile
use_new_strategy
fallback_to_v1
```

## 2.3. Versionnement historique

Mettre à jour les champs suivants :

```text
fundamental_strategy_version
technical_strategy_version
risk_strategy_version
routine_version
```

dans :

- analyses ;
- setups ;
- décisions Hermes ;
- évaluations Risk Engine ;
- ordres ;
- positions ;
- rapports post-trade.

Les anciens trades gardent leurs anciennes versions.

Les nouveaux utilisent obligatoirement les versions enrichies.

## 2.4. Comportements à retirer du fonctionnement actif

Retirer du chemin de décision actuel :

- Value/REER comme signal intraday ;
- carry/swap comme moteur d’entrée ;
- score structurel multi-semaines comme moteur principal ;
- conservation normale overnight ;
- Weekly comme timeframe de setup ;
- cible Daily distante incompatible avec le flat ;
- workflow de position héritée comme fonctionnement normal.

Le code de lecture historique peut rester.

## 2.5. Critères de fin

- aucun moteur métier parallèle ;
- tous les nouveaux tests pointent sur V2 ;
- anciens trades encore reproductibles ;
- nouvelle configuration chargée par défaut.

---

# ÉTAPE 3 — TRADING CALENDAR, SESSIONS, JOURNÉE LOGIQUE ET DST

## 3.1. Objectif

Créer une source de vérité temporelle unique utilisée par Hermes, le Risk Engine, le Watcher, le Scheduler et l’Execution Gateway.

## 3.2. Service à créer

```text
services/trading_calendar/
├── service.py
├── trading_day.py
├── sessions.py
├── pair_windows.py
├── event_blackouts.py
├── holidays.py
├── schemas.py
└── tests/
```

## 3.3. API interne

```python
class TradingCalendarService:
    def get_trading_day_id(self, timestamp_utc): ...
    def get_paris_datetime(self, timestamp_utc): ...
    def get_current_phase(self, timestamp_utc): ...
    def get_allowed_entry_windows(self, pair, trading_date): ...
    def evaluate_entry_time(self, pair, timestamp_utc): ...
    def get_entry_lock(self, trading_date): ...
    def get_flat_deadline(self, trading_date): ...
    def is_friday_rule_active(self, timestamp_utc): ...
```

## 3.4. Journée logique

La journée de trading est définie par :

```text
23h00 Paris J-1
→
22h59:59 Paris J
```

Créer :

```text
trading_day_id
```

Exemple :

```text
lundi 22h50 Paris
→ trading_day_id du lundi

lundi 23h05 Paris
→ trading_day_id du mardi
```

Le Risk Engine doit utiliser cette journée logique et non la date UTC brute.

## 3.5. Phases

Créer l’enum :

```text
RESET
ASIA_SENTINEL
MORNING_BRIEF
LONDON_PREOPEN
LONDON_PRIME
MIDDAY
US_NEWS_BLACKOUT
LONDON_NY_OVERLAP
NY_AFTERNOON
FOMC_OBSERVATION
ENTRY_CLOSED
PRE_FLAT
MANDATORY_FLAT
JOURNAL
WEEKLY_REVIEW
CLOSED
```

## 3.6. Fenêtres générales

```yaml
routine:
  reset:
    start: "23:00"

  asia_sentinel:
    start: "01:00"
    end: "07:00"

  morning_brief:
    start: "07:00"
    end: "08:00"

  london_preopen:
    start: "08:00"
    end: "09:00"
    entry_allowed: false

  london_prime:
    start: "09:00"
    end: "11:30"

  midday:
    start: "11:30"
    end: "14:00"

  us_news:
    start: "14:00"
    end: "15:15"

  london_ny_overlap:
    start: "15:15"
    end: "17:30"

  ny_afternoon:
    start: "17:30"
    end: "20:00"

  fomc:
    start: "20:00"
    end: "21:30"

  global_entry_lock:
    start: "21:30"

  mandatory_flat:
    at: "22:45"
```

## 3.7. Fenêtres par groupe de devises

Hard gates :

```text
EUR, GBP, CHF
→ 09h00 à 17h30

USD, CAD
→ 14h00 à 21h30
→ sauf blackouts

JPY, AUD, NZD
→ 01h00 à 09h00
→ puis 09h00 à 17h00

Overlap 14h30–17h30
→ liquidité maximale
→ tous les groupes, hors blackout
```

Pour une paire, calculer les fenêtres selon les deux devises et les règles de liquidité.

## 3.8. Heure d’été

Utiliser exclusivement :

```python
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
```

Interdiction :

```python
utc_offset = 1
```

ou :

```python
utc_offset = 2
```

Les événements économiques utilisent leur timestamp réel en UTC.

## 3.9. Tests obligatoires

- passage hiver/été ;
- passage été/hiver ;
- semaines de désynchronisation Europe/US ;
- vendredi ;
- passage 22h59 → 23h00 ;
- événement US à heure réelle ;
- FOMC ;
- jour férié ;
- redémarrage en milieu de session.

## 3.10. Critères de fin

Aucun autre service ne calcule ses propres horaires Paris.

---

# ÉTAPE 4 — MIGRATION DES MODÈLES DE DONNÉES ET CONTRATS

## 4.1. Objectif

Créer tous les artefacts nécessaires à la stratégie enrichie.

## 4.2. Tables à ajouter

```text
trading_days
daily_routines
asia_session_summaries
morning_briefs
drivers_of_day
currency_intraday_scores
background_biases
daily_watchlists
watchlist_entries
conditional_plans
intraday_levels
session_ranges
session_vwap_snapshots
event_blackouts
market_reactions
post_news_levels
time_stop_policies
flat_operations
no_trade_decisions
daily_plan_reviews
session_statistics
pair_statistics
setup_statistics
weekday_statistics
risk_regulator_states
weekly_reviews
calibration_snapshots
```

## 4.3. `trading_days`

```text
id
trading_date
starts_at_utc
ends_at_utc
status
routine_version
risk_state_id
brief_id
created_at
closed_at
```

## 4.4. `morning_briefs`

```text
id
trading_day_id
asia_summary_id
driver_of_day_id
rates_repricing_json
calendar_snapshot_json
currency_scores_json
background_biases_json
intraday_map_json
watchlist_id
risk_snapshot_json
generated_at
validated_by_hermes_at
```

## 4.5. `drivers_of_day`

```text
id
trading_day_id
driver_type
summary
affected_currencies
affected_pairs
supporting_evidence
contradicting_evidence
confidence
valid_from
expires_at
refresh_triggers
```

Types :

```text
INFLATION
EMPLOYMENT
CENTRAL_BANK
RATES
RISK_ON
RISK_OFF
COMMODITY
CHINA
TECHNICAL_LIQUIDITY
MIXED
NONE
```

## 4.6. `daily_watchlists`

La watchlist validée contient :

```text
3 à 6 paires maximum
```

Champs par entrée :

```text
pair
rank
liquidity_tier
driver_alignment
allowed_sessions
reason
conditional_plan_id
status
```

## 4.7. `conditional_plans`

```text
pair
fundamental_scenario
trigger
expected_reaction
technical_location
allowed_setup_types
invalidation
blackout_constraints
valid_from
expires_at
```

## 4.8. `intraday_levels`

Types :

```text
PDH
PDL
ASIA_HIGH
ASIA_LOW
SESSION_HIGH
SESSION_LOW
H4_OVERNIGHT_SUPPORT
H4_OVERNIGHT_RESISTANCE
SESSION_VWAP
POST_NEWS_HIGH
POST_NEWS_LOW
POST_NEWS_RETEST
LIQUIDITY_POOL
```

## 4.9. `no_trade_decisions`

Un bon refus doit être journalisé.

```text
pair
reason_code
decision_id
market_snapshot_id
trading_phase
counterfactual_tracking_enabled
created_at
```

## 4.10. Contrats Pydantic

Créer ou étendre :

```text
TradingDay
DailyRoutineState
AsiaSessionSummary
MorningBrief
DriverOfDay
CurrencyIntradayScore
BackgroundBias
DailyWatchlist
ConditionalPlan
IntradayLevel
TradingGateEvaluation
MarketReaction
PostNewsPlan
TechnicalSnapshotV2
FundamentalReportV2
RiskEvaluationV2
TimeStopPolicy
FlatOperation
DailyPlanReview
WeeklyReview
```

## 4.11. Compatibilité

Les migrations sont additives lorsque possible.

Ne pas supprimer les champs historiques avant validation complète.

## 4.12. Critères de fin

- migrations testées ;
- anciens trades lisibles ;
- nouveaux contrats stricts ;
- aucune donnée critique stockée sans schéma.

---

# ÉTAPE 5 — EXTENSION DES DONNÉES MARCHÉ, MACRO ET INTERMARKET

## 5.1. Objectif

Fournir les données nécessaires à l’analyse intraday.

## 5.2. Données de taux

Ajouter :

- taux 2 ans ;
- variation overnight ;
- différentiels de taux ;
- pricing de la prochaine décision ;
- évolution des anticipations.

Interfaces :

```text
get_two_year_yield(currency)
get_rate_repricing(currency, since)
get_policy_pricing(currency)
get_rate_differential(currency_a, currency_b)
```

## 5.3. Calendrier macro

Chaque événement doit contenir :

```text
event_id
currency
country
category
tier
scheduled_at_utc
actual
consensus
previous
revision
source
```

Les blackouts se calculent depuis `scheduled_at_utc`.

## 5.4. Données intermarket

Ajouter :

```text
WTI
CNH
indices de risque
éventuellement obligations et indices pertinents
```

Utilisations :

```text
WTI
→ contexte CAD

CNH / données Chine
→ contexte AUD/NZD

risk sentiment
→ JPY/CHF/AUD/NZD/CAD
```

## 5.5. Données techniques intraday

Ajouter :

- tick volume broker ;
- spreads historiques par session ;
- session high/low ;
- prix des deux jambes des crosses ;
- données M15 fiables.

## 5.6. Qualité et fraîcheur

Chaque donnée possède :

```text
source
effective_at
retrieved_at
freshness_seconds
quality_status
```

États :

```text
FRESH
STALE
MISSING
INCONSISTENT
```

Si une donnée critique manque, Hermes reçoit explicitement :

```text
ANALYSIS_DEGRADED
```

## 5.7. Critères de fin

Le Morning Brief peut être construit sans donnée inventée.

---

# ÉTAPE 6 — ENRICHISSEMENT COMPLET DE L’ANALYSE FONDAMENTALE

## 6.1. Principe de fusion

La stratégie fondamentale actuelle n’est pas supprimée.

Elle conserve ses connaissances relatives :

- politique monétaire ;
- inflation ;
- croissance ;
- emploi ;
- logement ;
- conditions financières ;
- risque global ;
- banques centrales ;
- flux externes ;
- matières premières ;
- positionnement.

Mais la priorité de décision intraday devient :

```text
1. Driver du jour
2. Score événementiel
3. Score tactique
4. Delta des scores
5. Biais de fond comme veto
6. Pricing gap
7. Réaction réelle du marché
```

## 6.2. Driver du jour

Question centrale :

> Quelle histoire le marché est-il en train de trader aujourd’hui ?

Créer :

```text
FundamentalDriverEngine
```

Entrées :

- récap Asie ;
- taux 2 ans ;
- repricing overnight ;
- calendrier ;
- publications ;
- banques centrales ;
- risque global ;
- mouvements intermarket ;
- mouvements techniques/liquidité.

Sortie :

```text
driver_type
narrative
affected_currencies
expected_reactions
confidence
contradictions
validity_window
refresh_triggers
```

## 6.3. Deux scores + un veto

Par devise :

### Score événementiel

```text
demi-vie : 1 à 2 jours
rôle : moteur principal
```

Il reflète :

- publication récente ;
- surprise ;
- banque centrale ;
- intervention ;
- événement géopolitique ;
- réaction des taux ;
- réaction de la devise.

### Score tactique

```text
demi-vie : environ 1 semaine
rôle : modulateur
```

Il reflète :

- tendance récente des données ;
- séquence des surprises ;
- trajectoire anticipée des taux ;
- thème macro encore actif.

### Biais de fond

```text
BULLISH
NEUTRAL
BEARISH
```

Mis à jour hebdomadairement.

Il ne déclenche pas le trade.

Il sert de veto :

```text
trade aligné
→ aucun frein

trade opposé + veto SOFT
→ risque de base plafonné à 0,5 %

trade opposé + veto HARD
→ NO_TRADE
```

## 6.4. Delta-score

Stocker :

```text
event_score_delta
tactical_score_delta
pair_score_delta
```

Règle :

```text
un score élevé mais inchangé depuis plusieurs jours
→ pas d’information nouvelle

un score qui change fortement depuis la veille
→ information potentiellement tradable
```

## 6.5. Décroissance

Implémentation déterministe :

```python
decayed = initial_score * exp(-decay_lambda * elapsed_hours)
```

Configurer séparément :

```yaml
fundamental:
  event_half_life_hours: 36
  tactical_half_life_hours: 168
```

Ces valeurs sont des points de départ à calibrer.

## 6.6. Pricing Gap

Conserver le module existant.

Calcul :

```text
vue Hermes sur la trajectoire de taux
-
pricing marché
```

Si l’écart est inférieur au seuil :

```text
NO_EDGE
```

Point de départ :

```text
environ 10 points de base
```

Le seuil doit être configurable.

## 6.7. Fonction de réaction des banques centrales

Conserver et enrichir :

```text
variables actuellement prioritaires
prochaine décision
probabilités de marché
hiérarchie des speakers
réaction historique récente
```

Règle :

```text
seul un speaker Tier 1 modifie le score
hors surprise majeure
```

## 6.8. Module refuge

Créer un module transversal.

```text
RISK_OFF
→ JPY et CHF favorisés

RISK_ON
→ AUD, NZD et CAD favorisés
```

Pour USD :

le Dollar Smile reste un sous-module réservé aux paires USD.

## 6.9. Module CAD / pétrole

```text
WTI monte fortement
→ soutien potentiel CAD
→ pression potentielle sur USD/CAD
```

Le WTI ne déclenche jamais seul une position.

## 6.10. Module Chine

Pour AUD/NZD :

- CNH ;
- PMI Chine ;
- sentiment asiatique ;
- impulsion des matières premières.

## 6.11. Triangulation des crosses

Pour toute paire sans USD :

```text
EUR/JPY
→ analyser EUR/USD
→ analyser USD/JPY

AUD/NZD
→ analyser AUD/USD
→ analyser NZD/USD
```

Sortie :

```text
COHERENT
MIXED
INCOHERENT
UNKNOWN
```

Règle :

```text
INCOHERENT
→ warning fort
ou NO_TRADE
```

## 6.12. Liquidité

Classer les instruments.

### Tier 1

```text
EUR/USD
USD/JPY
GBP/USD
USD/CHF
USD/CAD
AUD/USD
NZD/USD
```

### Tier 2

```text
EUR/GBP
EUR/JPY
GBP/JPY
EUR/AUD
AUD/JPY
autres crosses liquides validées
```

### Tier 3

```text
exotiques
→ exclues
```

## 6.13. Calibration des probabilités

Conserver :

- Brier score ;
- compression de confiance ;
- validation forward.

Exemple :

```text
confiance LLM affichée : 0,90
confiance utilisée pour le sizing : environ 0,65
```

Le Risk Engine ne doit pas utiliser directement une confiance brute non calibrée.

## 6.14. Rapport fondamental enrichi

```json
{
  "pair": "EUR_JPY",
  "driver_of_day": "RISK_OFF",
  "event_score_delta": {
    "EUR": -12,
    "JPY": 24
  },
  "tactical_score_delta": {
    "EUR": -3,
    "JPY": 8
  },
  "background_bias": {
    "EUR": "NEUTRAL",
    "JPY": "BULLISH"
  },
  "background_veto": "NONE",
  "pricing_gap": {},
  "central_bank_context": {},
  "safe_haven_context": "JPY_SUPPORTED",
  "commodity_context": null,
  "china_context": null,
  "cross_triangulation": "COHERENT",
  "confidence_raw": 0.84,
  "confidence_calibrated": 0.64,
  "recommendation": "BEARISH",
  "invalidation_conditions": []
}
```

## 6.15. Critères de fin

La stratégie existante est enrichie sans perdre ses modules utiles.

---

# ÉTAPE 7 — MORNING BRIEF, DRIVER DU JOUR, WATCHLIST ET PLANS

## 7.1. Objectif

Faire du brief de 07h00 le contexte obligatoire de toute décision de la journée.

## 7.2. Workflow du Morning Brief

Entre 07h00 et 08h00 Paris :

```text
1. Récap session asiatique
2. Repricing overnight des taux
3. Driver dominant du jour
4. Calendrier exact + tiers + blackouts
5. Scores événementiels et tactiques
6. Biais de fond
7. Carte des niveaux intraday
8. Watchlist de 3 à 6 paires
9. Plan conditionnel par paire
10. État du Risk Engine
11. Validation finale par Hermes
```

## 7.3. Récap Asie

Inclure :

- JPY ;
- AUD ;
- NZD ;
- CNH ;
- événements ;
- mouvements ;
- range asiatique ;
- zones H4 touchées ;
- interventions ou anomalies.

## 7.4. Driver du jour

Hermes choisit le driver final à partir des rapports.

Le `MorningBriefComposer` peut assembler les informations, mais ne décide pas à la place d’Hermes.

## 7.5. Watchlist

Hermes choisit :

```text
3 à 6 paires maximum
```

Chaque entrée contient :

```text
raison fondamentale
driver
niveau technique attendu
fenêtre autorisée
setup attendu
invalidation
blackout
rang de priorité
```

## 7.6. Verrou de watchlist

La watchlist ne change pas normalement en journée.

Une modification est autorisée uniquement si :

```text
un événement majeur change le driver
```

Créer :

```text
WATCHLIST_CHANGE_REQUESTED
WATCHLIST_CHANGED
```

avec justification.

## 7.7. Plans conditionnels

Exemple :

```text
SI CPI core > consensus
ET taux 2 ans montent
ET EUR/USD casse le PDL
ALORS attendre retest du PDL ou niveau post-news
PUIS demander confirmation H1/M15
```

Un plan doit toujours contenir :

- trigger fondamental ;
- réaction attendue ;
- confirmation de marché ;
- localisation technique ;
- setup autorisé ;
- invalidation ;
- expiration.

## 7.8. Dépendance obligatoire

Toute décision de nouvelle entrée après 08h00 doit référencer :

```text
morning_brief_id
watchlist_entry_id
conditional_plan_id
```

Exception :

événement critique asiatique avant le brief.

## 7.9. Critères de fin

Le brief est complet et validé avant Londres.

---

# ÉTAPE 8 — ENRICHISSEMENT COMPLET DE L’ANALYSE TECHNIQUE

## 8.1. Principe de fusion

Conserver les piliers actuels :

- Dow ;
- zones multi-timeframes ;
- EMA 20/50/200 ;
- ATR 14 ;
- RSI 14 ;
- Bollinger 20/2 ;
- chandeliers ;
- confirmation suivante ;
- R/R minimum 1,5 ;
- TP avant obstacle ;
- stop derrière invalidation réelle.

Ajouter la logique intraday sans remplacer ces piliers.

## 8.2. Hiérarchie des timeframes

```text
Weekly
→ zones majeures capables de bloquer un TP

Daily
→ contexte et obstacles majeurs

H4
→ structure du swing en cours

H1
→ setup principal

M15
→ exécution et confirmation
```

## 8.3. Rôle de M15

M15 peut :

- confirmer un reclaim ;
- confirmer un retest ;
- améliorer le prix d’entrée ;
- réduire naturellement la distance au stop ;
- détecter la fin d’un pullback.

M15 ne peut pas :

- renverser H1/H4 ;
- créer un trade contre le driver ;
- justifier un stop artificiel ;
- contourner une zone Daily/Weekly.

## 8.4. Technical Snapshot

Ajouter :

```text
daily_context
h4_dow_structure
h1_setup_state
m15_execution_state
intraday_levels
session_vwap
range_regime
time_to_entry_lock
time_to_flat
```

## 8.5. ATR H1

Le filtre de stop utilise désormais :

```text
ATR(H1)
```

Règle :

```text
distance du stop > 2,5 à 3 ATR H1
→ WAIT
```

Le seuil reste configurable et doit être testé en sensibilité.

## 8.6. Régime range

Hard gate :

```text
Dow neutre
+
Bollinger Band Width faible
→ NO_TRADE
```

Calculer `Band Width` et son percentile historique.

## 8.7. Bollinger

Conserver son rôle contextuel.

Utilisations :

- squeeze ;
- expansion ;
- pullback vers moyenne ;
- extension excessive ;
- ne pas vendre automatiquement la bande haute ;
- ne pas acheter automatiquement la bande basse.

## 8.8. RSI

Conserver un rôle secondaire :

- éviter le chasing ;
- confirmer le redémarrage du momentum ;
- divergence comme warning ;
- jamais de signal autonome.

## 8.9. Quality Score décorrélé

```text
Tendance      : 25
Localisation  : 25
Timing        : 20
Contexte      : 30
```

Total :

```text
100
```

### Tendance

- Dow ;
- structure H4/H1 ;
- EMA.

### Localisation

- zone ;
- PDH/PDL ;
- range Asie ;
- VWAP ;
- niveau post-news.

### Timing

- chandelier ;
- confirmation ;
- retest ;
- session.

### Contexte

- fondamental ;
- driver ;
- volatilité ;
- spread ;
- blackout ;
- temps restant.

Chaque information ne doit être comptée qu’une seule fois.

## 8.10. Discipline des paramètres

Pour chaque paramètre :

- valeur initiale ;
- plateau de robustesse ;
- test N-1/N/N+1 ;
- version ;
- journalisation.

Si une performance s’effondre à une variation minime :

```text
CURVE_FITTING_WARNING
```

## 8.11. Critères de fin

La technique reste la stratégie initiale enrichie d’une couche intraday.

---

# ÉTAPE 9 — CARTE DES NIVEAUX INTRADAY ET NOUVEAUX SETUPS

## 9.1. Carte quotidienne

Construire chaque matin :

```text
PDH
PDL
Asia High
Asia Low
High/Low session
zones H4 touchées la nuit
VWAP session
zones Daily/Weekly majeures
```

## 9.2. PDH / PDL

Créer :

```python
calculate_previous_day_high_low(pair, trading_day_id)
```

Documenter la frontière de journée retenue.

## 9.3. Range asiatique

```text
01h00 à 08h00 Paris
```

Calculer :

```text
asia_high
asia_low
range_size
range_size_atr
```

Finaliser à 08h00.

## 9.4. High / Low de session

Mettre à jour dynamiquement.

## 9.5. Zones H4 nocturnes

Marquer :

```text
TOUCHED
BROKEN
REJECTED
ACTIVE
```

## 9.6. VWAP de session

Calcul :

```text
Σ(prix × tick volume)
/
Σ(tick volume)
```

Si le tick volume n’est pas fiable :

```text
VWAP_UNAVAILABLE
```

Utilisations :

- pullback en journée directionnelle ;
- filtre d’extension ;
- confluence avec zone.

VWAP ne déclenche jamais seul.

## 9.7. Setup 1 — Asia Range Breakout + Retest

Fenêtre :

```text
09h00–11h00 Paris
```

Conditions :

1. cassure confirmée du range ;
2. clôture hors range ;
3. direction compatible avec le driver ;
4. retest du bord ;
5. maintien du niveau ;
6. spread acceptable ;
7. pas de blackout ;
8. confirmation H1/M15 ;
9. R/R ≥ 1,5.

## 9.8. Setup 2 — Sweep + Reclaim

Conditions :

1. prix dépasse Asia High ou Asia Low ;
2. chasse un pool de liquidité ;
3. clôture de retour dans ou derrière le range ;
4. confirmation suivante ;
5. direction cohérente avec le plan ;
6. stop au-delà de la liquidité.

## 9.9. Setup 3 — Pullback niveau intraday

Niveaux :

- PDH ;
- PDL ;
- zone H4 ;
- VWAP ;
- bord du range ;
- niveau post-news.

## 9.10. Setup 4 — Continuation Asie

Autorisé si :

- mouvement Asie propre ;
- driver aligné ;
- pas d’extension excessive ;
- pullback/retest disponible ;
- fenêtre Europe compatible.

## 9.11. Stop

Formule :

```text
buffer
=
max(
  k × ATR(H1),
  distance nécessaire au-delà du pool de liquidité
)
```

Le stop doit rester derrière l’invalidation réelle.

## 9.12. TP

Le TP vise :

- prochain niveau intraday ;
- pool de liquidité ;
- zone suivante ;
- obstacle réaliste avant flat.

Calculer :

```text
time_to_flat
estimated_time_to_target
```

Si la cible est peu réaliste avant la deadline :

```text
NO_TRADE
```

ou cible ajustée sans dégrader artificiellement le R/R.

## 9.13. Critères de fin

Les nouveaux setups s’ajoutent aux setups existants.

---

# ÉTAPE 10 — PROTOCOLE BLACKOUT ET MOTEUR POST-NEWS

## 10.1. Principe

Hermes ne trade jamais le spike.

Cycle :

```text
T-30 à T-45
→ blackout

T+0
→ publication
→ observation

T+15 à T+45
→ lecture réaction devise + taux 2 ans

ensuite
→ mise à jour driver et plan

entrée
→ uniquement sur pullback/retest technique
```

## 10.2. Politiques initiales

```yaml
event_blackouts:
  US_TIER_1:
    pre_minutes: 30
    post_minutes: 45

  ECB:
    pre_minutes: 30
    post_minutes: 75

  BOE:
    pre_minutes: 45
    post_minutes: 45

  BOC:
    pre_minutes: 45
    post_minutes: 45

  SNB:
    pre_minutes: 45
    post_minutes: 45

  BOJ:
    pre_minutes: 45
    post_minutes: 45

  RBA:
    pre_minutes: 45
    post_minutes: 45
```

Le timestamp réel du calendrier prévaut.

## 10.3. Hard gate

Si une paire contient une devise concernée :

```text
BLACKOUT_ACTIVE
→ reject
```

Même si le setup est parfait.

## 10.4. Machine d’état post-news

```text
PRE_EVENT_BLACKOUT
EVENT_RELEASED
SPIKE_OBSERVATION
REACTION_ANALYSIS
PLAN_UPDATED
WAIT_TECHNICAL_RETEST
READY
EXPIRED
```

## 10.5. Réaction du marché

Mesurer :

- direction devise ;
- direction paire ;
- mouvement taux 2 ans ;
- amplitude ;
- tenue ;
- retracement ;
- contradiction entre prix et taux.

La réaction sert d’estimation de surprise si le consensus fiable manque.

## 10.6. Niveaux post-news

Créer :

```text
post_news_high
post_news_low
impulse_origin
first_retest_level
```

## 10.7. FOMC

Après 19h00 Paris :

```text
aucune nouvelle entrée USD
```

À 20h00 :

- décision ;
- observation.

À 20h30 :

- conférence ;
- analyse textuelle.

À 21h00 :

- réanalyse.

Comportement initial :

```text
pas d’exécution FOMC le même soir
intégration au brief du lendemain
```

## 10.8. Critères de fin

Aucun spike ne peut être exécuté.

---

# ÉTAPE 11 — ADAPTATION DU RISK ENGINE

## 11.1. Règles existantes conservées

```text
risque journalier max = 2 %
risque par trade de base = 0,5 / 0,75 / 1 %
maximum 2 nouveaux trades
maximum 3 positions ouvertes
win-lock
1 SL → deuxième trade possible
2 SL → arrêt
R/R minimum = 1,5
```

## 11.2. Journée logique

Reset :

```text
23h00 Europe/Paris
```

Tous les compteurs utilisent `trading_day_id`.

## 11.3. Session asiatique

```text
risque max = 0,5 %
setup de qualité maximale uniquement
```

Définir `ASIA_A_PLUS` de manière déterministe :

- qualité au-dessus du seuil ;
- driver aligné ;
- biais de fond aligné ;
- aucun warning critique ;
- liquidité suffisante ;
- R/R valide.

## 11.4. Vendredi

Réduction d’un cran :

```text
1,0 % → 0,75 %
0,75 % → 0,5 %
0,5 % → 0,5 %
```

## 11.5. Biais de fond

```text
veto SOFT
→ cap 0,5 %

veto HARD
→ reject
```

## 11.6. Régulateur statistique

États :

```text
NORMAL
REDUCED
STOPPED_REVIEW
```

Multiplicateurs :

```text
NORMAL = 1,0
REDUCED = 0,5
STOPPED_REVIEW = 0
```

Formule :

```text
risk_final
=
base_risk
× session_multiplier
× friday_multiplier
× statistical_multiplier
```

Puis appliquer les caps.

Le risque final peut être :

```text
0,25 %
```

Cette valeur devient valide.

## 11.7. Contrôles supplémentaires

Avant approbation :

```text
phase
fenêtre paire
blackout
tier liquidité
watchlist
plan conditionnel
temps avant entry lock
temps avant flat
biais de fond
triangulation
régulateur
```

## 11.8. Flat

À 23h00 :

```text
open_positions == 0
```

Sinon :

```text
FLAT_VIOLATION
KILL_SWITCH
```

Une position héritée n’est tolérée qu’en incident technique.

## 11.9. Critères de fin

Le Risk Engine applique les nouvelles règles sans intervention LLM.

---

# ÉTAPE 12 — ROUTINE QUOTIDIENNE ET MACHINE D’ÉTAT

## 12.1. Service

Créer :

```text
services/daily_routine/
├── orchestrator.py
├── state_machine.py
├── jobs.py
├── schemas.py
├── repository.py
└── tests/
```

Le service orchestre le temps.

Hermes reste le décideur.

## 12.2. États

```text
CREATED
RESET_CHECKS
ASIA_SENTINEL
BRIEF_BUILDING
BRIEF_VALIDATED
WATCHLIST_LOCKED
LONDON_PREOPEN
LONDON_PRIME
MIDDAY
US_BLACKOUT
OVERLAP
NY_AFTERNOON
FOMC_OBSERVATION
ENTRY_CLOSED
FLATTENING
JOURNALING
WEEKLY_REVIEW
COMPLETED
FAILED
```

## 12.3. 23h00 — Reset

Actions :

```text
reset Risk Engine
recalcul equity
broker health
market feed health
macro feed health
spread health
kill switch health
flat verification
create trading day
```

Si anomalie :

```text
NO_TRADE_DEFAULT
```

## 12.4. 01h00–07h00 — Sentinelle Asie

Watcher sur :

```text
JPY
AUD
NZD
CNH
```

Hermes est réveillé uniquement pour :

- BoJ ;
- RBA ;
- RBNZ ;
- données Australie ;
- PMI Chine ;
- intervention ;
- mouvement exceptionnel.

Tout mouvement alimente le brief.

## 12.5. 07h00–08h00 — Morning Brief

Générer les neuf blocs décrits à l’étape 7.

## 12.6. 08h00–09h00 — Pré-open

```text
AUCUNE ENTRÉE
```

Actions :

- spread ;
- gap ;
- niveaux ;
- plans ;
- pending orders éventuels ;
- risque réservé.

## 12.7. 09h00–11h30 — Londres

Setups :

- breakout/retest Asie ;
- sweep/reclaim ;
- pullback PDH/PDL ;
- pullback H4 ;
- VWAP ;
- continuation Asie.

Préférence :

```text
un trade maximum
```

Ce point peut rester une préférence, les deux trades journaliers demeurant le hard gate.

## 12.8. 11h30–14h00 — Midi

Par défaut :

```text
NO_NEW_ENTRY
```

Exception :

```text
setup A+
```

Définition A+ déterministe.

## 12.9. 14h00–15h15 — Données US

- blackout ;
- publication ;
- observation ;
- réaction ;
- révision du plan ;
- aucune entrée spike.

## 12.10. 15h15–17h30 — Overlap

Fenêtre prime n°2.

Deuxième trade possible selon Risk Engine.

## 12.11. 17h30–20h00 — Après-midi NY

Par défaut :

```text
gestion uniquement
```

Exception :

journée exceptionnelle définie par critères mesurables.

## 12.12. 20h00–21h30 — FOMC

Observation uniquement dans la version initiale enrichie.

## 12.13. 21h30 — Entry Lock

```text
NEW_ENTRIES_CLOSED
```

Risk Engine et Gateway refusent toute nouvelle ouverture.

## 12.14. 22h45 — Flat

Toutes les positions et pending orders doivent être fermés.

## 12.15. 22h45–23h00 — Journal

- trades ;
- NO_TRADE ;
- brief vs réalité ;
- statistiques ;
- régulateur ;
- clôture du jour.

## 12.16. Vendredi

```text
17h00
→ entry lock

21h00
→ flat

après flat
→ revue hebdomadaire
```

## 12.17. Critères de fin

La routine fonctionne sans que l’utilisateur déclenche manuellement les étapes.

---

# ÉTAPE 13 — WATCHER, SCHEDULER, HOOKS ET EVENT BUS

## 13.1. Événements temporels

```text
TRADING_DAY_RESET
ASIA_SENTINEL_STARTED
ASIA_EVENT_DETECTED
ASIA_RANGE_FINALIZED
MORNING_BRIEF_DUE
MORNING_BRIEF_COMPLETED
WATCHLIST_LOCKED
LONDON_PREOPEN_STARTED
LONDON_PRIME_STARTED
MIDDAY_STARTED
US_BLACKOUT_STARTED
MACRO_RELEASED
POST_NEWS_OBSERVATION_COMPLETED
OVERLAP_STARTED
ENTRY_LOCK_REACHED
TIME_STOP_REVIEW_DUE
MANDATORY_FLAT_DUE
DAILY_JOURNAL_DUE
WEEKLY_REVIEW_DUE
```

## 13.2. Événements marché

```text
PDH_TOUCHED
PDL_TOUCHED
ASIA_HIGH_SWEPT
ASIA_LOW_SWEPT
ASIA_RANGE_BROKEN
ASIA_RANGE_RECLAIMED
SESSION_VWAP_TOUCHED
POST_NEWS_LEVEL_RETESTED
SESSION_HIGH_BROKEN
SESSION_LOW_BROKEN
```

## 13.3. Deduplication

Exemple :

```text
ASIA_RANGE_FINALIZED:EUR_USD:2026-08-03
```

## 13.4. Scheduler

Le Scheduler demande au Calendar Service le prochain timestamp UTC.

Ne pas créer un cron UTC fixe correspondant à 07h00 Paris.

## 13.5. Réveil ciblé

Le Watcher transmet :

```text
event
pair
setup_id
changed_fields
market_snapshot_id
```

Il ne réveille pas Hermes sur chaque tick.

## 13.6. Critères de fin

Routine et événements reprennent correctement après reboot.

---

# ÉTAPE 14 — TIME STOP, ENTRY LOCK ET FLAT MANAGER

## 14.1. Time Stop

Ajouter à chaque position :

```text
opened_at
setup_session
session_end_at
max_holding_deadline
mandatory_flat_deadline
```

Formule :

```text
effective_deadline
=
min(
  opened_at + 6 à 8 heures,
  fin de la session du setup,
  flat obligatoire
)
```

## 14.2. Revue time stop

À l’échéance :

```text
Watcher
→ Hermes
```

Question :

> Le trade a-t-il encore une raison d’exister dans sa fenêtre ?

Par défaut :

```text
si non
→ CLOSE
```

Aucune prolongation au-delà du flat.

## 14.3. Flat Manager

Créer :

```text
services/flat_manager/
```

Responsabilités :

- réconcilier ;
- annuler pending orders ;
- fermer les positions ;
- vérifier fills ;
- retry borné ;
- alerter ;
- kill switch si échec.

## 14.4. Séquence quotidienne

```text
21h30
→ blocage nouvelles entrées

22h30
→ pré-réconciliation

22h45
→ fermeture

22h50
→ vérification flat
```

Vendredi :

```text
20h45
→ pré-réconciliation

21h00
→ fermeture
```

## 14.5. Critères de fin

Aucune position normale ne passe la deadline.

---

# ÉTAPE 15 — ADAPTATION D’HERMES, DES AGENTS, SKILLS ET MCP

## 15.1. Hermes SOUL

Ajouter explicitement :

```text
Le Morning Brief est obligatoire.
Le Driver du jour est central.
La watchlist contient 3 à 6 paires.
La watchlist ne change que sur événement majeur.
Hermes ne trade jamais le spike.
Les fenêtres sont des hard gates.
Le flat est obligatoire.
NO_TRADE est préférable au doute.
Tous les agents rapportent à Hermes.
Hermes reste l’unique décideur.
Le Risk Engine conserve son veto.
```

## 15.2. Fundamental Agent

Le rapport doit intégrer :

- driver ;
- delta ;
- biais ;
- veto ;
- pricing gap ;
- banque centrale ;
- refuge ;
- WTI ;
- Chine ;
- triangulation ;
- calibration.

## 15.3. Technical Agent

Le rapport doit intégrer :

- contexte Daily ;
- structure H4 ;
- setup H1 ;
- confirmation M15 ;
- niveaux intraday ;
- VWAP ;
- range Asie ;
- session ;
- temps restant ;
- obstacle ;
- R/R.

## 15.4. Review Agent

Contrôles supplémentaires :

```text
paire dans watchlist
fenêtre valide
blackout
temps avant flat
driver
veto
cross triangulation
liquidité
spread
régulateur
setup intraday
```

## 15.5. Skills à enrichir

```text
forex-fundamental-analysis
forex-technical-analysis
dow-theory
multitimeframe-zones
bollinger-context
candlestick-entry
forex-risk-management
portfolio-management
event-risk
trade-review
post-trade-analysis
trade-journal
```

## 15.6. Skills à ajouter

```text
morning-brief
driver-of-the-day
intraday-level-map
asia-range-setups
session-vwap
post-news-reaction
session-trading-gates
daily-flat-protocol
weekly-trading-review
cross-triangulation
```

## 15.7. MCP à étendre

### Macro Data MCP

```text
get_two_year_yield
get_rate_repricing
get_policy_pricing
get_event_calendar
```

### Market Data MCP

```text
get_session_levels
get_tick_volume
get_session_vwap
get_cross_legs
get_wti_context
get_cnh_context
```

### Technical MCP

```text
get_intraday_map
get_asia_range
get_session_vwap
get_post_news_levels
evaluate_intraday_setup
```

### Risk MCP

```text
get_trading_day_state
get_statistical_regulator
evaluate_session_gate
```

## 15.8. Critères de fin

Aucun agent ne reçoit de nouveau pouvoir d’exécution.

---

# ÉTAPE 16 — POST-TRADE, JOURNAUX ET STATISTIQUES

## 16.1. Champs supplémentaires

Chaque trade enregistre :

```text
trading_day_id
session
trading_phase
day_of_week
driver_of_day
watchlist_rank
setup_type
entry_window
time_to_flat
blackout_distance
VWAP_context
PDH_PDL_context
asia_range_context
post_news_context
time_stop_result
```

## 16.2. Journal des NO_TRADE

Codes :

```text
BLACKOUT
NO_EDGE
RANGE_REGIME
LIQUIDITY_TIER
WINDOW_CLOSED
BACKGROUND_VETO
RR_TOO_LOW
STOP_TOO_LARGE
CROSS_INCOHERENT
RISK_LOCK
NO_CONFIRMATION
TIME_TO_FLAT_INSUFFICIENT
NOT_IN_WATCHLIST
```

## 16.3. Daily Plan Review

Comparer :

- driver prévu / réel ;
- watchlist / paires actives ;
- scénarios prévus / observés ;
- niveaux ;
- entrées manquées ;
- refus utiles ;
- erreurs de routine.

## 16.4. Métriques

```text
expectancy par session
expectancy par paire
expectancy par setup
expectancy par jour de semaine
Ulcer Index
temps sous le plus-haut
win rate hebdomadaire
Brier score
quality score drift
premier trade vs second trade
session Asie
post-news
confirmation M15
```

## 16.5. Ablation

Comparer hors production :

```text
entrée aléatoire dans la fenêtre fondamentale
vs
chaîne technique complète
```

## 16.6. A/B confirmation

Comparer :

```text
avant confirmation
vs
après confirmation
```

Mesurer :

- win rate ;
- expectancy ;
- R/R ;
- fréquence de trades manqués.

## 16.7. Critères de fin

Chaque décision importante est analysable par session et setup.

---

# ÉTAPE 17 — RÉGULATEUR STATISTIQUE ET REVUE HEBDOMADAIRE

## 17.1. Espérance glissante

Calcul en R net :

```text
30 trades
40 trades
```

## 17.2. Significativité

Version initiale :

```text
bootstrap confidence interval
```

Règle :

```text
30 trades
+
borne supérieure < 0
→ risque divisé par 2

40 trades
+
borne supérieure < 0
→ arrêt + revue
```

## 17.3. États

```text
NORMAL
REDUCED
STOPPED_REVIEW
```

## 17.4. Statistiques segmentées

Calculer séparément :

- Asie ;
- Londres ;
- overlap ;
- paires ;
- setups ;
- jours.

Une session ou paire n’est coupée qu’après un échantillon suffisant.

## 17.5. Revue du vendredi

Après flat :

```text
mise à jour biais de fond
performance session
performance paire
performance setup
Brier score
quality drift
incidents
lessons
```

## 17.6. Décisions

```text
KEEP_ACTIVE
REDUCE_RISK
DISABLE_SESSION
DISABLE_PAIR
DISABLE_SETUP
REQUIRE_REVIEW
```

Une décision durable doit être déterministe ou validée humainement.

## 17.7. Critères de fin

Le risque peut être réduit automatiquement sans modifier la stratégie.

---

# ÉTAPE 18 — DASHBOARD, CONTRÔLE ET ALERTES

## 18.1. Vues

```text
Trading Day
Routine
Phase actuelle
Morning Brief
Driver
Watchlist
Plans
Carte intraday
Asia Range
VWAP
Blackouts
Réaction post-news
Risk Regulator
Time Stop
Flat Status
Daily Journal
Weekly Review
```

## 18.2. Timeline

Afficher les heures Paris venant du Calendar Service.

## 18.3. Alertes

Critiques :

```text
BoJ surprise
intervention
broker disconnected
flat failure
position inconnue
risk violation
kill switch
data feed failure
```

L’alerting ne dépend pas d’Hermes.

## 18.4. Actions humaines

```text
force no-trade day
pause session
disable pair
request analysis
request close
acknowledge incident
```

Toutes auditées.

---

# ÉTAPE 19 — TESTS UNITAIRES, INTÉGRATION ET REPLAYS

## 19.1. Principe

Tous les tests utilisent uniquement la stratégie enrichie.

Ne pas tester l’ancienne stratégie comme version active.

## 19.2. Tests temporels

- DST ;
- vendredi ;
- reset 23h ;
- entry lock 21h30 ;
- flat 22h45 ;
- US/EU désynchronisés.

## 19.3. Tests fondamentaux

- décroissance ;
- delta ;
- veto ;
- pricing gap ;
- refuge ;
- WTI ;
- Chine ;
- triangulation ;
- calibration.

## 19.4. Tests techniques

- PDH/PDL ;
- range Asie ;
- breakout/retest ;
- sweep/reclaim ;
- VWAP ;
- M15 ;
- range gate ;
- stop ATR ;
- temps avant flat.

## 19.5. Tests routine

- brief unique ;
- watchlist 3–6 ;
- aucune entrée 08h–09h ;
- midi bloqué ;
- blackout ;
- overlap ;
- entry lock ;
- flat ;
- journal ;
- revue vendredi.

## 19.6. Tests Risk Engine

- Asie 0,5 max ;
- vendredi réduit ;
- 0,25 autorisé ;
- régulateur ;
- 30/40 trades ;
- flat violation ;
- fenêtre fermée.

## 19.7. Replays

Journées :

```text
CPI
NFP
BCE
FOMC
BoJ
RBA
range
tendance
vendredi
disconnect avant flat
```

## 19.8. E2E

```text
23h reset
→ Asie
→ brief
→ watchlist
→ setup Londres
→ décision Hermes
→ Risk
→ broker démo
→ gestion
→ flat
→ journal
```

## 19.9. Critères de fin

Aucune violation déterministe.

---

# ÉTAPE 20 — DÉPLOIEMENT DE LA STRATÉGIE ENRICHIE EN DÉMO

## 20.1. Important

Il n’existe aucune phase d’activation de la stratégie.

La stratégie enrichie est déjà celle exécutée par le code.

Les modes concernent uniquement le droit d’envoyer des ordres.

## 20.2. Mode Observation

La stratégie enrichie :

- construit le brief ;
- crée la watchlist ;
- détecte les setups ;
- produit les décisions ;
- n’envoie aucun ordre.

## 20.3. Mode Shadow

La stratégie enrichie calcule :

- entrées ;
- stops ;
- TP ;
- sorties ;
- résultats hypothétiques.

Toujours aucun ordre réel/démo.

## 20.4. Mode Démo avec validation

La même stratégie enrichie envoie des propositions nécessitant confirmation humaine.

## 20.5. Mode Démo autonome

La même stratégie enrichie exécute automatiquement.

Début conseillé :

```text
Tier 1
Londres
Overlap
pas de FOMC même soir
```

Puis extension progressive à l’Asie et Tier 2.

## 20.6. Retour immédiat en observation si

```text
position après flat
entrée pendant blackout
entrée hors fenêtre
double ordre
erreur DST
mauvais trading_day_id
risque supérieur au cap
watchlist contournée
```

---

# 6. Ordre de contrôle avant chaque entrée

```text
1. Kill switch
2. Compte démo
3. Santé système
4. Trading day
5. Entry lock
6. Phase
7. Blackout
8. Liquidité
9. Watchlist
10. Plan conditionnel
11. Daily locks
12. Régulateur
13. Cap session
14. Biais de fond
15. Triangulation
16. Hard gates techniques
17. Portfolio
18. Décision Hermes
19. Risk approval
20. Execution Gateway
```

Hermes reste l’unique décideur métier.

Les règles déterministes peuvent bloquer son exécution.

---

# 7. Definition of Done globale

L’implémentation est terminée lorsque :

1. une seule stratégie active existe ;
2. aucune feature flag métier n’est présente ;
3. les améliorations enrichissent les moteurs existants ;
4. UTC/Paris/DST sont centralisés ;
5. le reset fonctionne à 23h00 Paris ;
6. le Morning Brief est produit entre 07h00 et 08h00 ;
7. le driver du jour est identifié ;
8. les scores événementiels et tactiques sont mis à jour ;
9. le biais de fond agit comme veto ;
10. la watchlist contient 3 à 6 paires ;
11. les plans conditionnels sont persistés ;
12. la carte intraday est construite ;
13. PDH/PDL et range Asie fonctionnent ;
14. le VWAP de session fonctionne ;
15. les crosses sont triangulées ;
16. les exotiques sont refusées ;
17. les nouveaux setups sont intégrés ;
18. le spike post-news est interdit ;
19. les fenêtres sont des hard gates ;
20. le Risk Engine applique les caps ;
21. le régulateur 30/40 fonctionne ;
22. le time stop fonctionne ;
23. le flat quotidien est garanti ;
24. le vendredi est traité spécifiquement ;
25. les NO_TRADE sont journalisés ;
26. les statistiques par session/pair/setup/jour existent ;
27. la revue hebdomadaire est générée ;
28. tous les agents rapportent à Hermes ;
29. Hermes reste l’unique décideur ;
30. l’intégralité du cycle passe les replays.

---

# 8. Livrables attendus après chaque étape

L’agent doit produire :

```text
- fichiers créés ;
- fichiers modifiés ;
- règles existantes conservées ;
- règles ajoutées ;
- règles retirées ;
- migrations ;
- contrats ;
- tests ;
- résultats ;
- limitations ;
- procédure de rollback ;
- étape suivante.
```

---

# 9. Instruction finale à l’agent

Ne pas créer un nouveau système à côté de l’ancien.

Ne pas introduire un interrupteur d’activation de stratégie.

Ne pas demander une activation ultérieure.

Dès le développement :

```text
la stratégie testée
=
la stratégie enrichie
```

Le chemin correct est :

```text
modifier la stratégie actuelle
→ tester la stratégie enrichie
→ replay de la stratégie enrichie
→ observer la stratégie enrichie
→ shadow de la stratégie enrichie
→ démo de la stratégie enrichie
```

Le résultat final doit être :

> **une seule configuration Hermes cohérente, dans laquelle l’analyse fondamentale existante est enrichie par le driver du jour, les scores événementiels, la réaction post-news et les modules intermarket ; l’analyse technique existante est enrichie par les niveaux intraday, le range asiatique, le VWAP, M15 et les fenêtres de session ; et Hermes suit automatiquement une routine stricte de 23h00 à 23h00 avec flat obligatoire chaque soir.**
