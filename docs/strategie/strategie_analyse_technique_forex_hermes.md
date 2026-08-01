# Stratégie d’analyse technique Forex pour le système Hermes

## 1. Objectif

Cette stratégie intervient **après l’analyse fondamentale**. Le fondamental sélectionne les paires intéressantes, fournit le biais directionnel, l’horizon et les invalidations macro. L’analyse technique sert ensuite à déterminer si le marché offre réellement une configuration exploitable, à définir l’entrée, le stop-loss, le take-profit et à décider entre `TRADE`, `WAIT` et `NO_TRADE`.

La méthode doit être simple, reproductible, multi-timeframe, généralisable aux principales paires Forex et limitée à un petit nombre d’outils complémentaires.

Les deux piliers centraux sont :

1. **Théorie de Dow** : structure et direction du marché.
2. **Zones multi-timeframes** : supports, résistances, pivots et obstacles susceptibles de provoquer une réaction du prix.

Les indicateurs servent ensuite de filtres de tendance, volatilité, momentum et exécution.

---

## 2. Chaîne de décision

```text
Analyse fondamentale
        ↓
Paire + biais directionnel + horizon
        ↓
Dow multi-timeframe
        ↓
Zones multi-timeframes
        ↓
Tendance / EMA
        ↓
Volatilité / ATR
        ↓
Momentum / RSI
        ↓
Bollinger si pertinent
        ↓
Setup
        ↓
Zone d’entrée
        ↓
Pattern chandelier
        ↓
Bougie de confirmation
        ↓
Stop + TP + R/R
        ↓
TRADE / WAIT / NO_TRADE
        ↓
Risk Engine
```

L’analyse technique ne doit pas créer une direction indépendante qui contredirait arbitrairement le fondamental.

---

## 3. Timeframes standard

La méthode de référence est :

- **Weekly** : contexte supérieur, zones majeures, tendance de fond.
- **Daily** : structure principale, zones importantes, espace disponible.
- **H4** : setup principal, pullback, consolidation, breakout, retest.
- **H1** : réaction sur zone, chandelier, confirmation et déclenchement.

Un timeframe inférieur peut être utilisé uniquement pour améliorer l’exécution, sans modifier la thèse principale.

---

## 4. Pilier 1 — Théorie de Dow

Hermes identifie les swings et classe la structure :

- **HH + HL** : structure haussière.
- **LH + LL** : structure baissière.
- absence de progression claire : range ou structure neutre.

Les ruptures de structure sont utilisées pour détecter :

- continuation ;
- affaiblissement ;
- transition ;
- retournement potentiel.

La structure du prix est prioritaire sur les indicateurs.

### Détection automatisable des swings

Une règle déterministe peut être utilisée :

```text
Swing High =
plus haut supérieur aux N bougies précédentes
et aux N bougies suivantes

Swing Low =
plus bas inférieur aux N bougies précédentes
et aux N bougies suivantes
```

Le paramètre `N`, la distance minimale en ATR et la prominence du swing doivent être validés par backtest afin d’éviter de classer chaque micro-mouvement comme un swing important.

---

## 5. Pilier 2 — Zones multi-timeframes

Hermes doit construire automatiquement une carte des zones pertinentes sur :

```text
Weekly → Daily → H4 → H1
```

Les zones sont des **intervalles de prix**, pas des lignes exactes.

### Types de zones

Hermes doit identifier :

- supports ;
- résistances ;
- anciens supports devenus résistances ;
- anciennes résistances devenues supports ;
- swing highs / swing lows significatifs ;
- zones de consolidation ;
- zones de breakout ;
- zones de retest ;
- zones ayant déclenché une impulsion importante ;
- niveaux visibles sur plusieurs timeframes.

### Construction des zones

Une méthode possible :

1. détecter les swings ;
2. collecter les niveaux historiques significatifs ;
3. regrouper les niveaux proches ;
4. créer une zone de prix ;
5. ajuster sa largeur selon l’ATR du timeframe ;
6. attribuer un score de qualité.

Exemple :

```text
zone_buffer = k × ATR
```

Le coefficient `k` doit être validé expérimentalement.

### Score d’une zone

Le score peut intégrer :

- timeframe ;
- nombre de réactions ;
- force des réactions ;
- récence ;
- confluence multi-timeframe ;
- amplitude de l’impulsion ayant suivi la zone ;
- historique support/résistance.

Hiérarchie générale :

```text
Weekly > Daily > H4 > H1
```

Une zone Weekly peut donc bloquer un TP pourtant valide en Daily ou H4.

---

## 6. Vérification obligatoire de l’espace jusqu’au TP

Avant chaque prise de position, Hermes doit vérifier :

> Existe-t-il une zone structurelle importante entre l’entrée et l’objectif ?

Si une résistance Weekly ou Daily se trouve avant le TP prévu sur un long, Hermes doit :

- réduire le TP avant la zone ;
- attendre la cassure puis un éventuel retest ;
- passer le setup en `WAIT` ;
- ou conclure `NO_TRADE` si le nouveau ratio rendement/risque devient insuffisant.

Même logique pour un short avec les supports.

---

## 7. Indicateurs retenus

La stratégie doit volontairement rester compacte.

### EMA 20

Rôle :

- dynamique récente ;
- vitesse du mouvement ;
- contextualisation des pullbacks.

### EMA 50

Rôle :

- tendance intermédiaire ;
- support/résistance dynamique ;
- zone de pullback potentielle dans une tendance.

### EMA 200

Rôle :

- régime long terme ;
- contexte de fond ;
- filtre contre certaines prises de position agressives à contre-tendance.

Les EMA ne remplacent jamais Dow.

### ATR 14

Rôle :

- mesurer la volatilité ;
- normaliser la largeur des zones ;
- calibrer le buffer du stop ;
- détecter volatilité faible, normale, élevée ou extrême ;
- détecter les mouvements déjà trop étendus.

L’ATR ne donne jamais la direction.

### RSI 14

Le RSI n’est **pas** une stratégie autonome.

Il sert uniquement à :

1. détecter une entrée trop tardive après une forte extension ;
2. observer un retour du momentum après un pullback ;
3. signaler certaines divergences comme avertissement.

Règles interdites comme logique autonome :

```text
RSI < 30 = BUY
RSI > 70 = SELL
```

Une divergence RSI seule ne peut pas inverser une thèse fondamentale et structurelle forte.

### MACD

Le MACD peut être utilisé comme information secondaire de momentum, mais il n’est pas indispensable.

Il doit être supprimé si les tests d’ablation montrent qu’il est redondant avec :

- structure ;
- EMA ;
- RSI.

### Bandes de Bollinger

Configuration initiale :

```text
SMA 20
± 2 écarts-types
```

Elles sont un filtre contextuel et peuvent produire un signal optionnel important, mais ne sont **pas obligatoires** pour chaque trade.

### Volume / tick volume

Le spot Forex ne possède pas de volume centralisé unique. Un tick volume peut être utilisé si la source est suffisamment représentative, mais il ne doit pas être un hard gate sans validation.

### VWAP

Peut être utile en intraday si les données sont adaptées, mais il n’est pas retenu comme pilier obligatoire de la stratégie universelle.

---

## 8. Utilisation des EMA

Une configuration haussière forte peut ressembler à :

```text
Prix > EMA20
EMA20 > EMA50
EMA50 > EMA200
```

Une configuration baissière forte est l’inverse.

Mais cet alignement parfait n’est pas obligatoire si Dow et les zones donnent une structure suffisamment claire.

La hiérarchie reste :

```text
Dow > Zones > EMA
```

---

## 9. Utilisation de l’ATR

### Volatilité

Hermes classe la volatilité :

```text
LOW
NORMAL
HIGH
EXTREME
```

par comparaison avec l’historique récent de la même paire et du même timeframe.

### Stop

Un stop ne doit jamais être fixé arbitrairement à un nombre identique de pips sur toutes les paires.

Pour un long :

```text
stop = invalidation_structurelle - buffer_ATR
```

Pour un short :

```text
stop = invalidation_structurelle + buffer_ATR
```

### Extension

Si le prix est déjà trop éloigné de sa zone d’entrée ou de sa dynamique normale en multiples d’ATR, Hermes peut passer en `WAIT` afin d’éviter de poursuivre le prix.

---

## 10. Stratégie RSI

Le RSI intervient comme filtre secondaire.

### Cas 1 — entrée tardive

Si la direction est correcte mais que le prix vient déjà de produire une extension très forte avec momentum extrême, Hermes peut attendre un pullback.

### Cas 2 — retour du momentum

Sur un long :

```text
pullback
→ RSI ralentit
→ RSI repart à la hausse
```

Le setup gagne en qualité.

### Cas 3 — divergence

Une divergence contre le scénario :

- réduit le score de qualité ;
- peut déclencher une analyse supplémentaire ;
- ne provoque pas automatiquement une inversion.

---

## 11. Stratégie Bollinger

Les bandes de Bollinger ont trois fonctions principales.

### 11.1. Ne pas trader artificiellement à contre-courant

Si :

```text
Dow haussier
+ tendance forte
+ prix marche le long de la bande supérieure
```

le fait que le prix touche la bande haute ne constitue pas un signal de vente.

Même logique en tendance baissière le long de la bande inférieure.

### 11.2. Détection de compression — Bollinger Squeeze

Hermes peut mesurer le `Bollinger Band Width`.

Une compression :

```text
Band Width ↓
```

suivie d’une expansion :

```text
Band Width ↑ rapidement
```

peut devenir un catalyseur important si la cassure :

- suit le biais fondamental ;
- suit Dow ;
- casse une vraie zone ;
- possède un espace suffisant jusqu’au prochain obstacle.

### 11.3. Pullback sur zone

Dans une tendance haussière :

```text
pullback vers support
+ retour vers bande médiane ou basse
+ structure intacte
```

peut renforcer le setup.

Bollinger reste optionnel : l’absence de signal Bollinger ne suffit pas à invalider un setup structurel fort.

---

## 12. Figures de chandeliers

Les patterns de bougies sont utilisés uniquement comme couche d’exécution.

Une figure située **sur une zone pertinente** a beaucoup plus de valeur qu’une figure apparaissant au milieu de nulle part.

### Patterns retenus

- avalement haussier ;
- avalement baissier ;
- pin bar / rejection candle ;
- marteau ;
- shooting star ;
- morning star / evening star uniquement si leur valeur est confirmée par les tests.

Le système ne doit pas intégrer des dizaines de figures rares et difficiles à généraliser.

---

## 13. Bougie de confirmation

Une figure de retournement ou de continuation ne déclenche pas immédiatement un trade.

Exemple long :

```text
support H4
+ avalement haussier H1
```

Hermes attend la bougie suivante.

La confirmation peut demander :

- maintien au-dessus de la zone ;
- clôture haussière ;
- dépassement du sommet de la bougie signal ;
- absence d’invalidation immédiate.

Si la bougie suivante détruit le pattern :

```text
WAIT
```

ou :

```text
NO_TRADE
```

selon le contexte.

---

## 14. Setups principaux

La stratégie se concentre sur quatre configurations.

### 14.1. Pullback dans tendance

Exemple long :

```text
biais fondamental haussier
+ Dow haussier
+ retour sur zone
+ tendance intacte
+ volatilité acceptable
+ réaction haussière
+ pattern
+ confirmation
```

### 14.2. Breakout confirmé

```text
zone de résistance
+ cassure dans le sens fondamental
+ clôture hors zone
+ structure cohérente
```

Hermes doit ensuite vérifier l’extension et la prochaine zone.

### 14.3. Breakout + retest

Setup privilégié :

```text
résistance cassée
→ retour sur l’ancienne résistance
→ zone tient comme support
→ réaction
→ pattern
→ confirmation
```

### 14.4. Continuation après consolidation

```text
tendance existante
+ consolidation
+ structure intacte
+ squeeze Bollinger possible
+ cassure dans le sens du biais
```

---

## 15. Hard Gates

Certaines règles sont bloquantes et ne peuvent jamais être compensées par un bon score.

### Gate 1 — Fondamental

Le biais fondamental est toujours valide.

### Gate 2 — Structure

Dow n’est pas clairement contraire au scénario.

### Gate 3 — Zones

Les zones Weekly, Daily, H4 et H1 pertinentes ont été vérifiées.

### Gate 4 — Espace

Aucune zone majeure ne rend le TP irréaliste.

### Gate 5 — Setup

Un setup reconnu existe réellement.

### Gate 6 — Stop

Le stop correspond à une invalidation structurelle.

### Gate 7 — TP

Le TP correspond à un niveau techniquement crédible.

### Gate 8 — Ratio rendement/risque

```text
R/R ≥ 1,5
```

obligatoire.

### Gate 9 — Événement macro

Pas d’événement critique imminent incompatible avec la stratégie.

### Gate 10 — Liquidité

Spread et liquidité acceptables.

### Gate 11 — Portefeuille

Exposition totale et corrélations acceptables pour le Risk Engine.

---

## 16. Ratio rendement/risque

Formule :

```text
R/R =
distance entrée → TP
/
distance entrée → stop-loss
```

Règle stricte :

```text
R/R < 1,5
→ NO_TRADE
```

```text
R/R ≥ 1,5
→ admissible
```

Objectif privilégié :

```text
≈ 2R ou plus
```

lorsque la structure du marché le permet.

Hermes ne doit jamais :

- éloigner artificiellement le TP ;
- rapprocher artificiellement le stop ;

dans le seul but d’obtenir 1,5R.

---

## 17. Stop-loss

Le stop doit répondre à :

> À quel niveau le scénario technique devient-il faux ?

Approche recommandée :

```text
invalidation structurelle
+ buffer de volatilité ATR
```

Pour un long :

```text
stop = swing_low ou bas de zone - k × ATR
```

Pour un short :

```text
stop = swing_high ou haut de zone + k × ATR
```

Le coefficient `k` doit être validé par backtest.

---

## 18. Take-profit

Le TP doit être basé sur :

- prochaines zones structurelles ;
- espace disponible ;
- résistance/support des timeframes supérieurs ;
- ratio rendement/risque ;
- potentiel de continuation.

Un TP ne doit normalement pas être placé derrière une grosse zone Weekly si cette zone constitue le premier obstacle sérieux.

Le système privilégie d’abord un TP simple et backtestable. Les sorties partielles et trailing stops pourront être testés séparément.

---

## 19. Checklist technique complète

Avant toute entrée, Hermes doit vérifier :

```text
[ ] Biais fondamental toujours valide
[ ] Structure Dow compatible
[ ] Weekly analysé
[ ] Daily analysé
[ ] H4 analysé
[ ] H1 analysé
[ ] Zones majeures détectées
[ ] Aucune zone majeure ne bloque le TP
[ ] Tendance compatible
[ ] EMA cohérentes
[ ] Momentum acceptable
[ ] RSI non problématique
[ ] Volatilité ATR acceptable
[ ] Prix non excessivement étendu
[ ] Bollinger compatible si pertinent
[ ] Setup clairement identifié
[ ] Prix sur une zone d’entrée pertinente
[ ] Pattern chandelier valide
[ ] Bougie suivante de confirmation
[ ] Stop derrière une invalidation réelle
[ ] Buffer ATR cohérent
[ ] TP avant un obstacle structurel pertinent
[ ] R/R ≥ 1,5
[ ] Objectif proche de 2R lorsque possible
[ ] Spread acceptable
[ ] Liquidité acceptable
[ ] Pas d’annonce macro critique imminente
[ ] Corrélations vérifiées
[ ] Exposition portefeuille vérifiée
[ ] Setup non expiré
[ ] Aucune contradiction majeure entre timeframes
```

---

## 20. TRADE / WAIT / NO_TRADE

### TRADE

Toutes les conditions bloquantes sont validées et le signal d’entrée est confirmé.

### WAIT

La thèse reste valide, mais il manque par exemple :

- arrivée sur la zone ;
- retest ;
- figure de chandelier ;
- bougie de confirmation ;
- cassure ;
- amélioration du R/R ;
- passage d’un événement macro imminent.

### NO_TRADE

Exemples :

- fondamental invalidé ;
- structure contraire ;
- zone Weekly bloque l’objectif ;
- R/R < 1,5 ;
- stop sans logique structurelle ;
- TP artificiel ;
- volatilité extrême ;
- spread anormal ;
- setup expiré ;
- données insuffisantes.

---

## 21. Hard Gates + Quality Score

La décision doit combiner :

```text
Hard Gates
+
Quality Score
```

Un hard gate ne peut jamais être compensé.

Exemple :

```text
R/R = 1,2
Quality Score = 95/100
```

Décision :

```text
NO_TRADE
```

### Exemple de score indicatif

```text
Structure Dow       20
Zones               20
Tendance            10
Volatilité          10
Momentum            10
Setup               10
Price action        10
Bollinger            5
Multi-timeframe      5
----------------------
Total               100
```

Ces pondérations sont des valeurs de départ à tester, pas des constantes universelles.

---

## 22. Exemple de trade long valide

```text
Fondamental : EUR/USD haussier
Weekly : pas de résistance immédiate
Daily : Dow haussier
H4 : pullback sur support
EMA50 : confluence
ATR : normal
RSI : momentum repart
Bollinger : retour depuis la bande basse
H1 : avalement haussier
Bougie suivante : confirmation
Stop : sous swing low + buffer ATR
TP : avant résistance Daily
R/R : 1,87
```

Décision :

```text
TRADE
```

---

## 23. Exemple WAIT

```text
Fondamental : haussier
Dow : haussier
Zone : valide
Bollinger : compatible
```

mais :

```text
pas de rejet
pas de pattern
pas de bougie de confirmation
```

Décision :

```text
WAIT
```

---

## 24. Exemple NO_TRADE à cause d’une zone Weekly

```text
Entrée : 1.0800
Stop : 1.0750
TP initial : 1.0900
```

Mais :

```text
Résistance Weekly : 1.0845 – 1.0860
```

Le TP réaliste avant la résistance fait tomber le ratio à :

```text
0,9R
```

Décision :

```text
NO_TRADE
```

---

## 25. Watcher léger

Le watcher n’est pas un LLM.

Il surveille en permanence :

- prix ;
- entrée dans une zone ;
- breakout ;
- retest ;
- clôture d’une bougie ;
- stop ;
- TP ;
- spread ;
- ATR ;
- Bollinger Band Width ;
- expiration du setup ;
- calendrier macro ;
- invalidation fondamentale.

Exemples de triggers :

```text
PRICE_ENTERED_H4_SUPPORT
BREAKOUT_CONFIRMED
RETEST_STARTED
H1_BULLISH_ENGULFING_DETECTED
CONFIRMATION_CANDLE_CLOSED
WEEKLY_ZONE_REACHED
RR_FELL_BELOW_1_5
SPREAD_ABNORMAL
SETUP_EXPIRED
```

Le watcher réveille Hermes uniquement lorsqu’un nouvel événement nécessite une réanalyse.

---

## 26. Format de sortie machine-readable

Exemple :

```json
{
  "pair": "EUR_USD",
  "fundamental_bias": "BULLISH",
  "decision": "WAIT",
  "technical_regime": "UPTREND",
  "dow": {
    "weekly": "BULLISH",
    "daily": "BULLISH",
    "h4": "PULLBACK",
    "h1": "NEUTRAL"
  },
  "zones": {
    "entry_zone": {
      "timeframe": "H4",
      "low": 1.0780,
      "high": 1.0800
    },
    "next_resistance": {
      "timeframe": "D1",
      "low": 1.0910,
      "high": 1.0940
    }
  },
  "ema": {
    "ema20": 1.0812,
    "ema50": 1.0794,
    "ema200": 1.0715
  },
  "atr": {
    "timeframe": "H1",
    "value": 0.0011,
    "state": "NORMAL"
  },
  "rsi": {
    "value": 54.2,
    "state": "RECOVERING"
  },
  "bollinger": {
    "state": "NORMAL",
    "signal": "NONE"
  },
  "candlestick": {
    "pattern": "BULLISH_ENGULFING",
    "confirmed": false
  },
  "entry": null,
  "stop": null,
  "target": null,
  "rr": null,
  "checklist": {
    "fundamental_valid": true,
    "dow_valid": true,
    "zones_valid": true,
    "setup_valid": true,
    "confirmation_valid": false,
    "rr_valid": false
  },
  "expires_at": null
}
```

---

## 27. Interface avec le Risk Engine

Hermes fournit uniquement :

- paire ;
- direction ;
- entrée ;
- stop ;
- target ;
- ratio R/R ;
- qualité du setup ;
- confiance fondamentale ;
- confiance technique.

Le **Risk Engine** décide ensuite :

- taille ;
- risque monétaire ;
- levier ;
- exposition totale ;
- corrélation ;
- autorisation finale.

Hermes ne peut jamais augmenter lui-même le risque ni contourner une limite du Risk Engine.

---

## 28. Corrélations et exposition

Exemple :

```text
LONG EUR/USD
LONG GBP/USD
SHORT USD/JPY
```

Les trois positions peuvent représenter une forte exposition `SHORT USD`.

Le Risk Engine doit donc agréger l’exposition par devise et non considérer les paires comme trois risques totalement indépendants.

---

## 29. Expiration des setups

Chaque setup doit contenir :

```text
created_at
expires_at
refresh_triggers
```

Un setup devient invalide ou doit être réanalysé si :

- la zone casse ;
- la structure change ;
- trop de bougies passent ;
- un nouvel événement fondamental apparaît ;
- la volatilité change fortement ;
- le ratio R/R devient inférieur à 1,5.

---

## 30. Backtest et validation

Le backtest doit être causal :

```text
biais fondamental connu à T
+
données techniques connues à T
+
pattern à T
+
confirmation à T+1
+
entrée après confirmation
```

Aucune donnée future ne doit être utilisée.

Il faut comparer séparément :

```text
Fondamental seul
Technique seul
Fondamental + Technique
```

L’objectif est de vérifier la valeur incrémentale réelle du filtre technique.

---

## 31. Tests d’ablation

Tester notamment :

```text
sans RSI
sans Bollinger
sans EMA
sans chandeliers
sans confirmation
sans zones Weekly
sans ATR
sans MACD
```

Un composant qui n’améliore pas la robustesse doit pouvoir être supprimé.

---

## 32. Paramètres initiaux

Paramètres de départ possibles :

```text
EMA 20
EMA 50
EMA 200
ATR 14
RSI 14
Bollinger 20 / 2
```

Ils ne sont pas considérés comme optimaux tant qu’ils n’ont pas été validés.

La stratégie doit rester robuste à de petites variations de paramètres.

---

## 33. Métriques à suivre

- expectancy ;
- profit factor ;
- Sharpe ;
- Sortino ;
- max drawdown ;
- win rate ;
- payoff ratio ;
- R moyen ;
- MAE ;
- MFE ;
- turnover ;
- spread ;
- slippage ;
- performance par paire ;
- performance par timeframe ;
- performance par setup ;
- performance par régime ;
- performance par score fondamental ;
- performance par score technique ;
- taux de `WAIT` ;
- taux de `NO_TRADE`.

Les setups refusés doivent aussi être enregistrés pour mesurer a posteriori si les filtres étaient utiles.

---

## 34. Principes non négociables

1. Le fondamental choisit le biais.
2. Dow définit la structure.
3. Les zones définissent les niveaux importants.
4. Weekly doit être vérifié avant de valider un TP inférieur.
5. Les indicateurs sont secondaires au prix.
6. ATR mesure la volatilité, pas la direction.
7. RSI mesure le momentum, pas un signal autonome.
8. Bollinger est un filtre ou un catalyseur, pas une obligation.
9. Les chandeliers doivent apparaître dans un contexte pertinent.
10. Une figure de bougie doit être confirmée avant l’entrée.
11. Le stop doit être derrière une invalidation réelle.
12. Le TP doit respecter les zones opposées.
13. **R/R minimum strict = 1,5.**
14. **Objectif privilégié ≈ 2R lorsque possible.**
15. `WAIT` est une décision normale.
16. `NO_TRADE` est une décision normale.
17. Le LLM ne détermine pas la taille de position.
18. Le Risk Engine reste indépendant.
19. Toutes les règles doivent être backtestables.
20. Toute complexité inutile doit être éliminée.

---

## 35. Résumé opérationnel

```text
Biais fondamental
        ↓
Dow Weekly / Daily / H4
        ↓
Zones Weekly / Daily / H4 / H1
        ↓
EMA
        ↓
ATR
        ↓
RSI
        ↓
Bollinger si pertinent
        ↓
Setup
        ↓
Prix sur zone
        ↓
Pattern chandelier
        ↓
Bougie de confirmation
        ↓
Stop structurel + ATR
        ↓
TP avant zone opposée
        ↓
R/R ≥ 1,5
        ↓
TRADE / WAIT / NO_TRADE
        ↓
Risk Engine
```

---

## 36. Conclusion

La stratégie technique d’Hermes n’est pas une stratégie d’empilement d’indicateurs.

Elle repose sur :

- **Dow** pour comprendre la structure ;
- **les zones** pour comprendre où le marché peut réagir ;
- **les EMA** pour contextualiser la tendance ;
- **l’ATR** pour quantifier la volatilité ;
- **le RSI** pour filtrer le momentum ;
- **Bollinger** pour contextualiser tendance, compression et expansion ;
- **les chandeliers + confirmation** pour déclencher proprement l’entrée ;
- **le stop, le TP et le ratio R/R** pour déterminer si le setup est réellement exploitable.

Hermes ne prend position que lorsque la chaîne entière est cohérente.
