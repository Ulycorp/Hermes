# Améliorations des stratégies Hermès — version day trading

> Réadaptation complète des recommandations pour la configuration Hermès :
> **day trading strict** (flat chaque soir), **horaires en heure de Paris**, **toutes paires de devises**.
>
> Note importante : le système doit **tourner en UTC en interne** et afficher en heure de Paris — il y a 2-3 semaines de décalage DST par an où les horaires US/UK/France ne bougent pas ensemble. Les horaires ci-dessous sont des approximations fiables ; le watcher doit lire le calendrier en UTC.

---

# 0. Ce qui change par rapport à la version précédente

- **Retiré** : Value/REER (inutile sur des trades de quelques heures), carry comme coût de swap (aucune position overnight), score structurel multi-semaines → remplacé par un **biais de fond simple** (haussier/baissier/neutre, mis à jour hebdo) qui sert de veto, pas de moteur.
- **Promu** : tout ce qui est événementiel, sessions, niveaux intraday.
- **Nouveau** : le brief du matin, la hiérarchie de liquidité des paires, les règles de session par fuseau, le time stop.

---

# I. Stratégie fondamentale — version day trading

## 1. Le pilier devient le "driver du jour"

En day trading, la question n'est plus "quelle économie est relativement meilleure" mais **"quelle est l'histoire que le marché trade aujourd'hui ?"**. Ajoute un artefact quotidien obligatoire :

```text
BRIEF DU MATIN — généré à 07h00 (Paris), avant l'open de Londres
1. Récap session asiatique : ce qui a bougé et pourquoi
2. Repricing overnight des taux (2Y, FedWatch)
3. Driver dominant du jour : inflation / emploi / BC / risque / technique
4. Calendrier : heures exactes des publications, tier d'importance
5. Plan conditionnel par paire surveillée : "si CPI core > consensus → scénario X"
6. Biais de fond de chaque devise (haussier / neutre / baissier)
```

C'est exactement la routine d'un day trader pro. Le brief devient le contexte obligatoire de toute décision de la journée.

## 2. Le protocole post-news comme moteur principal

Tu n'as pas de consensus institutionnel horodaté fiable → **laisse le marché te dire la surprise** :

```text
T-30 min : blackout, aucune entrée sur les devises concernées
T+0 : publication — Hermes ne trade PAS le spike
T+15 à 45 min : lecture de la réaction (devise + taux 2 ans)
→ la réaction = le verdict du marché sur la surprise
→ mise à jour du biais
→ exécution uniquement sur setup technique (pullback/retest du niveau post-news)
```

Fenêtres de blackout chiffrées, heure de Paris :

| Événement | Horaire typique (Paris) | Blackout |
|---|---|---|
| Données US (CPI, NFP, PIB, PCE) | ~14h30 | 14h00 → 15h15 |
| FOMC | décision ~20h00, conf ~20h30 | aucune entrée USD après 19h00 ; réanalyse à 21h00 ou lendemain |
| BCE | décision ~14h15, conf ~14h45 | 13h45 → 15h30 |
| BoE | ~13h-14h | ±45 min |
| BoC | ~15h45-16h45 | ±45 min |
| SNB | ~09h30-10h30 | ±45 min |
| BoJ | horaire flottant, ~04h-07h (nuit) | voir §4 |
| RBA | ~04h30-05h30 | voir §4 |
| RBNZ / données Australie / PMI Chine | ~01h30-03h00 | voir §4 |

## 3. Les trois scores réduits à deux + un veto

```text
Score événementiel (demi-vie 1-2 jours) : moteur principal
Score tactique (demi-vie ~1 semaine) : modulateur
Biais de fond : mis à jour hebdo — sert uniquement de VETO
(un trade du jour contre le biais de fond = score plafonné à 0,5 % ou NO_TRADE)
```

Le **delta-score** reste : ce qui est tradeable, c'est la variation du score relatif depuis la veille, pas le niveau. Un PairScore inchangé depuis 3 jours n'est plus une information.

## 4. Le problème des devises asiatiques et du fuseau français

Tu vis en France mais **Hermes ne dort pas** — c'est un robot. Le vrai sujet n'est pas ton sommeil, c'est la supervision :

```text
Session asiatique (01h-09h Paris) : trading autorisé mais conditions durcies
→ risque plafonné à 0,5 % (version 1)
→ uniquement les setups de qualité maximale
→ alerte téléphone sur événement critique (BoJ surprise)
```

Et tu ajoutes une métrique obligatoire : **performance par session**. Si après 3-6 mois la session asiatique a une espérance négative, tu la coupes. Décision data-driven, pas idéologique.

## 5. Généralisation toutes paires — trois modules à ajouter

**a) Hiérarchie de liquidité (hard gate) :**

```text
Tier 1 — majors : EUR/USD, USD/JPY, GBP/USD, USD/CHF, USD/CAD, AUD/USD, NZD/USD
Tier 2 — crosses : EUR/GBP, EUR/JPY, GBP/JPY, EUR/AUD, AUD/JPY, etc.
Tier 3 — exotiques (USD/MXN, USD/TRY...) : exclus en version 1
(spreads et gaps incompatibles avec un risk engine sérieux)
```

**b) Contrôle de triangulation des crosses — réflexe de desk :**

```text
Signal sur EUR/JPY → vérifier la cohérence avec EUR/USD et USD/JPY (les deux jambes)
Signal sur AUD/NZD → vérifier AUD/USD et NZD/USD
Incohérence entre la croix et ses jambes → warning fort ou NO_TRADE
```

Une croix n'est jamais un marché indépendant : c'est un produit de deux jambes. La vérifier contre elles, c'est le contrôle de cohérence le plus rapide qui existe.

**c) Module refuge généralisé (remplace le Dollar Smile pour les paires non-USD) :**

```text
En risk-off : JPY et CHF se renforcent quelles que soient leurs données domestiques
En risk-on : AUD, NZD, CAD surperforment
CAD : suivre le pétrole en intraday (le WTI bouge → USD/CAD bouge dans l'heure)
AUD/NZD : suivre le sentiment Chine à l'open asiatique
```

Le USD Smile reste, mais uniquement comme sous-module des paires en dollar.

## 6. Ce qui ne change pas

- **Pricing-gap** : vue Hermes − pricing marché = l'alpha. Si l'écart est inférieur au seuil (~10 pb sur la trajectoire attendue), pas d'edge → score plafonné ou NO_TRADE.
- **Décroissance des scores** : événementiel demi-vie 1-2 jours, tactique ~1 semaine.
- **Calibration** : labels précis ("paire en hausse à +5 jours"), Brier score en shadow dès le jour 1, compression de la confiance LLM (0,9 affiché → ~0,65 utilisé dans le sizing).
- **Tracker de fonction de réaction par banque centrale** : priorité actuelle, variables surveillées, hiérarchie des speakers (seul le tier 1 modifie un score hors surprise), pricing de la prochaine décision vs vue Hermes.
- **Validation forward uniquement** : le LLM connaît l'histoire, les backtests fondamentaux ne prouvent rien — la preuve vient du shadow trading 6+ mois.

---

# II. Stratégie technique — version day trading

## 1. Nouvelle hiérarchie de timeframes

```text
Daily : contexte et obstacles majeurs uniquement
H4 : structure du swing en cours
H1 : setup principal
M15 : exécution et confirmation (autorisé uniquement pour affiner l'entrée)
```

Weekly ne sert plus qu'à repérer les zones majeures qui peuvent bloquer un TP. Le TP n'est plus "la prochaine structure Daily lointaine" mais **la prochaine zone intraday exploitable dans la journée**.

## 2. La carte des niveaux intraday — construite chaque matin

Ajoute ces niveaux à la carte des zones, recalculés à chaque session :

```text
- Plus-haut / plus-bas de la veille (PDH / PDL)
- Range asiatique (high / low de 01h à 08h Paris)
- High / low de la session en cours
- Zones H4 touchées pendant la nuit
```

Ce sont les niveaux que tout le marché intraday regarde — et ce sont des **pools de liquidité**.

## 3. Nouveau setup : rupture du range asiatique à l'open de Londres

C'est le setup day trading classique par excellence :

```text
09h-11h (Paris) : cassure du range asiatique dans le sens du biais fondamental
→ variante privilégiée : sweep + reclaim
   (le prix dépasse le high asiatique, chasse les stops, clôturer de retour à l'intérieur → fade)
→ ou breakout + retest du bord du range
```

## 4. VWAP de session promu

Il était classé optionnel — en day trading, il devient utile :

```text
VWAP de session (tick volume broker) :
→ pullback vers VWAP en journée directionnelle = zone d'entrée dynamique
→ prix étendu loin du VWAP + RSI extrême = ne pas poursuivre (renforce le filtre ATR)
```

## 5. Fenêtres de trading par groupe de devises (hard gates, heure de Paris)

```text
EUR, GBP, CHF : setups valides 09h → 17h30
USD, CAD : setups valides 14h00 → 21h30 (sauf blackout news)
JPY, AUD, NZD : setups valides 01h → 09h ET 09h → 17h (suivi européen)
Overlap Londres/NY (14h30-17h30) : fenêtre de liquidité maximale, tous setups
Aucune entrée après 21h30. Aucune entrée vendredi après 17h00.
```

## 6. Flat obligatoire + time stop

```text
Toutes positions fermées au plus tard 22h45 (Paris) — avant la dead zone du NY close
Vendredi : flat avant 21h00
Time stop : si le TP n'est pas atteint après X heures (à calibrer, ~6-8h)
ou si la session du setup est terminée → sortie au marché
```

Le time stop est une invention du day trading absente du document initial : un trade day trading qui n'a pas marché dans sa fenêtre n'a plus de raison d'exister. Bonus : le flat quotidien **élimine d'un coup** le risque de week-end, le swap, et simplifie tout le money management (plus de positions héritées de la veille).

## 7. Ce qui ne change pas (et reste à faire)

- **Filtre distance de stop** : > 2,5-3 × ATR(H1 maintenant) → WAIT.
- **Régime range** : Dow neutre + Band Width faible → NO_TRADE.
- **Math d'espérance écrite dans le doc** : R/R 1,5 = 40 % breakeven avant coûts ; coût de la bougie de confirmation mesuré en A/B (elle doit ajouter plus de win rate qu'elle ne coûte de R/R).
- **Décorrélation du Quality Score** : Tendance / Localisation / Timing / Contexte, comptés une fois chacun (max 25 / 25 / 20 / 30 pts).
- **Discipline des paramètres** : plateaux larges, test de sensibilité (si la performance s'effondre à N±1, c'est du curve-fitting), variantes journalisées.
- **Ablation reine** : entrée aléatoire dans la fenêtre du signal fondamental vs chaîne technique complète — si la technique ne bat pas l'aléatoire, la simplifier.
- **Sweep + reclaim** intégré aux setups ; stops placés au-delà des pools de liquidité : buffer = max(k × ATR, au-delà du niveau de liquidité).

---

# III. Pour la régularité — adapté au day trading multi-paires

## 1. Le levier n°1 : plus de paris indépendants

Flat quotidien + robot qui couvre 3 sessions × 15-20 paires Tier 1/2 = potentiellement 30-60 trades/mois au lieu de 10-20. C'est ça qui lisse une courbe, à risque par trade constant. Les plafonds (2 trades/jour, 3 positions) restent — mais "jour" devient la journée de trading Paris 23h → 23h.

## 2. Régulateur statistique de risque (le vrai lisseur)

```text
Espérance glissante sur 30 trades < 0 avec significativité → risque ÷ 2
Sur 40 trades toujours négatif → arrêt + revue
```

Ça transforme le kill switch binaire en régulateur progressif.

## 3. Statistiques par session, par paire, par setup, par jour de la semaine

En day trading multi-paires, l'edge n'est pas uniforme — peut-être nul en Asie, fort sur EUR/GBP à l'open de Londres. La régularité viendra de couper ce qui ne marche pas, pas de tout trader uniformément.

## 4. Métriques de régularité

- Ulcer Index ;
- temps de récupération sous plus-haut ;
- win rate hebdo glissant ;
- performance par session / paire / setup / jour de semaine.

---

# En une phrase

En day trading depuis la France sur toutes les paires, Hermes devient : un **brief fondamental à 07h00**, un **moteur post-news qui trade la digestion jamais le spike**, une **carte de niveaux intraday reconstruite chaque session**, des **fenêtres horaires par devise**, un **flat à 22h45**, et un **régulateur statistique** qui réduit le risque quand l'espérance décroche — le tout validé en forward pendant 6 mois avant un euro réel.
