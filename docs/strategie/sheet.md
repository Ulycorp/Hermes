# Risk & Money Management — Hermes Forex Day Trading

## 1. Objectif

Ce document définit la stratégie de **risk management** et de **money management** du système Hermes pour le trading Forex.

Ces règles doivent être appliquées par un **Risk Engine déterministe**, indépendant du LLM.

Hermes peut :

- proposer une opportunité ;
- fournir une direction ;
- fournir une entrée ;
- fournir un stop-loss ;
- fournir un take-profit ;
- fournir le ratio rendement/risque ;
- fournir les scores fondamentaux et techniques ;
- fournir une estimation de qualité du setup.

Hermes ne peut pas :

- dépasser les limites de risque ;
- augmenter librement la taille d’une position ;
- ouvrir un trade supplémentaire après verrouillage de la journée ;
- dépasser le nombre maximum de positions ouvertes ;
- modifier les règles journalières ;
- contourner le Risk Engine.

Le Risk Engine possède toujours le dernier mot.

---

# 2. Principes fondamentaux

La stratégie repose sur cinq règles non négociables :

1. **Risque journalier maximum : 2 % du capital.**
2. **Risque par trade : entre 0,5 % et 1 % maximum.**
3. **Maximum deux nouveaux trades initiés par jour.**
4. **Après un trade gagnant clôturé, aucun nouveau trade ne peut être ouvert pendant la journée.**
5. **Maximum trois positions ouvertes simultanément sur l’ensemble du portefeuille.**

À cela s’ajoute :

```text
2 stop-loss clôturés dans la journée
→ arrêt immédiat de toute nouvelle prise de position
```

---

# 3. Définition du capital de référence

Le budget de risque journalier est calculé à partir de l’**equity de référence de début de journée**.

Exemple :

```text
Equity à 00:00 UTC / heure de reset définie :
100 000 €
```

Alors :

```text
Risque journalier maximal = 2 000 €
```

La valeur de référence doit rester fixe jusqu’au prochain reset journalier.

Le système ne doit pas augmenter son budget de risque dans la journée parce qu’un gain latent apparaît.

---

# 4. Reset journalier

Une heure de reset unique doit être définie pour tout le système.

Exemple recommandé :

```text
00:00 UTC
```

Au reset :

```text
daily_new_trades = 0
daily_closed_wins = 0
daily_closed_losses = 0
daily_realized_risk_loss = 0
daily_new_risk_budget = recalculé
daily_lock = false
```

Les positions encore ouvertes ne sont pas fermées automatiquement.

Elles continuent d’être gérées selon leurs règles initiales.

---

# 5. Risque journalier maximal

La règle principale est :

```text
Daily Risk Budget = 2 % de l’equity de référence
```

Exemple :

```text
Capital = 50 000 €
Budget journalier maximum = 1 000 €
```

Ce budget représente la perte théorique maximale autorisée pour les **nouveaux risques engagés pendant la journée**, sous réserve des règles d’exposition globale.

---

# 6. Risque par trade

Chaque nouveau trade reçoit un budget compris entre :

```text
0,5 %
et
1,0 %
```

du capital de référence.

Le Risk Engine choisit le niveau autorisé selon la qualité du setup.

Il est interdit de dépasser :

```text
1,0 % par trade
```

---

# 7. Niveaux de risque recommandés

Pour garder un système simple et reproductible, trois niveaux sont recommandés.

## 7.1. Risque 0,5 %

Utilisé lorsque :

- le setup est valide ;
- le ratio R/R est proche du minimum de 1,5 ;
- certaines confirmations secondaires sont faibles ;
- le marché présente davantage d’incertitude ;
- l’obstacle structurel est relativement proche ;
- la volatilité est élevée ;
- le contexte fondamental est correct mais pas exceptionnel ;
- plusieurs risques secondaires sont présents sans invalider le trade.

Exemple :

```text
R/R = 1,55
Setup = valide
Qualité = moyenne
Risque = 0,5 %
```

---

## 7.2. Risque 0,75 %

Utilisé lorsque :

- le setup est bon ;
- l’analyse fondamentale et technique sont alignées ;
- le ratio R/R est confortable ;
- les zones sont propres ;
- l’entrée est confirmée ;
- le stop est logique ;
- aucun facteur secondaire important ne dégrade fortement le setup.

Exemple :

```text
R/R = 1,80
Qualité = bonne
Risque = 0,75 %
```

---

## 7.3. Risque 1 %

Réservé aux meilleurs setups.

Conditions possibles :

- forte conviction fondamentale ;
- structure Dow claire ;
- zones multi-timeframes propres ;
- confirmation technique nette ;
- stop structurel robuste ;
- objectif réaliste ;
- faible conflit entre timeframes ;
- volatilité maîtrisée ;
- ratio R/R idéalement proche ou supérieur à 2.

Exemple :

```text
R/R = 2,15
Fondamental = fort
Technique = fort
Setup = très propre
Risque = 1 %
```

Le niveau de 1 % reste un maximum absolu.

---

# 8. Le ratio rendement/risque n’est pas le seul critère de sizing

Le risque autorisé ne doit pas dépendre uniquement du R/R.

Exemple :

```text
R/R = 2,2
```

mais :

```text
forte incertitude macro
zone Weekly proche
volatilité anormale
```

Le trade peut rester à :

```text
0,5 %
```

ou :

```text
NO_TRADE
```

Le Risk Engine doit donc intégrer :

```text
qualité fondamentale
+
qualité technique
+
ratio R/R
+
volatilité
+
corrélations
+
exposition
+
risque événementiel
```

---

# 9. Proposition de score de risque

Exemple de logique :

```text
Trade Quality Score :
0–59   → NO_TRADE
60–74  → risque 0,5 %
75–89  → risque 0,75 %
90–100 → risque jusqu’à 1 %
```

Les seuils exacts doivent être validés par backtest.

Ils ne sont pas considérés comme universellement optimaux.

---

# 10. Calcul de la taille de position

Le Risk Engine calcule la taille à partir de :

```text
Capital
×
Pourcentage de risque
÷
Distance au stop
```

De manière conceptuelle :

```text
Risk Amount = Equity × Risk %
```

Puis :

```text
Position Size =
Risk Amount
/
Stop Distance exprimée en valeur monétaire par unité
```

Exemple :

```text
Capital = 100 000 €
Risque = 0,75 %
Risk Amount = 750 €
```

Si le stop correspond à :

```text
50 pips
```

la taille est calculée pour que :

```text
SL touché ≈ -750 €
```

hors slippage exceptionnel, gap ou frais.

---

# 11. Le stop détermine la taille, jamais l’inverse

La logique correcte est :

```text
Structure
→ Stop
→ Distance au stop
→ Budget de risque
→ Taille de position
```

La logique suivante est interdite :

```text
Taille souhaitée
→ Stop rapproché artificiellement
```

Le stop doit toujours rester derrière une véritable invalidation technique.

---

# 12. Maximum deux nouveaux trades par jour

Hermes ne peut initier que :

```text
2 nouveaux trades maximum par journée
```

Une position conservée depuis la veille ne compte pas comme un nouveau trade du jour.

Exemple :

```text
2 positions ouvertes depuis hier
```

Le jour suivant :

```text
Hermes peut ouvrir 1 nouveau trade
```

car le plafond global de trois positions ouvertes est atteint.

Il ne peut pas en ouvrir deux.

---

# 13. Maximum trois positions ouvertes simultanément

Règle globale :

```text
open_positions <= 3
```

Cette règle inclut :

- positions du jour ;
- positions des jours précédents ;
- positions en swing prolongé ;
- positions partiellement clôturées si une partie reste ouverte.

Si trois positions sont déjà actives :

```text
NO_NEW_TRADE
```

jusqu’à ce qu’au moins une position soit clôturée.

---

# 14. Arrêt après un trade gagnant

Règle :

```text
Si un trade est clôturé gagnant pendant la journée
→ aucune nouvelle position ne peut être initiée ce jour-là
```

Le système passe dans l’état :

```text
DAILY_LOCK_WIN
```

Les positions déjà ouvertes continuent d’être gérées normalement.

Le verrou concerne uniquement :

```text
les nouvelles prises de position
```

---

# 15. Définition d’un trade gagnant

Un trade est considéré gagnant lorsqu’il est clôturé avec un PnL réalisé positif.

Le cas idéal est :

```text
TP atteint
```

Mais si une règle de gestion ferme une position en gain avant le TP :

```text
PnL réalisé > 0
```

cela doit également être considéré comme un trade gagnant et verrouiller la journée, sauf si une règle future explicite distingue ces cas.

La version initiale recommandée reste simple :

```text
tout trade clôturé en gain
→ fin des nouvelles prises de position
```

---

# 16. Premier stop-loss de la journée

Si le premier trade clôturé termine en perte via stop-loss :

```text
daily_closed_losses = 1
```

Hermes peut encore chercher :

```text
1 nouveau trade maximum
```

à condition que :

- le budget de risque restant soit suffisant ;
- le maximum de trois positions ouvertes ne soit pas atteint ;
- le deuxième setup soit indépendant et réellement valide ;
- aucun verrou de sécurité ne soit actif.

---

# 17. Deuxième stop-loss de la journée

Si un deuxième stop-loss est atteint :

```text
daily_closed_losses = 2
```

alors :

```text
DAILY_LOCK_TWO_LOSSES
```

Aucun nouveau trade jusqu’au prochain reset.

---

# 18. Arbre de décision journalier

```text
Début de journée
      ↓
0 trade clôturé
      ↓
Trade 1
      │
      ├── Gain
      │     ↓
      │   STOP DAY
      │
      └── SL
            ↓
        Trade 2 autorisé
            │
            ├── Gain
            │     ↓
            │   STOP DAY
            │
            └── SL
                  ↓
                STOP DAY
```

---

# 19. Cas des trades simultanés

Le système peut avoir plusieurs positions actives en parallèle, mais il doit respecter :

```text
maximum 2 nouveaux trades par jour
maximum 3 positions ouvertes au total
risque journalier maximum 2 %
```

Exemple :

```text
Trade A : risque 1 %
Trade B : risque 1 %
```

Ils peuvent être ouverts le même jour si toutes les règles sont respectées.

Mais :

```text
Trade A : 1 %
Trade B : 1 %
Trade C : interdit
```

car :

```text
nouveaux trades du jour = 2
budget journalier = 2 %
```

---

# 20. Allocation du budget journalier

Le système doit toujours connaître :

```text
Daily Risk Budget
Daily Risk Reserved
Daily Risk Realized
Daily Risk Remaining
```

Exemple :

```text
Capital : 100 000 €
Budget : 2 000 €
```

Trade A :

```text
risque réservé = 750 €
```

Trade B potentiel :

```text
budget restant maximal = 1 250 €
```

mais le risque par trade reste limité à :

```text
1 000 €
```

Donc Trade B :

```text
maximum 1 %
```

---

# 21. Risque réservé par les trades ouverts

Lorsqu’un trade est ouvert, son risque jusqu’au stop doit être considéré comme **réservé**.

Exemple :

```text
Daily budget = 2 %
Trade A ouvert = 1 %
Trade B ouvert = 0,75 %
```

Il reste :

```text
0,25 %
```

Ce montant est inférieur au risque minimum de 0,5 %.

Donc :

```text
aucun nouveau trade
```

même si le nombre maximal de trades n’est pas encore atteint.

---

# 22. Risque restant après un stop-loss

Exemple :

```text
Capital = 100 000 €
Budget journalier = 2 000 €
```

Trade 1 :

```text
Risque = 1 %
= 1 000 €
→ SL
```

Budget de risque journalier restant :

```text
1 000 €
```

Le deuxième trade peut donc risquer :

```text
0,5 %
0,75 %
ou
1 %
```

selon la qualité du setup.

---

# 23. Cas d’un premier trade à 0,5 %

Exemple :

```text
Trade 1
Risque = 0,5 %
→ SL
```

Il reste théoriquement :

```text
1,5 %
```

de budget journalier.

Mais :

```text
risque par trade max = 1 %
```

Le Trade 2 ne peut donc jamais risquer plus de 1 %.

Après ce deuxième trade :

```text
aucun troisième trade
```

même si une partie du budget de 2 % n’a pas été utilisée.

La règle :

```text
2 nouveaux trades max
```

est indépendante du budget restant.

---

# 24. Cas d’un premier trade gagnant

Exemple :

```text
Trade 1
Risque initial = 0,5 %
TP atteint
```

Même si :

```text
daily_new_trades = 1
daily_risk_used < 2 %
```

la règle est :

```text
DAILY_LOCK_WIN
```

Aucun deuxième trade.

L’objectif est d’éviter :

- surtrading ;
- restitution des gains ;
- multiplication des décisions après une réussite ;
- augmentation émotionnelle ou opportuniste de l’exposition.

---

# 25. Positions héritées de la veille

Les positions encore ouvertes au changement de journée continuent d’exister.

Exemple :

```text
Jour J :
2 positions ouvertes
```

Au Jour J+1 :

```text
open_positions = 2
```

Hermes peut ouvrir :

```text
1 nouvelle position maximum
```

car :

```text
max_open_positions = 3
```

Même si la limite journalière autorise théoriquement deux nouveaux trades.

---

# 26. Interaction entre plafond journalier et plafond global

Pour chaque nouvelle proposition :

```text
slots_by_day =
2 - new_trades_today
```

```text
slots_by_portfolio =
3 - open_positions
```

Nombre de nouveaux trades encore possibles :

```text
min(slots_by_day, slots_by_portfolio)
```

Puis il faut encore vérifier :

```text
daily_lock
risk_budget_remaining
correlation_limits
event_risk
```

---

# 27. Risque des positions anciennes

Une position ancienne continue de contribuer au risque global du portefeuille.

Le système doit distinguer :

```text
Daily New Risk Budget
```

et :

```text
Total Portfolio Risk
```

Le plafond de 2 % concerne la stratégie journalière de nouveaux trades.

Mais le portefeuille doit aussi posséder un plafond global indépendant afin d’éviter que trois positions de plusieurs jours accumulent un risque excessif.

Cette limite globale devra être définie explicitement avant passage en réel.

---

# 28. Corrélation entre positions

Trois positions ouvertes ne représentent pas nécessairement trois risques indépendants.

Exemple :

```text
LONG EUR/USD
LONG GBP/USD
SHORT USD/JPY
```

peut créer une forte exposition globale :

```text
SHORT USD
```

Le Risk Engine doit agréger les risques par devise.

Il doit être capable de réduire ou refuser un nouveau trade lorsque :

- plusieurs positions dépendent du même scénario macro ;
- plusieurs positions sont fortement corrélées ;
- le portefeuille concentre excessivement son risque sur une devise.

---

# 29. Risque de groupe

Une règle complémentaire recommandée consiste à calculer :

```text
Currency Exposure
Theme Exposure
Correlation Cluster Exposure
```

Exemple :

```text
EUR/USD long = USD short
GBP/USD long = USD short
AUD/USD long = USD short
```

Le moteur doit comprendre qu’il ne s’agit pas de trois paris totalement indépendants.

---

# 30. Pending orders

Un ordre pending doit réserver du risque dès qu’il peut raisonnablement être exécuté.

Deux options :

## Option stricte recommandée

Dès qu’un ordre est placé :

```text
risk_reserved = true
```

Cela évite que plusieurs ordres soient déclenchés simultanément et dépassent la limite de risque.

## Annulation

Si le pending order expire ou est annulé :

```text
risk_reserved = false
```

Le budget redevient disponible.

---

# 31. Slippage et gaps

Le risque théorique au stop n’est pas une garantie absolue.

Un gap ou un slippage peut produire une perte supérieure.

Le Risk Engine doit donc :

- utiliser une marge de sécurité ;
- surveiller les spreads ;
- éviter certaines fenêtres de faible liquidité ;
- éviter les entrées juste avant certains événements majeurs ;
- journaliser le slippage réel.

---

# 32. Spread maximal

Un trade doit être refusé si :

```text
spread_current > spread_threshold(pair, session)
```

Le seuil doit être relatif à l’historique de la paire.

Un spread anormal augmente directement le risque réel.

---

# 33. Risque événementiel

Avant l’ouverture d’une position, le Risk Engine vérifie :

- CPI ;
- NFP ;
- décisions de banque centrale ;
- conférences de presse ;
- PIB ;
- données majeures ;
- événements géopolitiques critiques.

Le risque de position peut être :

```text
refusé
réduit
ou
reporté
```

selon les règles de la stratégie technique et fondamentale.

---

# 34. Modification du stop après entrée

Hermes ne doit pas éloigner un stop pour éviter une perte.

Règle :

```text
Un stop ne peut jamais être déplacé dans le sens d’une augmentation du risque initial.
```

Il peut éventuellement être :

- maintenu ;
- rapproché ;
- passé au break-even ;
- transformé en trailing stop ;

uniquement selon une stratégie explicitement définie et backtestée.

---

# 35. Augmentation d’une position

La version initiale interdit le pyramiding et l’ajout libre à une position existante.

Donc :

```text
No averaging down
No martingale
No grid
No revenge sizing
```

Toute augmentation future devra être considérée comme un nouveau risque et validée séparément.

---

# 36. Interdiction de la martingale

Après un stop-loss, le risque du trade suivant ne doit jamais être augmenté pour récupérer la perte.

Exemple interdit :

```text
Trade 1 = -0,5 %
Trade 2 = 1,5 %
```

Le maximum reste :

```text
1 %
```

et le niveau choisi dépend uniquement de la qualité du nouveau setup.

---

# 37. Interdiction du revenge trading

Un trade perdant ne constitue jamais une justification suffisante pour lancer rapidement le suivant.

Après un SL, le prochain trade doit :

- être un setup indépendant ;
- passer toute la checklist fondamentale ;
- passer toute la checklist technique ;
- respecter le budget restant ;
- ne pas être une simple tentative de récupération.

---

# 38. États du moteur journalier

Le Risk Engine peut utiliser les états suivants :

```text
ACTIVE
WAITING
LOCKED_WIN
LOCKED_TWO_LOSSES
LOCKED_RISK_BUDGET
LOCKED_MAX_TRADES
LOCKED_MAX_OPEN_POSITIONS
LOCKED_PORTFOLIO_RISK
```

---

# 39. Priorité des règles

Ordre de vérification recommandé :

```text
1. Daily Lock
2. Nombre de nouveaux trades du jour
3. Nombre de positions ouvertes
4. Budget de risque journalier restant
5. Risque global portefeuille
6. Corrélations
7. Événement macro
8. Spread / liquidité
9. Qualité du setup
10. Sizing
11. Autorisation finale
```

---

# 40. Checklist Risk Engine avant ouverture

```text
[ ] Daily lock absent
[ ] Moins de 2 nouveaux trades aujourd’hui
[ ] Moins de 3 positions ouvertes
[ ] Moins de 2 stop-loss clôturés aujourd’hui
[ ] Aucun trade gagnant clôturé aujourd’hui
[ ] Budget de risque journalier disponible
[ ] Risque proposé compris entre 0,5 % et 1 %
[ ] Risque cumulé <= 2 %
[ ] Risque portefeuille acceptable
[ ] Corrélations acceptables
[ ] Exposition par devise acceptable
[ ] Pas de concentration excessive
[ ] Stop valide
[ ] TP valide
[ ] R/R >= 1,5
[ ] Spread acceptable
[ ] Liquidité acceptable
[ ] Risque événementiel acceptable
[ ] Taille calculée depuis le stop
[ ] Slippage buffer pris en compte
[ ] Aucun contournement manuel/LLM
```

---

# 41. Exemple — journée parfaite

Capital :

```text
100 000 €
```

Budget :

```text
2 %
= 2 000 €
```

Trade 1 :

```text
Qualité élevée
Risque = 1 %
= 1 000 €
R/R = 2
TP atteint
```

Résultat :

```text
+2 000 €
```

Puis :

```text
LOCKED_WIN
```

Aucun autre trade ce jour-là.

---

# 42. Exemple — deux pertes

Capital :

```text
100 000 €
```

Trade 1 :

```text
Risque = 1 %
SL = -1 000 €
```

Trade 2 :

```text
Risque = 1 %
SL = -1 000 €
```

Total :

```text
-2 %
```

Puis :

```text
LOCKED_TWO_LOSSES
```

Aucune nouvelle position.

---

# 43. Exemple — deux trades prudents

Trade 1 :

```text
Risque = 0,5 %
SL
```

Trade 2 :

```text
Risque = 0,75 %
SL
```

Résultat journalier :

```text
-1,25 %
```

Malgré un budget théorique restant de :

```text
0,75 %
```

aucun troisième trade n’est autorisé.

Pourquoi :

```text
2 nouveaux trades déjà initiés
+
2 pertes clôturées
```

---

# 44. Exemple — trade gagnant après une perte

Trade 1 :

```text
Risque = 0,5 %
SL
```

Trade 2 :

```text
Risque = 1 %
TP
```

Après la clôture gagnante :

```text
LOCKED_WIN
```

La journée est terminée pour les nouvelles prises de position.

---

# 45. Exemple — positions de la veille

Début de journée :

```text
Position A ouverte
Position B ouverte
```

Donc :

```text
open_positions = 2
```

Hermes identifie deux nouvelles opportunités.

Il ne peut en prendre qu’une :

```text
max_open_positions = 3
```

Même si :

```text
new_trades_today = 0
```

---

# 46. Exemple — budget insuffisant

Budget journalier :

```text
2 %
```

Trade A ouvert :

```text
risque 1 %
```

Trade B ouvert :

```text
risque 0,75 %
```

Reste :

```text
0,25 %
```

Comme le minimum autorisé par trade est :

```text
0,5 %
```

aucun nouveau trade n’est possible.

---

# 47. Machine d’état journalière

```text
START_DAY
   ↓
ACTIVE
   │
   ├── trade gagnant clôturé
   │       ↓
   │   LOCKED_WIN
   │
   ├── 1er SL
   │       ↓
   │     ACTIVE
   │     avec 1 trade restant maximum
   │
   ├── 2e SL
   │       ↓
   │   LOCKED_TWO_LOSSES
   │
   ├── 2 trades initiés
   │       ↓
   │   LOCKED_MAX_TRADES
   │
   └── budget insuffisant
           ↓
       LOCKED_RISK_BUDGET
```

---

# 48. JSON de configuration

Exemple :

```json
{
  "risk_management": {
    "daily_risk_limit_pct": 2.0,
    "trade_risk_min_pct": 0.5,
    "trade_risk_default_pct": 0.75,
    "trade_risk_max_pct": 1.0,
    "max_new_trades_per_day": 2,
    "max_open_positions": 3,
    "max_daily_stop_losses": 2,
    "lock_after_any_closed_win": true,
    "min_reward_risk_ratio": 1.5,
    "target_reward_risk_ratio": 2.0,
    "martingale_allowed": false,
    "averaging_down_allowed": false,
    "pyramiding_allowed": false,
    "risk_engine_override_allowed": false
  }
}
```

---

# 49. Exemple d’état runtime

```json
{
  "date": "2026-08-01",
  "reference_equity": 100000,
  "daily_risk_budget": 2000,
  "daily_risk_reserved": 750,
  "daily_risk_realized_loss": 500,
  "daily_risk_remaining": 750,
  "new_trades_today": 1,
  "closed_wins_today": 0,
  "closed_losses_today": 1,
  "open_positions": 2,
  "daily_lock": false,
  "lock_reason": null
}
```

---

# 50. Requête de trade envoyée par Hermes

Hermes peut produire :

```json
{
  "pair": "EUR_USD",
  "direction": "LONG",
  "entry": 1.0820,
  "stop": 1.0770,
  "target": 1.0920,
  "rr": 2.0,
  "fundamental_score": 88,
  "technical_score": 91,
  "setup_quality": "HIGH"
}
```

Hermes ne transmet pas une taille librement choisie.

---

# 51. Réponse du Risk Engine

Exemple :

```json
{
  "approved": true,
  "risk_pct": 1.0,
  "risk_amount": 1000,
  "position_size": 200000,
  "daily_risk_after_trade": 1.5,
  "open_positions_after_trade": 3,
  "reason": "HIGH_QUALITY_SETUP_WITHIN_LIMITS"
}
```

ou :

```json
{
  "approved": false,
  "reason": "MAX_OPEN_POSITIONS_REACHED"
}
```

---

# 52. Journalisation obligatoire

Chaque décision doit enregistrer :

- timestamp ;
- equity de référence ;
- budget journalier ;
- risque du trade ;
- taille ;
- entrée ;
- stop ;
- TP ;
- R/R ;
- nombre de trades du jour ;
- nombre de positions ouvertes ;
- résultats des trades précédents ;
- corrélations ;
- état du Risk Engine ;
- raison d’acceptation ou de refus.

---

# 53. Analyse statistique

Il faut mesurer séparément les performances des trades risqués à :

```text
0,5 %
0,75 %
1,0 %
```

Afin de vérifier que le moteur de qualité justifie réellement les différences de sizing.

Si les trades classés « 1 % » ne sont pas meilleurs que ceux classés « 0,5 % », la logique de sizing doit être revue.

---

# 54. Backtest du money management

Le backtest doit reproduire exactement :

- ordre chronologique des trades ;
- positions reportées d’un jour à l’autre ;
- budget de risque disponible ;
- verrou après gain ;
- verrou après deux pertes ;
- limite de deux nouveaux trades ;
- limite de trois positions ouvertes ;
- corrélations ;
- slippage ;
- coûts.

Il est insuffisant de backtester chaque trade indépendamment.

---

# 55. Métriques de risk management

Suivre :

- max drawdown ;
- drawdown quotidien ;
- drawdown hebdomadaire ;
- perte moyenne par journée négative ;
- gain moyen par journée positive ;
- nombre de jours verrouillés après un gain ;
- nombre de jours avec 1 SL ;
- nombre de jours avec 2 SL ;
- risque moyen par trade ;
- part de trades à 0,5 / 0,75 / 1 % ;
- exposition moyenne ;
- exposition maximale ;
- nombre moyen de positions simultanées ;
- pertes liées au slippage ;
- performance après premier SL ;
- performance du deuxième trade de la journée.

---

# 56. Validation spécifique du deuxième trade

Le deuxième trade après un premier SL doit être analysé séparément.

Questions :

- le deuxième trade est-il statistiquement rentable ?
- son expectancy est-elle inférieure ?
- faut-il limiter son risque à 0,5 ou 0,75 % ?
- certaines heures ou situations rendent-elles le deuxième trade moins pertinent ?

La règle initiale l’autorise, mais les données pourront conduire à la rendre plus restrictive.

---

# 57. Kill Switch

Le Risk Engine doit posséder un kill switch indépendant.

Déclencheurs possibles :

- incohérence de données ;
- perte de connexion broker ;
- écart de prix anormal ;
- slippage extrême ;
- nombre de positions incohérent ;
- calcul de risque impossible ;
- exposition inconnue ;
- violation d’une règle ;
- drawdown global dépassé.

En cas de kill switch :

```text
NO_NEW_TRADES
```

jusqu’à validation du système.

---

# 58. Principes non négociables

1. Risque journalier maximum = **2 %**.
2. Risque par trade = **0,5 à 1 %**.
3. Risque standard intermédiaire possible = **0,75 %**.
4. Maximum **2 nouveaux trades par jour**.
5. Maximum **3 positions ouvertes simultanément**.
6. Après **un trade gagnant clôturé**, plus aucun nouveau trade ce jour-là.
7. Après **un premier SL**, un deuxième trade reste possible.
8. Après **deux SL**, arrêt immédiat.
9. Le budget restant ne permet jamais un troisième trade.
10. Le stop détermine la taille.
11. Le Risk Engine détermine le pourcentage exact.
12. Aucun risque supérieur à 1 % par trade.
13. Aucun risque cumulé journalier supérieur à 2 %.
14. Aucun martingale.
15. Aucun averaging down.
16. Aucun revenge trading.
17. Aucune augmentation du stop qui accroît le risque.
18. Les positions anciennes comptent dans le plafond de trois positions.
19. Les corrélations doivent être agrégées.
20. Hermes ne peut jamais contourner une règle du Risk Engine.

---

# 59. Résumé opérationnel

```text
Setup validé par Hermes
        ↓
Vérifier Daily Lock
        ↓
< 2 nouveaux trades aujourd’hui ?
        ↓
< 3 positions ouvertes ?
        ↓
Budget journalier restant suffisant ?
        ↓
Corrélations acceptables ?
        ↓
Risque événementiel acceptable ?
        ↓
Attribuer 0,5 / 0,75 / 1 %
        ↓
Calculer taille depuis le stop
        ↓
Vérifier risque cumulé <= 2 %
        ↓
Autoriser ou refuser
```

Après clôture :

```text
Gain
→ LOCKED_WIN
```

```text
1er SL
→ un dernier trade possible
```

```text
2e SL
→ LOCKED_TWO_LOSSES
```

---

# 60. Conclusion

Le système de money management d’Hermes doit être volontairement simple, strict et difficile à contourner.

La logique est :

> **prendre peu de trades, limiter fortement le risque, arrêter la journée après une réussite, tolérer une seconde tentative après une première perte, mais empêcher l’escalade du risque.**

Le rôle d’Hermes est de trouver les opportunités.

Le rôle du Risk Engine est de protéger le capital.

Lorsque les deux sont en désaccord :

```text
Risk Engine > Hermes
```
