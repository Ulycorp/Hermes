# Fonctionnement complet de la configuration Hermes — Système Forex autonome

## 1. Objectif du document

Ce document décrit le **fonctionnement opérationnel complet** de la configuration Hermes destinée au trading Forex autonome sur VPS.

Il complète le document d’implémentation en expliquant non seulement les composants à créer, mais surtout :

- comment ils interagissent ;
- qui appelle qui ;
- quelles données circulent ;
- à quel moment Hermes est réveillé ;
- comment une opportunité devient un setup ;
- comment un setup devient une décision ;
- comment une décision devient éventuellement un ordre ;
- comment une position est suivie ;
- comment une position clôturée est analysée ;
- comment les enseignements sont réutilisés plus tard ;
- comment le système continue à fonctionner pendant des semaines ou des mois sans supervision permanente.

L’architecture suit une règle centrale :

> **Tous les agents analysent. Hermes décide. Le Risk Engine protège. Le Gateway exécute. Le Watcher surveille. Le Post-Trade Engine apprend.**

---

# 2. Vue d’ensemble

Le système est composé de plusieurs couches distinctes.

```text
┌───────────────────────────────────────────────┐
│               SOURCES EXTERNES                │
│ Marché / Broker / Macro / Banques centrales  │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│            DATA & WATCHER LAYER               │
│ Market Data / Macro Data / Technical Engine   │
│ Watcher / Event Bus / Scheduler               │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│             ANALYTICAL LAYER                  │
│ Fundamental / Technical / Portfolio / Review  │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│          HERMES ORCHESTRATOR                  │
│          UNIQUE DÉCIDEUR MÉTIER               │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│                RISK ENGINE                    │
│             VETO DÉTERMINISTE                 │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│            EXECUTION GATEWAY                  │
│             + BROKER MCP                      │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│                BROKER DEMO                    │
└──────────────────────┬────────────────────────┘
                       │
                       ▼
┌───────────────────────────────────────────────┐
│           POST-TRADE ANALYTICS                │
│ Historique / Lessons / Experience Retrieval   │
└──────────────────────┬────────────────────────┘
                       │
                       └──────────────► Hermes
```

Le système fonctionne principalement **par événements**.

Hermes n’est donc pas censé analyser le marché en boucle en permanence.

---

# 3. Rôle de chaque composant

## 3.1. Hermes Orchestrator

Hermes est le cerveau du système.

Il est le seul composant autorisé à produire une décision métier finale :

```text
TRADE
WAIT
NO_TRADE
HOLD
MODIFY
CLOSE
CANCEL
```

Hermes :

- demande des analyses ;
- collecte les rapports ;
- compare les conclusions ;
- consulte l’état du portefeuille ;
- consulte les risques ;
- consulte les expériences similaires ;
- demande une revue contradictoire ;
- décide ;
- crée les conditions de surveillance ;
- décide si une position doit rester ouverte, être modifiée ou clôturée.

Hermes **ne calcule pas lui-même les indicateurs critiques** et ne contourne jamais le Risk Engine.

---

## 3.2. Fundamental Agent

Le Fundamental Agent applique la stratégie fondamentale.

Il cherche à répondre :

> Quelle devise est fondamentalement plus forte que l’autre et pourquoi ?

Il analyse :

- politique monétaire ;
- taux ;
- inflation ;
- emploi ;
- logement ;
- croissance ;
- banque centrale ;
- flux externes ;
- risque global ;
- positionnement ;
- surprises macro.

Il produit un rapport structuré pour Hermes.

Il ne prend jamais de position.

---

## 3.3. Technical Agent

Le Technical Agent intervient seulement après sélection d’une paire intéressante.

Il répond :

> Le marché offre-t-il maintenant une configuration technique compatible avec le biais fondamental ?

Il exploite les données calculées par le moteur technique :

- Dow ;
- zones ;
- EMA ;
- ATR ;
- RSI ;
- Bollinger ;
- chandeliers ;
- confirmations ;
- R/R.

Il retourne :

```text
VALID
WAIT
INVALID
```

avec les raisons.

---

## 3.4. Portfolio Agent

Le Portfolio Agent observe la situation globale.

Il répond :

- quelles positions sont ouvertes ;
- quelles devises sont déjà sur-exposées ;
- quels trades sont corrélés ;
- quel est le risque latent ;
- quels scénarios se chevauchent ;
- quelle capacité restante existe.

Il sert à éviter qu’un trade soit bon individuellement mais mauvais pour le portefeuille.

---

## 3.5. Review Agent

Le Review Agent cherche volontairement les failles.

Il reçoit le dossier complet et demande :

- qu’est-ce qu’on a oublié ;
- qu’est-ce qui contredit la thèse ;
- le TP est-il bloqué ;
- le setup est-il trop tardif ;
- le fondamental est-il déjà pricé ;
- le risque est-il concentré ;
- une donnée est-elle manquante.

Il classe :

```text
BLOCKING
WARNING
INFO
```

Hermes lit ce rapport avant de décider.

---

## 3.6. Post-Trade Analysis Agent

Après clôture d’une position, il reconstruit le trade complet.

Il ne juge pas uniquement le résultat.

Il distingue :

```text
bonne décision + perte
mauvaise décision + gain
bonne décision + gain
mauvaise décision + perte
```

Il produit un diagnostic détaillé.

---

# 4. Services déterministes

## 4.1. Market Data Service

Il fournit :

- quotes ;
- OHLC ;
- spread ;
- session ;
- historique ;
- état du marché.

Il alimente :

- watcher ;
- technical engine ;
- portfolio ;
- Hermes via MCP.

---

## 4.2. Macro Data Service

Il ingère :

- calendrier ;
- consensus ;
- publication ;
- révisions ;
- taux ;
- banques centrales ;
- séries macro.

Chaque donnée doit être horodatée.

---

## 4.3. Technical Engine

Ce moteur calcule automatiquement :

```text
EMA20
EMA50
EMA200
ATR14
RSI14
Bollinger 20/2
swings
Dow
zones
candlestick patterns
confirmation
R/R
volatility state
extension state
```

Il ne raisonne pas.

Il produit des données fiables pour l’analyse.

---

## 4.4. Zone Engine

Il construit les zones :

```text
Weekly
Daily
H4
H1
```

Pipeline :

```text
swings
→ niveaux
→ regroupement
→ largeur adaptative ATR
→ score
→ confluence multi-timeframe
```

Hermes peut ensuite savoir :

```text
support H4
résistance D1
résistance W1
distance à la zone
force de la zone
```

---

## 4.5. Risk Engine

Le Risk Engine applique les règles de money management.

Il ne donne jamais un signal.

Il répond uniquement :

```text
APPROVED
REJECTED
```

et calcule la taille.

Règles actuelles :

```text
risque journalier max = 2 %
risque par trade = 0,5 à 1 %
max 2 nouveaux trades / jour
max 3 positions ouvertes
1 trade gagnant clôturé → arrêt des nouveaux trades
1 SL → second trade possible
2 SL → arrêt
R/R < 1,5 → refus
```

---

## 4.6. Execution Gateway

Aucun ordre ne va directement d’Hermes au broker.

Pipeline :

```text
Hermes Decision
→ Risk Engine
→ Approval
→ Execution Gateway
→ Broker MCP
→ Broker
```

Le Gateway vérifie :

- autorisation ;
- idempotence ;
- taille ;
- prix ;
- stop ;
- target ;
- expiration.

---

# 5. Watcher

Le Watcher est un service léger qui tourne 24/7.

Il ne consomme pas un LLM.

Il surveille :

```text
prix
zones
breakouts
retests
spread
ATR
Bollinger
clôtures H1/H4/D1
positions
SL
TP
calendrier macro
setup expiration
broker health
data health
```

Son rôle est de détecter :

> Quelque chose vient-il de se produire qui justifie une nouvelle analyse ?

---

# 6. Event Bus

Le système fonctionne autour d’événements.

Exemples :

```text
PRICE_ZONE_ENTERED
ZONE_BROKEN
RETEST_DETECTED
CANDLE_H1_CLOSED
CANDLE_H4_CLOSED
CANDLE_D1_CLOSED
BOLLINGER_SQUEEZE
VOLATILITY_SPIKE
MACRO_RELEASE
CENTRAL_BANK_EVENT
ORDER_FILLED
STOP_HIT
TP_HIT
POSITION_CLOSED
SPREAD_ABNORMAL
SETUP_EXPIRED
BROKER_DISCONNECTED
DATA_FEED_FAILURE
RISK_LIMIT_REACHED
```

Tous les événements sont persistés.

---

# 7. Cycle de démarrage du VPS

Au démarrage :

```text
1. PostgreSQL démarre
2. Event Bus démarre
3. Data services démarrent
4. Technical Engine démarre
5. Zone Engine démarre
6. Risk Engine démarre
7. Broker connector démarre
8. Execution Gateway démarre
9. Watcher démarre
10. Scheduler démarre
11. Hermes démarre
12. Health check global
```

Avant toute activité :

- synchroniser les positions broker ;
- synchroniser les ordres ;
- reconstruire l’état du Risk Engine ;
- restaurer les WatchConditions ;
- vérifier les setups actifs ;
- vérifier les positions héritées ;
- vérifier les événements non traités.

Si incohérence :

```text
KILL_SWITCH
```

---

# 8. Cycle journalier

## 8.1. Reset Risk

À l’heure définie :

```text
nouveau daily risk budget
daily trades = 0
daily wins = 0
daily SL = 0
```

Les positions héritées restent ouvertes.

---

## 8.2. Analyse macro initiale

Le scheduler peut réveiller Hermes avant les sessions principales.

Hermes :

1. consulte calendrier ;
2. identifie les événements ;
3. demande au Fundamental Agent une vue générale ;
4. construit une shortlist de paires.

Exemple :

```text
EUR/USD
GBP/USD
USD/JPY
```

---

# 9. Sélection fondamentale

Pour chaque paire candidate :

```text
Hermes
→ Fundamental Agent
```

Le Fundamental Agent peut déléguer :

```text
Rates
Inflation
Employment
Central Bank
Growth
Housing
Risk Sentiment
```

Chaque sous-agent renvoie son rapport au Fundamental Agent.

Le Fundamental Agent produit un rapport consolidé.

Exemple :

```text
EUR/USD
Bias: BULLISH
Score: 84
Confidence: 0.82
```

Hermes compare les paires.

---

# 10. Passage à l’analyse technique

Hermes ne lance pas une analyse technique complète sur toutes les paires.

Il sélectionne uniquement les candidates intéressantes.

```text
Fondamental valide
→ Technical Agent
```

Le moteur technique calcule :

```text
Dow W1/D1/H4
zones W1/D1/H4/H1
EMA
ATR
RSI
Bollinger
patterns
```

Le Technical Agent interprète.

---

# 11. Cas 1 — Setup inexistant

Exemple :

```text
Fondamental bullish
mais
Daily bearish fort
```

Technical Agent :

```text
INVALID
```

Hermes :

```text
NO_TRADE
```

Fin.

---

# 12. Cas 2 — Setup potentiel mais pas prêt

Exemple :

```text
Fondamental bullish
Daily bullish
H4 pullback
support encore à 30 pips
```

Technical Agent :

```text
WAIT
```

Hermes crée :

```json
{
  "condition": "PRICE_ENTERED_H4_SUPPORT",
  "zone": [1.0780, 1.0800]
}
```

Puis Hermes dort.

---

# 13. Réveil d’Hermes

Le prix arrive dans la zone.

Watcher :

```text
PRICE_ZONE_ENTERED
```

Event Bus :

```text
wake Hermes
```

Hermes recharge :

- setup ;
- fondamental ;
- zones ;
- invalidations ;
- contexte actuel.

Il ne recommence pas toute l’analyse de zéro.

---

# 14. Analyse d’entrée

Hermes demande un refresh technique.

Le Technical Agent vérifie :

```text
zone
Dow
EMA
ATR
RSI
Bollinger
candlestick
confirmation
```

Exemple :

```text
bullish engulfing détecté
confirmation pas encore clôturée
```

Résultat :

```text
WAIT
```

Nouvelle WatchCondition :

```text
CANDLE_H1_CLOSED
```

---

# 15. Confirmation

À la clôture suivante :

```text
CANDLE_H1_CLOSED
```

Hermes est réveillé.

Technical Agent :

```text
confirmation = true
entry = 1.0820
stop = 1.0770
target = 1.0920
R/R = 2.0
```

---

# 16. Portfolio Check

Avant décision :

```text
Hermes
→ Portfolio Agent
```

Le Portfolio Agent indique :

```text
open positions = 1
USD short exposure = medium
risk cluster = acceptable
```

---

# 17. Experience Retrieval

Hermes peut demander :

```text
find_similar_trades()
```

Exemple :

```text
42 trades similaires
expectancy +0.38R
weekly resistance problem: low
```

Ces données enrichissent la décision mais ne remplacent pas la stratégie.

---

# 18. Review

Hermes envoie le dossier au Review Agent.

Le Review Agent peut répondre :

```text
WARNING:
CPI US dans 3h

INFO:
Weekly resistance > 2.5 ATR
```

Hermes décide.

---

# 19. Décision finale

Hermes consolide :

```text
Fondamental
Technique
Portfolio
Historique
Review
```

Puis produit :

```text
TRADE
WAIT
NO_TRADE
```

Si `TRADE`, la décision est persistée.

---

# 20. Validation Risk Engine

Hermes envoie :

```text
TradeProposal
```

Le Risk Engine vérifie :

```text
daily lock
daily risk
trades today
open positions
R/R
portfolio exposure
correlation
event risk
```

Puis attribue :

```text
0,5 %
0,75 %
1 %
```

ou refuse.

---

# 21. Exemple de refus Risk

Hermes :

```text
TRADE
```

Risk Engine :

```text
REJECTED
reason = CLOSED_WIN_ALREADY_TODAY
```

Résultat final :

```text
NO_EXECUTION
```

Hermes ne peut pas bypasser.

---

# 22. Exécution

Si validé :

```text
Approval Token
→ Execution Gateway
→ Broker MCP
```

Le Gateway crée :

- ordre ;
- SL ;
- TP ;
- client_order_id.

Puis attend confirmation broker.

---

# 23. Order Filled

Broker :

```text
ORDER_FILLED
```

Le système crée :

```text
POSITION_OPEN
```

Il persiste :

- prix réel ;
- taille réelle ;
- slippage ;
- stop ;
- target ;
- stratégie ;
- décision ;
- version.

---

# 24. Surveillance d’une position ouverte

Une position ouverte est suivie par :

```text
Watcher
Risk Engine
Portfolio Service
Hermes sur événement
```

Hermes ne tourne pas en continu.

---

# 25. Événements pendant une position

Hermes peut être réveillé si :

```text
MACRO_RELEASE
ZONE_BROKEN
VOLATILITY_SPIKE
SPREAD_ABNORMAL
FUNDAMENTAL_INVALIDATION
```

Hermes peut décider :

```text
HOLD
MODIFY
CLOSE
```

---

# 26. Modification

Une décision `MODIFY` peut concerner :

- stop ;
- target ;
- ordre pending.

Toute modification doit passer :

```text
Hermes
→ Risk Engine
→ Gateway
→ Broker
```

Le stop ne peut jamais être éloigné pour augmenter le risque initial.

---

# 27. Clôture

Une position peut être clôturée par :

```text
TP
SL
manual strategy close
risk event
broker event
```

Le broker émet :

```text
POSITION_CLOSED
```

---

# 28. Verrou journalier

Après clôture :

## Gain

```text
closed_win = true
→ LOCKED_WIN
```

Aucun nouveau trade ce jour.

## Premier SL

```text
closed_losses = 1
```

Un second trade peut être pris.

## Deuxième SL

```text
closed_losses = 2
→ LOCKED_TWO_LOSSES
```

Fin de journée.

---

# 29. Déclenchement Post-Trade

Chaque `POSITION_CLOSED` déclenche automatiquement :

```text
Post-Trade Analysis
```

Le système fige les données.

---

# 30. Reconstruction du trade

Le moteur post-trade récupère :

```text
fundamental report
technical report
zones
setup
Hermes decision
Review report
Risk evaluation
entry
stop
target
price path
events
exit
PnL
```

---

# 31. Analyse post-trade

Le Post-Trade Agent évalue :

```text
Fundamental quality
Technical quality
Entry timing
Stop placement
TP placement
Sizing
Execution
Decision quality
Outcome
```

Exemple :

```text
Outcome = LOSS
Decision quality = 86/100
Entry timing = GOOD
Stop = TOO_TIGHT
Fundamental = CORRECT
```

---

# 32. Leçon candidate

Le système peut créer :

```text
OBSERVATION:
Sur breakout-retest H4 en forte volatilité,
les stops < 0.6 ATR derrière la zone semblent trop serrés.
```

Cette observation n’est pas automatiquement appliquée.

---

# 33. Agrégation des leçons

Quand des trades similaires s’accumulent :

```text
1 trade → observation
10 trades → hypothèse
50 trades → test sérieux
```

Le seuil exact dépend du cas.

Pipeline :

```text
OBSERVATION
→ HYPOTHESIS
→ UNDER_TEST
→ VALIDATED
ou
REJECTED
```

---

# 34. Réutilisation future

Lors d’un futur setup :

```text
Hermes
→ Similar Trades
```

Le moteur peut retourner :

```text
Historique:
31 setups similaires
Expectancy +0.44R
Stop trop serré observé dans 7 cas
```

Hermes utilise cette information comme contexte supplémentaire.

---

# 35. Aucun auto-rewrite des stratégies

Le système n’a jamais le droit de faire :

```text
RSI14 → RSI17 automatiquement
```

ou :

```text
risk 1 % → 1,5 %
```

Les modifications passent par :

```text
lessons
→ backtest
→ walk-forward
→ demo
→ validation
→ nouvelle version
```

---

# 36. Mémoire

Il existe trois formes distinctes de mémoire.

## 36.1. Trading State

Source de vérité :

```text
PostgreSQL
```

## 36.2. Experience Store

Contient :

```text
trades
post-trade reports
lessons
similarity data
```

## 36.3. Hermes Memory

Contient :

- contexte utile ;
- règles comportementales ;
- synthèses ;
- références.

Elle n’est jamais la vérité des positions.

---

# 37. Exemple complet

## Étape A

Macro :

```text
EUR positif
USD négatif
```

Hermes shortlist :

```text
EUR/USD
```

## Étape B

Technique :

```text
Daily bullish
H4 pullback
support H4 à proximité
```

Hermes :

```text
WAIT
```

## Étape C

Watcher :

```text
PRICE_ZONE_ENTERED
```

## Étape D

H1 :

```text
bullish engulfing
```

Hermes :

```text
WAIT CONFIRMATION
```

## Étape E

Bougie suivante :

```text
confirmed
```

## Étape F

Trade :

```text
entry 1.0820
stop 1.0770
TP 1.0920
R/R 2
```

## Étape G

Risk :

```text
risk = 0.75 %
approved
```

## Étape H

Broker :

```text
position opened
```

## Étape I

TP atteint.

```text
+1.5 %
```

## Étape J

Risk Engine :

```text
LOCKED_WIN
```

## Étape K

Post-trade :

```text
Decision quality 91
Fundamental correct
Technical correct
Entry good
Stop good
Target good
```

Le trade rejoint l’historique.

---

# 38. Gestion des erreurs

## Broker indisponible

```text
BROKER_DISCONNECTED
→ no new trade
```

## Data feed incohérent

```text
DATA_FEED_FAILURE
→ no new trade
```

## DB indisponible

```text
KILL_SWITCH
```

## Event dupliqué

Idempotence :

```text
event_id déjà traité
→ ignore
```

## Retry execution

Même `execution_request_id`.

Aucun double ordre.

---

# 39. Reboot VPS avec position ouverte

Au redémarrage :

```text
broker reconciliation
```

Le système récupère :

- positions ;
- stops ;
- targets ;
- ordres ;
- PnL.

Il compare avec la DB.

Si cohérent :

```text
resume monitoring
```

Sinon :

```text
KILL_SWITCH
```

---

# 40. Dashboard

Le dashboard est une couche de supervision.

Il affiche :

```text
Hermes status
Market
Shortlist
Fundamental analyses
Technical setups
Zones
Positions
Risk
PnL
Events
Post-trade reports
Lessons
Health
```

---

# 41. Contrôle humain

L’utilisateur peut :

```text
pause
resume
kill switch
request analysis
cancel setup
request close
```

Mais toute action liée au broker passe toujours par les contrôles Risk/Gateway.

---

# 42. Modes opérationnels

Prévoir :

## OBSERVE

```text
aucun ordre
```

## SHADOW

Hermes décide mais n’exécute pas.

## DEMO_MANUAL_APPROVAL

Hermes propose, humain confirme.

## DEMO_AUTONOMOUS

Exécution automatique sur démo.

## LIVE

Non activé initialement.

---

# 43. Progression recommandée

```text
OBSERVE
→ SHADOW
→ DEMO_MANUAL
→ DEMO_AUTONOMOUS
→ LONG BURN-IN
→ éventuel LIVE futur
```

---

# 44. Gouvernance des décisions

Chaque décision Hermes doit avoir :

```text
decision_id
timestamp
strategy versions
inputs
agent reports
reasons
risks
confidence
decision
```

Il doit être possible de répondre :

> Pourquoi ce trade a-t-il été pris ?

même plusieurs mois plus tard.

---

# 45. Gouvernance des modèles

Le système peut utiliser plusieurs modèles.

Mais :

- watcher = pas de LLM ;
- risk = pas de LLM ;
- technique calculatoire = pas de LLM ;
- sizing = pas de LLM.

LLM réservé à :

```text
raisonnement
synthèse
scénarios
contradictions
interprétation
post-trade
```

---

# 46. Gestion des coûts

Le système minimise les appels :

```text
scheduled refresh
important event
setup event
position event
post-trade
```

Pas de polling LLM.

---

# 47. Permissions

## Fundamental

Read-only.

## Technical

Read-only.

## Portfolio

Read-only.

## Review

Read-only.

## Hermes

Peut créer :

```text
decision
watch condition
trade proposal
close proposal
modify proposal
```

## Risk Engine

Valide/refuse.

## Gateway

Seul write broker.

---

# 48. Relation entre Agents et Hermes

Tous les rapports suivent :

```text
Agent
→ structured report
→ Hermes
```

Aucun échange :

```text
Agent → Broker
```

ou :

```text
Agent → Execution
```

---

# 49. Relation entre post-trade et Hermes

```text
Position closes
→ Post-Trade Agent
→ Report
→ Hermes
→ Lesson Store
```

Hermes peut utiliser la leçon immédiatement comme contexte, mais pas modifier la stratégie.

---

# 50. Principe de décision finale

Avant TRADE :

```text
Fondamental validé
+
Technique validé
+
Portfolio acceptable
+
Review non bloquante
+
Historique consulté si pertinent
+
Hermes convaincu
+
Risk approved
```

---

# 51. NO_TRADE est normal

Le système doit accepter :

```text
0 trade aujourd’hui
```

comme résultat parfaitement valide.

L’objectif n’est pas de remplir un quota.

---

# 52. WAIT est un état actif

`WAIT` signifie :

```text
thèse intéressante
mais condition manquante
```

Le système crée alors une WatchCondition.

Hermes est réveillé uniquement quand nécessaire.

---

# 53. Kill Switch

Le Kill Switch peut bloquer :

```text
new trades
new orders
modifications
```

selon le niveau.

Il doit être indépendant d’Hermes.

---

# 54. Surveillance santé

Le système vérifie :

```text
DB
broker
market feed
macro feed
watcher
event bus
technical engine
risk engine
gateway
Hermes
```

Si un composant essentiel tombe :

```text
NO_NEW_TRADES
```

---

# 55. Audit

Tout est journalisé :

```text
input
output
decision
execution
risk veto
event
error
post-trade
lesson
```

---

# 56. Résumé du fonctionnement global

```text
1. Le système collecte les données.
2. Hermes analyse périodiquement les fondamentaux.
3. Il sélectionne les paires intéressantes.
4. Il lance l’analyse technique.
5. Si le setup n’est pas prêt : WAIT.
6. Le Watcher surveille.
7. Un événement réveille Hermes.
8. Hermes actualise les analyses.
9. Portfolio et Review interviennent.
10. Hermes décide.
11. Le Risk Engine accepte ou refuse.
12. Le Gateway exécute en démo.
13. Le Watcher suit la position.
14. Hermes intervient seulement sur événement.
15. La position clôture.
16. Le Risk Engine met à jour l’état journalier.
17. Le Post-Trade Agent reconstruit et analyse.
18. Une leçon candidate est stockée.
19. Les futurs trades peuvent exploiter l’historique.
20. Les stratégies ne changent qu’après validation formelle.
```

---

# 57. Principe final

Le système doit fonctionner comme une équipe de trading structurée :

```text
Analystes spécialisés
        ↓
Hermes, directeur de décision
        ↓
Risk Engine, contrôle indépendant
        ↓
Execution Gateway, opérateur
        ↓
Broker
        ↓
Post-Trade, contrôle qualité
        ↓
Mémoire d’expérience
        ↓
Hermes
```

Le but est de rendre Hermes autonome sans le rendre incontrôlé.

L’autonomie vient de :

- la surveillance événementielle ;
- la persistance ;
- les agents spécialisés ;
- les analyses structurées ;
- les décisions centralisées ;
- le Risk Engine ;
- les triggers ;
- la reprise après incident ;
- la boucle post-trade.

La sécurité vient de :

- la séparation des responsabilités ;
- le veto Risk Engine ;
- l’absence d’accès direct au broker ;
- le kill switch ;
- l’idempotence ;
- la journalisation ;
- le versionnement ;
- l’interdiction de modifier les stratégies spontanément.

Le système final doit donc être capable de fonctionner de manière autonome pendant de longues périodes tout en restant **déterministe sur le risque, explicable sur les décisions, réversible sur les actions et traçable sur l’intégralité du cycle de vie de chaque trade**.
