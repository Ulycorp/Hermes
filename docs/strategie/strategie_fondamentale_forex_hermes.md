# Stratégie d’analyse fondamentale Forex pour le système Hermes

## 1. Objectif du document

Ce document définit la stratégie d’analyse fondamentale qui doit être utilisée par **Hermes** dans le cadre d’un système agentique de gestion et de trading Forex.

L’objectif n’est pas de demander à un LLM de « prédire » directement le prochain mouvement d’une paire de devises. La stratégie repose au contraire sur une architecture **macroéconomique relative, événementielle, multi-horizon et probabiliste**, dans laquelle Hermes doit :

- analyser l’état fondamental de chaque devise ;
- comprendre les anticipations de politique monétaire ;
- mesurer les surprises économiques par rapport aux attentes du marché ;
- interpréter les communications des banques centrales ;
- identifier les changements de régime macroéconomique ;
- comparer la force fondamentale de deux devises ;
- construire plusieurs scénarios conditionnels ;
- enregistrer les conditions de validation et d’invalidation ;
- réévaluer une stratégie uniquement lorsqu’un événement pertinent survient ;
- pouvoir conclure explicitement qu’aucune opportunité suffisamment robuste n’existe.

La stratégie est conçue pour être **généralisable aux principales devises mondiales** : USD, EUR, GBP, JPY, CHF, CAD, AUD, NZD, puis éventuellement à d’autres devises lorsque les données, la liquidité et les contraintes opérationnelles le permettent.

La logique centrale reste identique pour toutes les devises, mais l’importance de chaque facteur doit varier selon l’économie concernée et selon le régime de marché.

---

# 2. Principe général

Une paire Forex représente toujours **une relation entre deux devises**.

Il ne faut donc pas chercher à déterminer si « l’euro est fort » ou si « le dollar est faible » de manière isolée. Le système doit comparer deux environnements macroéconomiques.

Pour une paire comme EUR/USD :

```text
Score EUR/USD = Score fondamental EUR - Score fondamental USD
```

Une vue haussière sur EUR/USD signifie donc que la situation fondamentale de l’euro devient relativement plus favorable que celle du dollar, ou que celle du dollar devient relativement moins favorable que celle de l’euro.

La stratégie doit fonctionner en quatre étapes :

```text
Données économiques
        ↓
Interprétation macroéconomique de chaque économie
        ↓
Anticipation de la politique monétaire et des flux
        ↓
Comparaison relative entre les deux devises
        ↓
Scénario Forex
```

La stratégie fondamentale retenue peut être définie comme une :

> **Relative Macro Event-Driven Strategy**

Elle combine :

1. un **régime macro structurel** ;
2. des **surprises événementielles** ;
3. les **anticipations de politique monétaire** ;
4. les **communications des banques centrales** ;
5. une lecture des **flux externes et du risque mondial** ;
6. le **positionnement du marché** ;
7. une **validation de marché** destinée à vérifier si l’interprétation fondamentale est effectivement reflétée dans les anticipations financières.

---

# 3. Idée économique centrale : les taux futurs comme canal principal

Sur le Forex, une grande partie de l’analyse fondamentale consiste à comprendre comment les informations économiques modifient les attentes concernant les politiques monétaires futures.

La chaîne de raisonnement principale est :

```text
Nouvelle information économique
        ↓
Modification de la perception de l’économie
        ↓
Modification des anticipations d’inflation / croissance / emploi
        ↓
Modification des anticipations de banque centrale
        ↓
Modification de la trajectoire attendue des taux
        ↓
Modification relative de l’attractivité d’une devise
        ↓
Impact potentiel sur le taux de change
```

Exemple :

```text
Chômage US supérieur aux attentes
+ créations d’emplois plus faibles
+ salaires qui ralentissent
        ↓
Marché du travail moins tendu
        ↓
Pressions inflationnistes futures potentiellement plus faibles
        ↓
Probabilité de politique monétaire moins restrictive
        ↓
Trajectoire attendue des taux US plus basse
        ↓
Facteur potentiellement négatif pour l’USD
```

Cela ne signifie jamais :

```text
Chômage en hausse = vendre automatiquement USD
```

La donnée doit être interprétée dans son contexte.

Une hausse du chômage peut par exemple avoir un impact faible si :

- elle était déjà anticipée ;
- les salaires restent très élevés ;
- l’inflation accélère simultanément ;
- la Fed signale qu’elle privilégie encore la stabilité des prix ;
- les marchés avaient déjà intégré plusieurs baisses de taux ;
- le mouvement provient d’une hausse du taux de participation plutôt que de destructions d’emplois.

Hermes doit donc raisonner en termes de **chaîne causale**, de **surprise**, de **contexte** et de **réaction probable de la banque centrale**.

---

# 4. Les piliers fondamentaux

Le système doit construire pour chaque devise un état fondamental à partir de plusieurs familles de facteurs.

## 4.1. Politique monétaire

C’est généralement le pilier le plus important.

Variables principales :

- taux directeur actuel ;
- évolution récente du taux ;
- orientation de la banque centrale ;
- trajectoire de taux attendue par le marché ;
- probabilité implicite de hausse ou de baisse ;
- différence entre attentes actuelles et attentes précédentes ;
- différentiel de taux avec les autres économies ;
- taux réels ;
- rendements obligataires courts ;
- OIS ;
- futures sur taux ;
- swaps ;
- politique de bilan ;
- quantitative tightening ;
- quantitative easing ;
- programmes exceptionnels de liquidité.

Hermes doit surtout chercher les **changements d’anticipation**.

Exemple :

```text
Le marché anticipait 3 baisses de taux
→ après une inflation élevée, il n’en anticipe plus qu’une
→ la trajectoire future des taux se redresse
→ signal potentiellement favorable à la devise
```

La variation des anticipations peut être plus importante que le niveau du taux lui-même.

---

# 5. Inflation

L’inflation influence directement la réaction attendue des banques centrales.

Le système doit suivre notamment :

- inflation générale ;
- inflation sous-jacente ;
- inflation des services ;
- inflation des biens ;
- inflation énergétique ;
- prix alimentaires ;
- loyers ;
- coûts du logement ;
- salaires ;
- PPI ;
- déflateurs ;
- PCE et Core PCE aux États-Unis ;
- HICP en zone euro ;
- mesures de diffusion ;
- inflation anticipée ;
- points morts d’inflation ;
- enquêtes d’anticipation.

Hermes ne doit pas regarder uniquement la variation annuelle.

Il doit aussi analyser :

- évolution mensuelle ;
- tendance trois mois ;
- tendance six mois ;
- diffusion des hausses de prix ;
- composantes persistantes ;
- effets de base ;
- révisions ;
- écart au consensus.

Exemple :

```text
CPI annuel : 3,0 %
Consensus : 3,3 %
Précédent : 3,2 %
```

Même si 3 % reste relativement élevé, la publication peut être **dovish** si elle est nettement inférieure aux attentes et si les composantes sous-jacentes ralentissent.

---

# 6. Marché du travail

Le marché du travail doit être traité comme un ensemble de signaux et non comme une seule statistique.

Le système doit intégrer :

- créations d’emplois ;
- NFP ;
- chômage ;
- sous-emploi ;
- demandes initiales d’allocations chômage ;
- demandes continues ;
- salaires horaires ;
- croissance salariale ;
- taux de participation ;
- taux d’emploi ;
- offres d’emploi ;
- démissions ;
- licenciements ;
- enquêtes emploi des PMI ;
- révisions des mois précédents.

Pour les États-Unis, par exemple, un NFP doit être analysé comme une structure :

```text
Emplois créés
+ révision des mois précédents
+ chômage
+ salaires
+ participation
+ nombre d’heures travaillées
```

Un chiffre élevé de créations d’emplois peut être moins positif qu’il n’y paraît si :

- les mois précédents sont fortement révisés à la baisse ;
- le chômage augmente ;
- les salaires ralentissent ;
- les heures travaillées diminuent.

---

# 7. Logement et immobilier

Les données immobilières doivent être intégrées car elles peuvent donner des informations importantes sur :

- la demande intérieure ;
- la transmission de la politique monétaire ;
- le crédit ;
- la confiance des ménages ;
- la consommation future ;
- l’inflation des loyers ;
- la fragilité financière.

Le système doit pouvoir suivre :

- permis de construire ;
- mises en chantier ;
- ventes de logements neufs ;
- ventes de logements existants ;
- prix immobiliers ;
- demandes de prêts ;
- taux hypothécaires ;
- volumes de crédit ;
- défauts éventuels ;
- confiance des promoteurs ;
- inventaires ;
- durée de vente.

La logique n’est pas :

```text
Logement baisse → devise baisse
```

Mais plutôt :

```text
Dégradation persistante du logement
        ↓
Transmission restrictive des taux
        ↓
Ralentissement de la demande / du crédit
        ↓
Risque de ralentissement économique
        ↓
Modification éventuelle des anticipations de banque centrale
```

Une donnée immobilière isolée doit généralement recevoir peu de poids.

Un ensemble cohérent de signaux peut en revanche devenir significatif.

---

# 8. Croissance et activité économique

Le système doit mesurer non seulement le niveau de croissance, mais surtout son **impulsion**.

Données principales :

- PIB ;
- consommation ;
- ventes au détail ;
- production industrielle ;
- commandes de biens durables ;
- investissements ;
- PMI ;
- ISM ;
- confiance des ménages ;
- confiance des entreprises ;
- enquêtes manufacturières ;
- nouvelles commandes ;
- stocks ;
- construction ;
- services ;
- nowcasts macroéconomiques.

Hermes doit chercher :

```text
accélération
ralentissement
retournement
surprise
révision
différence relative entre économies
```

Exemple EUR/USD :

```text
Croissance zone euro : amélioration graduelle
Croissance US : ralentissement marqué
        ↓
Différentiel de croissance se resserre
        ↓
Peut soutenir l’euro relativement au dollar
```

Mais seulement si cette évolution influence également :

- les taux ;
- les flux de capitaux ;
- les anticipations de banque centrale.

---

# 9. Banques centrales

Hermes doit suivre au minimum, selon l’univers de devises :

- Federal Reserve ;
- Banque centrale européenne ;
- Bank of England ;
- Bank of Japan ;
- Swiss National Bank ;
- Bank of Canada ;
- Reserve Bank of Australia ;
- Reserve Bank of New Zealand.

Il doit analyser plusieurs types de contenu :

- décision de taux ;
- communiqué ;
- conférence de presse ;
- minutes ;
- projections économiques ;
- projections de taux lorsque disponibles ;
- discours ;
- interviews ;
- témoignages ;
- rapports de politique monétaire ;
- modifications de programme de bilan.

Le LLM est particulièrement utile ici.

Son rôle n’est pas seulement de dire :

```text
hawkish / dovish
```

Il doit détecter :

- ce qui a changé depuis la communication précédente ;
- ce qui était attendu ;
- ce qui est nouveau ;
- les thèmes devenus prioritaires ;
- les risques nouvellement mentionnés ;
- les changements de vocabulaire ;
- les contradictions internes ;
- les modifications de fonction de réaction.

Le signal le plus important est souvent :

> **le changement de posture**, pas la posture absolue.

---

# 10. Analyse de la surprise économique

Une donnée économique ne doit presque jamais être interprétée uniquement par sa valeur absolue.

Le système doit mesurer :

```text
Surprise = Valeur publiée - Consensus avant publication
```

Puis normaliser la surprise :

```text
Z_surprise =
(Publié - Consensus)
/
Écart-type historique des surprises de cet indicateur
```

Il faut également intégrer :

- dispersion du consensus ;
- crédibilité de la prévision ;
- révisions ;
- importance de l’indicateur ;
- contexte macro ;
- sens économique dépendant du régime.

Un score d’événement pourrait contenir :

```json
{
  "indicator": "US_CPI_CORE_MOM",
  "actual": 0.4,
  "consensus": 0.3,
  "previous": 0.2,
  "revision": 0.0,
  "surprise_zscore": 1.25,
  "macro_direction": "hawkish_USD",
  "importance": 0.94,
  "confidence": 0.90
}
```

---

# 11. Ce qui est déjà intégré dans les prix

Une information fondamentale peut être correcte mais inutilisable si elle est déjà entièrement anticipée.

Le système doit donc distinguer :

```text
Information économique
≠
Nouvelle information pour le marché
```

Exemple :

```text
Inflation élevée
```

n’est pas forcément haussière pour une devise si le marché l’attendait déjà.

Hermes doit essayer de répondre à :

> Quelle partie de cette information n’était pas déjà connue ou anticipée ?

Pour cela, le système doit consulter :

- consensus des économistes ;
- futures sur taux ;
- courbes OIS ;
- rendements courts ;
- options ;
- positionnement ;
- communications précédentes ;
- prévisions de marché.

---

# 12. Comptes externes et flux économiques

Pour certains horizons, les données externes sont importantes :

- balance commerciale ;
- compte courant ;
- flux de capitaux ;
- investissements directs ;
- réserves ;
- importations ;
- exportations ;
- termes de l’échange.

Ces facteurs sont généralement moins adaptés au trading événementiel très court terme, mais peuvent contribuer au score structurel.

---

# 13. Matières premières

Certaines devises sont fortement exposées à des matières premières.

Exemples :

### CAD

Facteurs spécifiques :

- pétrole ;
- économie américaine ;
- commerce Canada–États-Unis.

### AUD

Facteurs spécifiques :

- minerai de fer ;
- Chine ;
- demande asiatique ;
- métaux industriels.

### NZD

Facteurs spécifiques :

- produits agricoles ;
- commerce asiatique ;
- Chine ;
- conditions mondiales de risque.

### NOK

Facteurs spécifiques :

- pétrole ;
- gaz ;
- économie européenne.

Le moteur fondamental doit disposer d’un profil par devise contenant les facteurs structurels spécifiques.

---

# 14. Risque global et géopolitique

Les relations fondamentales changent en période de stress.

Le système doit suivre :

- crises géopolitiques ;
- guerres ;
- sanctions ;
- crises financières ;
- risques bancaires ;
- stress de liquidité ;
- volatilité globale ;
- prix de l’énergie ;
- spreads de crédit ;
- mouvements des marchés obligataires ;
- politique commerciale ;
- tensions internationales.

En phase de stress, certains comportements peuvent dominer les fondamentaux classiques.

Exemple :

```text
Risk-off extrême
→ demande de liquidité
→ flux refuges
→ comportements atypiques USD / CHF / JPY
```

Il faut donc un **régime de stress** distinct.

---

# 15. Positionnement

Le positionnement ne constitue pas directement un fondamental macroéconomique, mais il permet de mesurer à quel point une thèse est déjà consensuelle.

Données possibles :

- COT ;
- positioning futures ;
- risk reversals ;
- skew options ;
- volatilité implicite ;
- flux ETF ;
- données institutionnelles lorsqu’elles sont disponibles.

Exemple :

```text
Thèse macro très favorable USD
+
marché déjà extrêmement long USD
```

peut signifier :

- potentiel de continuation ;
- mais aussi forte vulnérabilité à une surprise inverse.

Le positionnement doit donc agir comme **modulateur de conviction**, pas comme moteur fondamental principal.

---

# 16. Score fondamental par devise

Chaque devise doit disposer d’un score normalisé.

Exemple conceptuel :

```text
Score devise =
Politique monétaire
+ Inflation
+ Croissance
+ Emploi
+ Conditions financières
+ Flux externes
+ Matières premières
+ Risque spécifique
```

Une première structure possible :

```text
Score(c) =
0.35 × MonetaryPolicy
+ 0.20 × Inflation
+ 0.15 × Growth
+ 0.10 × Labour
+ 0.10 × External
+ 0.10 × Risk
```

Ces poids ne doivent **pas être considérés comme fixes ou optimaux**.

Ils représentent seulement un point de départ.

À terme, les pondérations doivent pouvoir dépendre :

- de la devise ;
- du régime économique ;
- de l’horizon ;
- de la banque centrale ;
- de la pertinence historique récente du facteur ;
- de la qualité des données.

---

# 17. Score relatif par paire

Pour chaque paire :

```text
PairScore(A/B) = CurrencyScore(A) - CurrencyScore(B)
```

Exemple :

```text
EUR = +0.55
USD = -0.20

EUR/USD = +0.75
```

Cela crée une divergence fondamentale potentiellement importante.

À l’inverse :

```text
EUR = +0.20
USD = +0.15

EUR/USD = +0.05
```

La différence est trop faible.

Conclusion :

```text
NO_TRADE
```

---

# 18. Scores multi-horizon

Il ne faut pas fusionner toutes les temporalités.

Chaque devise doit avoir plusieurs scores.

## 18.1. Score structurel

Horizon :

- plusieurs semaines ;
- plusieurs mois.

Variables :

- trajectoire de taux ;
- inflation persistante ;
- croissance ;
- balance extérieure ;
- changement durable de politique monétaire.

## 18.2. Score tactique

Horizon :

- quelques jours ;
- quelques semaines.

Variables :

- nouvelles publications ;
- nouvelles projections ;
- discours ;
- révisions importantes ;
- changements de pricing des taux.

## 18.3. Score événementiel

Horizon :

- minutes ;
- heures ;
- éventuellement un ou deux jours.

Variables :

- surprise CPI ;
- NFP ;
- décision de banque centrale ;
- annonce géopolitique majeure ;
- surprise PIB ;
- publication PMI importante.

Un signal court terme ne doit pas forcément annuler une thèse structurelle.

Il doit pouvoir la :

```text
confirmer
affaiblir
suspendre
invalider
```

---

# 19. Détection de régime macroéconomique

Hermes doit classer le régime dominant.

Exemples :

## Régime 1 — divergence monétaire

Une banque centrale se durcit pendant qu’une autre s’assouplit.

La politique monétaire reçoit un poids très élevé.

## Régime 2 — désynchronisation de croissance

Deux économies suivent des trajectoires opposées.

La croissance relative et les données avancées deviennent plus importantes.

## Régime 3 — inflation dominante

Les banques centrales sont principalement focalisées sur les prix.

Les surprises inflationnistes et salariales deviennent centrales.

## Régime 4 — ralentissement / récession

Le marché se focalise sur :

- emploi ;
- consommation ;
- crédit ;
- activité ;
- stabilité financière.

## Régime 5 — stagflation

Inflation élevée + croissance faible.

Les règles simples deviennent dangereuses.

Exemple :

```text
Inflation élevée
```

peut théoriquement augmenter les taux, mais également réduire fortement la croissance.

## Régime 6 — crise / risk-off

Les fondamentaux domestiques peuvent être temporairement dominés par :

- liquidité ;
- refuge ;
- deleveraging ;
- géopolitique.

---

# 20. Pondération dynamique

Le système doit éviter :

```text
CPI = 25 %
NFP = 15 %
PMI = 10 %
```

pour toujours.

Les poids doivent évoluer.

Exemple :

### Lorsque la banque centrale combat l’inflation

```text
Inflation : poids élevé
Salaires : poids élevé
Croissance : poids intermédiaire
Logement : secondaire
```

### Lorsque l’inflation est maîtrisée mais que la croissance se dégrade

```text
Emploi : poids élevé
PMI : poids élevé
Consommation : poids élevé
Logement : poids plus élevé
Inflation : poids inférieur
```

Hermes doit répondre à :

> Qu’est-ce que la banque centrale regarde actuellement ?

et :

> Qu’est-ce que le marché considère actuellement comme déterminant ?

---

# 21. Modules spécifiques par devise

La stratégie est universelle dans son architecture mais pas dans ses pondérations.

## USD

Facteurs majeurs :

- Fed ;
- CPI ;
- PCE ;
- NFP ;
- salaires ;
- chômage ;
- ISM ;
- consommation ;
- croissance ;
- rendements Treasury ;
- demande mondiale de dollars ;
- risk-off ;
- politique budgétaire.

## EUR

Facteurs majeurs :

- BCE ;
- HICP ;
- salaires ;
- croissance zone euro ;
- Allemagne ;
- activité industrielle ;
- énergie ;
- fragmentation financière ;
- politique budgétaire européenne.

## GBP

Facteurs majeurs :

- Bank of England ;
- inflation ;
- inflation des services ;
- salaires ;
- emploi ;
- croissance britannique ;
- immobilier ;
- consommation.

## JPY

Facteurs majeurs :

- BoJ ;
- inflation ;
- salaires ;
- politique de taux ;
- rendements JGB ;
- différentiels de taux mondiaux ;
- risk-off ;
- éventuelles interventions.

## CHF

Facteurs majeurs :

- SNB ;
- inflation suisse ;
- stabilité financière ;
- rôle refuge ;
- EUR/CHF ;
- politique de change.

## CAD

Facteurs majeurs :

- Bank of Canada ;
- inflation ;
- emploi ;
- logement ;
- économie américaine ;
- pétrole.

## AUD

Facteurs majeurs :

- RBA ;
- inflation ;
- emploi ;
- Chine ;
- minerai de fer ;
- commerce asiatique ;
- risk-on/risk-off.

## NZD

Facteurs majeurs :

- RBNZ ;
- inflation ;
- logement ;
- agriculture ;
- Chine ;
- conditions financières globales.

---

# 22. Rôle exact d’Hermes

Hermes doit être l’**orchestrateur du raisonnement macro**, pas un moteur de calcul brut.

Il doit :

1. récupérer les données structurées ;
2. vérifier leur provenance ;
3. récupérer le contexte historique pertinent ;
4. analyser les changements ;
5. comparer avec le consensus ;
6. interpréter les documents textuels ;
7. construire les états fondamentaux de chaque devise ;
8. identifier le régime ;
9. comparer les devises ;
10. générer plusieurs scénarios ;
11. estimer les conditions de validation ;
12. enregistrer les invalidations ;
13. définir les événements qui justifieront une réanalyse.

Hermes ne doit pas :

- choisir librement le levier ;
- modifier les limites de risque ;
- envoyer directement un ordre arbitraire ;
- transformer une donnée non vérifiée en décision ;
- inventer une valeur manquante ;
- maintenir une conviction lorsque l’invalidation est atteinte.

---

# 23. Architecture agentique recommandée

```text
Sources macro
Banques centrales
Calendriers économiques
Consensus
Marchés de taux
Flux de news
        ↓
Ingestion / normalisation
        ↓
Base point-in-time
        ↓
Watcher léger
        ↓
Événement significatif
        ↓
Webhook
        ↓
Hermes
        ↓
Analyse fondamentale
        ↓
Scénarios
        ↓
Trade Intent
        ↓
Risk Engine déterministe
        ↓
MCP Broker
        ↓
Broker
```

---

# 24. Sous-agents logiques d’Hermes

Il n’est pas nécessaire de lancer un grand nombre d’agents.

Une architecture compacte est préférable.

## Agent Data Quality

Mission :

- contrôler timestamps ;
- source ;
- valeur ;
- consensus ;
- révision ;
- fraîcheur ;
- doublons.

Sortie :

```text
VALID
INVALID
INCOMPLETE
STALE
```

## Agent Macro

Mission :

- inflation ;
- croissance ;
- emploi ;
- logement ;
- activité ;
- comptes externes.

Il construit les scores numériques.

## Agent Central Bank

Mission :

- communiqués ;
- conférences ;
- minutes ;
- discours ;
- projections.

Il détecte :

- changement hawkish/dovish ;
- nouveauté ;
- risque ;
- fonction de réaction.

## Agent Scenario

Mission :

construire :

- scénario central ;
- scénario favorable devise A ;
- scénario favorable devise B.

## Agent Critic

Mission :

chercher :

- contradictions ;
- données manquantes ;
- alternatives ;
- hypothèses fragiles ;
- éléments déjà pricés ;
- risque de NO_TRADE.

---

# 25. Le watcher

Le watcher ne doit pas être un LLM.

Il s’agit d’un service léger fonctionnant en permanence.

Il surveille :

- prix ;
- spread ;
- calendrier ;
- publication de statistiques ;
- changement de rendement ;
- OIS ;
- volatilité ;
- discours planifiés ;
- événements géopolitiques importants ;
- invalidations enregistrées ;
- expiration des stratégies.

Exemples de déclencheurs :

```text
US_CPI_RELEASE
ECB_RATE_DECISION
FED_SPEECH_HIGH_PRIORITY
EURUSD_MOVE_0.75_ATR
US_2Y_YIELD_MOVE_10BP
SPREAD_ABNORMAL
STRATEGY_EXPIRY
```

Le watcher déclenche Hermes uniquement lorsqu’une nouvelle analyse est utile.

---

# 26. Cycle de vie d’une stratégie

## Étape 1 — analyse

Hermes construit une thèse.

Exemple :

```text
EUR/USD
Thèse : haussière EUR
Horizon : 5 jours
```

## Étape 2 — scénario

```text
Hypothèse centrale :
La BCE reste plus restrictive que prévu tandis que les données US ralentissent.
```

## Étape 3 — conditions de confirmation

```text
Inflation zone euro persistante
+
emploi US faible
+
différentiel 2Y EUR-US s’améliore
```

## Étape 4 — invalidations

```text
Inflation US surprise fortement à la hausse
OU
BCE devient nettement dovish
OU
différentiel de taux se retourne
```

## Étape 5 — déclencheurs de réanalyse

```text
NFP
CPI
discours Fed
réunion BCE
variation majeure des rendements
```

## Étape 6 — stockage

```json
{
  "strategy_id": "EURUSD-001",
  "pair": "EUR_USD",
  "bias": "BULLISH",
  "confidence": 0.71,
  "horizon": "5d",
  "macro_regime": "MONETARY_DIVERGENCE",
  "entry_conditions": [],
  "invalidation_conditions": [],
  "refresh_triggers": [],
  "expires_at": ""
}
```

---

# 27. Réévaluation

Lorsqu’un trigger apparaît, Hermes ne doit pas refaire toute l’analyse depuis zéro sans contexte.

Il recharge :

- la stratégie ;
- la thèse initiale ;
- les preuves ;
- les invalidations ;
- les données actuelles ;
- le nouvel événement.

Puis choisit :

```text
KEEP
MODIFY
CANCEL
REQUEST_TRADE_INTENT
```

---

# 28. Scénarios probabilistes

Hermes ne doit jamais produire une seule prévision certaine.

Pour chaque paire :

```text
Scénario A : 55 %
Scénario B : 30 %
Scénario C : 15 %
```

Chaque scénario doit contenir :

- hypothèses ;
- catalyseurs ;
- horizon ;
- invalidation ;
- événements critiques ;
- facteurs contradictoires.

L’objectif n’est pas que la probabilité soit « vraie » au sens absolu.

Elle doit être **calibrée** avec le temps.

Si Hermes donne 70 % de confiance à 100 scénarios comparables, environ 70 devraient idéalement être réalisés selon la définition du label utilisé.

---

# 29. NO_TRADE

`NO_TRADE` est une décision normale.

Hermes doit refuser une stratégie si :

- signaux contradictoires ;
- divergence fondamentale insuffisante ;
- consensus indisponible ;
- source incertaine ;
- marché déjà totalement positionné ;
- événement critique imminent ;
- risque géopolitique non quantifiable ;
- réaction des taux incompatible avec la thèse ;
- liquidité anormale ;
- modèle hors domaine.

L’un des objectifs du système est justement de ne pas forcer une opportunité.

---

# 30. Validation de marché

La stratégie reste fondamentale, mais il est utile de vérifier que le marché interprète l’information de façon cohérente.

Variables possibles :

- rendement 2 ans ;
- OIS ;
- futures sur taux ;
- mouvement de la devise ;
- volatilité ;
- spread ;
- autres crosses de la même devise.

Exemple :

```text
CPI US nettement supérieur aux attentes
```

Hermes conclut :

```text
hawkish Fed
```

Mais simultanément :

```text
rendement US 2Y baisse
USD baisse
```

Le système doit identifier la contradiction.

Cela peut signifier :

- détails du rapport plus dovish ;
- révision importante ;
- information déjà pricée ;
- événement concurrent ;
- réaction de risk-off/risk-on ;
- erreur d’interprétation.

La validation de marché doit donc servir de **contrôle de cohérence**, pas de stratégie technique indépendante.

---

# 31. Données point-in-time

Le système doit impérativement conserver ce qui était réellement connu au moment de chaque décision.

Pour chaque publication :

```text
scheduled_time
received_time
actual
consensus
previous
revision
source
source_timestamp
```

Il faut éviter le look-ahead bias.

Exemple :

Un backtest effectué aujourd’hui ne doit pas utiliser la valeur finale d’un PIB après plusieurs révisions si le trade simulé avait été pris au moment de la première estimation.

Il faut conserver :

```text
vintage_1
vintage_2
vintage_3
...
```

Des bases comme ALFRED permettent d’accéder aux vintages de nombreuses séries américaines.

---

# 32. Sources de données

Hiérarchie recommandée :

## Niveau 1 — source officielle

Toujours prioritaire.

Exemples :

- banques centrales ;
- offices statistiques ;
- organismes gouvernementaux.

## Niveau 2 — consensus professionnel

Nécessaire pour calculer les surprises.

Le système doit idéalement conserver :

- consensus médian ;
- moyenne ;
- dispersion ;
- nombre de contributeurs ;
- timestamp du consensus.

## Niveau 3 — marchés de taux

Pour mesurer :

- anticipations ;
- repricing ;
- trajectoire.

## Niveau 4 — news temps réel

Pour :

- géopolitique ;
- discours non planifié ;
- changement réglementaire ;
- événement inattendu.

## Niveau 5 — réseaux sociaux

Usage limité.

Ils peuvent servir à détecter un événement, mais ne doivent pas être source unique de vérité.

---

# 33. Importance des timestamps

Toutes les données doivent être en UTC.

Exemple :

```json
{
  "event": "US_CPI",
  "scheduled_at": "2026-08-12T12:30:00Z",
  "received_at": "2026-08-12T12:30:00.180Z",
  "source_timestamp": "2026-08-12T12:30:00.000Z"
}
```

Le système doit savoir si une donnée a été reçue :

- avant ;
- pendant ;
- après

la décision.

---

# 34. Modèles IA et ML

Le LLM ne doit pas être seul.

Architecture recommandée :

## Déterministe

Pour :

- parsing ;
- calcul de surprise ;
- règles ;
- timestamps ;
- seuils ;
- normalisation.

## Modèles statistiques / ML

Pour :

- détection de régime ;
- pondération ;
- estimation probabiliste ;
- nowcasting ;
- importance des variables.

## Embeddings

Pour :

- comparer deux communiqués ;
- mesurer la nouveauté ;
- retrouver des communications similaires.

## LLM

Pour :

- raisonnement causal ;
- synthèse ;
- analyse textuelle ;
- scénarios ;
- contradictions ;
- interprétation contextuelle.

---

# 35. Prompt conceptuel d’analyse fondamentale

Hermes doit raisonner dans cet ordre :

```text
1. Quelles nouvelles données sont disponibles ?
2. Sont-elles fiables ?
3. Quelle était l’attente du marché ?
4. Quelle est la surprise ?
5. Cette surprise modifie-t-elle inflation, croissance ou emploi ?
6. Cela change-t-il la fonction de réaction de la banque centrale ?
7. Cela modifie-t-il la trajectoire attendue des taux ?
8. Le marché de taux confirme-t-il ?
9. Quel est le régime macro ?
10. Quel est le score de la devise ?
11. Comment se compare-t-il à la devise opposée ?
12. Quels scénarios sont possibles ?
13. Quelle preuve invaliderait la thèse ?
14. Faut-il trader ou s’abstenir ?
```

---

# 36. Exemple EUR/USD

## État initial

```text
Fed :
- économie ralentit
- chômage monte
- inflation ralentit
- marché price plusieurs baisses

BCE :
- inflation services persistante
- croissance faible mais stable
- BCE reste prudente sur les baisses
```

Scores :

```text
EUR = +0.35
USD = -0.30
```

PairScore :

```text
EUR/USD = +0.65
```

Hermes peut créer :

```text
Biais : bullish EUR/USD
```

Mais uniquement si les autres conditions sont suffisamment robustes.

---

# 37. Exemple de modification par une statistique de logement

Thèse initiale :

```text
USD neutre
```

Nouvelles données :

```text
Permis ↓
Mises en chantier ↓
Ventes ↓
Prix stagnants
Demandes hypothécaires ↓
```

Hermes ne doit pas immédiatement vendre USD.

Il conclut plutôt :

```text
Le canal immobilier confirme que les conditions financières restrictives
ralentissent la demande domestique.
```

Puis :

```text
Probabilité de ralentissement ↑
```

Puis, si d’autres données confirment :

```text
Probabilité de politique Fed plus accommodante ↑
```

C’est l’accumulation cohérente qui devient importante.

---

# 38. Exemple d’événement contradictoire

```text
CPI US élevé
→ théoriquement hawkish
```

mais :

```text
chômage se dégrade
PMI baisse
consommation ralentit
banques fragiles
```

Hermes doit reconnaître un possible régime :

```text
STAGFLATION / FINANCIAL_STRESS
```

La règle :

```text
inflation haute = acheter USD
```

ne doit plus être appliquée automatiquement.

---

# 39. Risk Engine indépendant

Le moteur fondamental peut proposer :

```text
LONG EUR/USD
```

mais il ne décide jamais librement :

- taille ;
- levier ;
- concentration ;
- risque maximal ;
- kill switch.

Le Risk Engine reste indépendant.

Exemples de contrôles :

- risque maximal par trade ;
- exposition par devise ;
- exposition totale ;
- corrélation entre positions ;
- drawdown ;
- spread ;
- volatilité ;
- stop obligatoire ;
- limite quotidienne ;
- instruments autorisés.

---

# 40. Exposition par devise

Le risque doit être agrégé par devise.

Exemple :

```text
LONG EUR/USD
LONG GBP/USD
SHORT USD/JPY
```

Ces trois positions peuvent toutes représenter :

```text
SHORT USD
```

Le système ne doit pas considérer qu’il s’agit de trois risques indépendants.

---

# 41. Backtest

Le backtest doit être un replay temporel.

Il doit reproduire :

```text
T-1 :
consensus disponible

T0 :
publication

T+1 :
réaction marché

T+2 :
analyse Hermes

T+3 :
ordre simulé
```

Aucune information future ne doit être accessible.

---

# 42. Walk-forward

Éviter un split aléatoire.

Utiliser :

```text
Train → Validation → Test
```

puis avancer dans le temps :

```text
2018-2020 → 2021 → 2022
2019-2021 → 2022 → 2023
2020-2022 → 2023 → 2024
...
```

Cela permet de tester la capacité à fonctionner dans des régimes inconnus.

---

# 43. Tests par régime

Les résultats doivent être séparés :

- inflation ;
- déflation ;
- taux zéro ;
- resserrement monétaire ;
- assouplissement ;
- récession ;
- risk-off ;
- crise ;
- marché calme.

Une bonne performance agrégée peut masquer une stratégie fragile.

---

# 44. Métriques

Suivre au minimum :

- rendement net ;
- Sharpe ;
- Sortino ;
- Calmar ;
- max drawdown ;
- durée drawdown ;
- profit factor ;
- win rate ;
- payoff ratio ;
- Expected Shortfall ;
- VaR ;
- turnover ;
- coûts ;
- slippage ;
- taux de `NO_TRADE` ;
- calibration des probabilités ;
- performance par paire ;
- performance par événement ;
- performance par régime.

---

# 45. Tests d’ablation

Pour mesurer la valeur réelle de chaque composant.

Exemples :

```text
Système complet
vs
sans analyse banque centrale

Système complet
vs
sans logement

Système complet
vs
sans positionnement

Système complet
vs
score fixe

Système complet
vs
sans LLM
```

Cela permet de déterminer ce qui apporte réellement de la valeur.

---

# 46. Risque de surapprentissage

Il faut éviter de tester des centaines de variantes puis choisir la meilleure.

Chaque variante doit être journalisée.

Il faut conserver :

```text
modèle
prompt
poids
seuils
paires
horizons
date de test
```

La meilleure stratégie historique peut simplement être un résultat aléatoire.

---

# 47. Promotion vers le réel

Ordre recommandé :

```text
Backtest
↓
Replay historique
↓
Shadow trading
↓
Démo avec validation humaine
↓
Démo automatisée limitée
↓
Démo multi-paires
↓
Capital réel minimal
↓
Montée progressive
```

Aucune étape ne doit être sautée.

---

# 48. Architecture finale

```text
                 ┌───────────────────────┐
                 │ Sources macro         │
                 │ banques centrales     │
                 │ statistiques          │
                 │ consensus             │
                 │ marchés de taux       │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Data pipeline         │
                 │ point-in-time         │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Watcher 24/7          │
                 └──────────┬────────────┘
                            │ trigger
                            ▼
                 ┌───────────────────────┐
                 │ Hermes                │
                 │                       │
                 │ Data Quality          │
                 │ Macro                 │
                 │ Central Bank          │
                 │ Scenarios             │
                 │ Critic                │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Currency Scores       │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Pair Score            │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Trade Intent          │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ Risk Engine           │
                 │ déterministe          │
                 └──────────┬────────────┘
                            │
                            ▼
                 ┌───────────────────────┐
                 │ MCP Broker            │
                 └──────────┬────────────┘
                            │
                            ▼
                         Broker
```

---

# 49. Résumé opérationnel

La stratégie fondamentale de Hermes doit fonctionner selon ce principe :

```text
Comprendre l’économie
        ↓
Comprendre ce que le marché attendait
        ↓
Identifier ce qui vient réellement de changer
        ↓
Comprendre l’impact probable sur la banque centrale
        ↓
Mesurer la modification des anticipations de taux
        ↓
Calculer la force fondamentale de chaque devise
        ↓
Comparer deux devises
        ↓
Construire plusieurs scénarios
        ↓
Attendre les conditions de validation
        ↓
NO_TRADE ou Trade Intent
```

Le point central n’est donc pas :

> « Quelle devise possède les meilleurs chiffres ? »

mais :

> **Quelle économie évolue de manière relativement plus favorable, et surtout comment cette évolution change-t-elle ce que les marchés anticipent de la politique monétaire et des flux futurs ?**

---

# 50. Principes non négociables

1. **Toujours raisonner en relatif.**
2. **Toujours comparer publié et attendu.**
3. **Toujours conserver les données point-in-time.**
4. **Ne jamais considérer une statistique isolée comme une stratégie.**
5. **Identifier le régime avant d’interpréter les données.**
6. **Adapter les pondérations à la devise et au régime.**
7. **Traiter les communications de banques centrales comme une source majeure de signal.**
8. **Faire du LLM un moteur d’interprétation, pas un calculateur de risque.**
9. **Maintenir le Risk Engine indépendant et non contournable.**
10. **Permettre explicitement `NO_TRADE`.**
11. **Enregistrer toutes les hypothèses, invalidations et sources.**
12. **Réveiller Hermes uniquement lorsqu’une nouvelle information justifie une réanalyse.**
13. **Valider séparément chaque paire et chaque régime avant généralisation.**
14. **Ne jamais considérer un backtest historique comme une preuve suffisante de rentabilité future.**

---

# 51. Sources et références de départ

Les sources suivantes constituent une base pertinente pour l’implémentation et la validation du système.

## Politique monétaire et Forex

- Bank for International Settlements — travaux sur la transmission de la politique monétaire aux taux de change et le rôle des carry trades.
- Federal Reserve — FOMC, décisions, minutes, conférences, recherches sur surprises monétaires et taux de change.
- European Central Bank — décisions monétaires, communiqués, conférences, comptes rendus et recherches sur communication monétaire.

## Données macroéconomiques

- Federal Reserve Economic Data — FRED.
- ALFRED — données avec vintages et périodes de disponibilité.
- Bureau of Labor Statistics — emploi, CPI et calendriers de publication.
- Bureau of Economic Analysis — PIB, PCE et comptes nationaux américains.
- Eurostat — inflation, emploi, PIB et autres statistiques européennes.
- International Monetary Fund.
- OECD.
- Offices statistiques nationaux.

## Validation

Les tests doivent utiliser des données horodatées, des consensus disponibles avant publication, des coûts réalistes et une méthodologie walk-forward.

---

# 52. Conclusion

La stratégie fondamentale retenue pour Hermes n’est pas un ensemble de règles rigides du type :

```text
inflation ↑ → devise ↑
chômage ↑ → devise ↓
PIB ↑ → devise ↑
```

Elle doit être un **système de raisonnement macroéconomique relatif**.

Hermes doit comprendre :

```text
ce qui s’est passé
+
ce qui était attendu
+
ce qui a changé
+
ce que cela implique pour l’économie
+
ce que cela implique pour la banque centrale
+
ce que cela implique pour les taux futurs
+
ce que cela implique relativement à une autre économie
```

La valeur potentielle du système vient de cette capacité à agréger un grand nombre de signaux économiques, à comprendre leurs relations causales, à modifier leur importance selon le régime et à construire des scénarios cohérents plutôt qu’une succession de signaux indépendants.

La stratégie est donc **généralisable aux principales devises**, tout en restant spécialisée par économie.

Le système final doit fonctionner comme un analyste macro permanent disposant :

- d’une mémoire structurée ;
- de données point-in-time ;
- de scores par devise ;
- d’une compréhension des banques centrales ;
- d’une logique de scénario ;
- d’une capacité d’abstention ;
- d’un système de réévaluation événementiel ;
- et d’un moteur de risque entièrement indépendant.
