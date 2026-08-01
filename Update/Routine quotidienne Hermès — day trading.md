# Routine quotidienne Hermès — day trading (lundi au vendredi)

> Routine journalière complète pour la configuration Hermès, calée sur l'**heure de Paris**, construite comme la journée d'un day trader Forex professionnel.
>
> Principe directeur à graver dans le système : **un grand trader passe 80 % de sa journée à ne pas trader** — la routine est donc faite de fenêtres d'action courtes et de longues phases d'observation.
>
> Rappel : le système tourne en **UTC en interne**, les horaires ci-dessous sont affichés en heure de Paris (attention aux 2-3 semaines de transition DST par an).

---

## 23h00 (la veille) — Reset

```text
Clôture de New York ≈ 23h00 Paris
→ Reset du Risk Engine : compteurs, locks, equity de référence recalculée
→ Self-check système : connexion broker, flux de données, spreads, kill switch OK
→ Si une anomalie : NO_TRADE demain par défaut
```

Un trader pro ne commence pas sa journée le matin : il la commence la veille en s'assurant que la machine est saine.

---

## 01h00 – 07h00 — Session asiatique (mode veille renforcée)

Hermès ne dort pas, mais il est en **mode sentinelle** :

```text
Watcher actif sur JPY, AUD, NZD (+ CNH comme contexte)
Hermès ne se réveille QUE sur trigger :
  - BoJ (horaire flottant ~04h-07h)
  - RBA (~04h30-05h30)
  - RBNZ / données Australie / PMI Chine (~01h30-03h00)
Blackout ±45 min autour de chaque publication
Trading autorisé uniquement si :
  - setup de qualité maximale
  - risque plafonné à 0,5 %
  - aligné avec le biais de fond
Événement critique (BoJ surprise, intervention) → alerte téléphone
Tout mouvement est journalisé pour le brief du matin
```

Règle pro : la session asiatique sert surtout à **construire le contexte** (range asiatique, sentiment Chine, flux JPY) — pas à accumuler les trades.

---

## 07h00 – 08h00 — LE BRIEF DU MATIN (le rituel central)

C'est le moment le plus important de la journée. Hermès produit le brief :

```text
1. Récap Asie : ce qui a bougé, pourquoi, ce que ça change
2. Repricing overnight des taux (2Y, FedWatch, différentiels)
3. DRIVER DU JOUR : inflation / emploi / banque centrale / risque / technique
4. Calendrier : heures exactes, tier d'importance, fenêtres de blackout
5. Biais de fond + scores événementiels/tactiques mis à jour
6. Carte des niveaux intraday :
   - plus-haut / plus-bas de la veille (PDH/PDL)
   - range asiatique (high/low 01h-08h)
   - zones H4 touchées pendant la nuit
7. WATCHLIST : 3 à 6 paires candidates maximum
8. Plan conditionnel par paire : "si CPI core > consensus → scénario X → zone d'entrée Y"
9. État du Risk Engine : budget du jour, niveau de risque autorisé (régulateur statistique)
```

Le point 7 est crucial : **un grand trader ne regarde pas 20 paires — il en choisit 4 le matin et les travaille en profondeur.** La watchlist ne peut être modifiée en journée que par un événement qui change le driver du jour.

---

## 08h00 – 09h00 — Pré-open Londres

```text
Vérification spreads / liquidité / gaps d'ouverture
Finalisation des plans conditionnels (ordres pending prêts, risque réservé)
AUCUNE ENTRÉE — le premier mouvement de 08h est souvent un piège
```

---

## 09h00 – 11h30 — Open de Londres (fenêtre prime n°1)

```text
Setups autorisés :
  - rupture du range asiatique (breakout + retest, ou sweep + reclaim)
  - pullback sur niveau intraday (PDH/PDL, zone H4, VWAP de session)
  - continuation du mouvement asiatique si cohérent avec le driver du jour
Discipline : idéalement 1 trade maximum dans cette fenêtre
  → préserver le 2ᵉ slot pour l'overlap US
Devises en jeu : EUR, GBP, CHF, JPY
```

---

## 11h30 – 14h00 — Creux de midi

```text
Volatilité en baisse, faux signaux fréquents
Pas de nouvelle entrée sauf setup A+ (retest parfait d'un niveau du matin)
Gestion des positions ouvertes uniquement
13h45 – 15h30 : BLACKOUT BCE les jours de décision (~14h15 décision, ~14h45 conférence)
14h00 : préparation des scénarios pour les données US de 14h30
```

---

## 14h00 – 15h15 — Données US (fenêtre critique)

```text
14h00 : blackout actif sur USD et CAD (BoC ~15h45-16h45)
14h30 : publication (CPI, NFP, PIB, PCE...)
  → HERMÈS NE TRADE PAS LE SPIKE
14h30 – 15h15 : lecture de la réaction (devise + taux 2 ans)
  → la réaction du marché = le verdict sur la surprise
  → mise à jour des biais et du plan
  → préparation de l'exécution post-news : pullback / retest du niveau post-news
```

---

## 15h15 – 17h30 — Overlap Londres/NY (fenêtre prime n°2)

```text
Liquidité maximale de la journée
Exécution des plans post-news et des setups US/CAD
2ᵉ trade possible selon les règles du Risk Engine
VENDREDI : 17h00 = fin définitive des entrées
```

---

## 17h30 – 20h00 — Après-midi new-yorkais

```text
Momentum en déclin : aucune nouvelle entrée sauf journée exceptionnelle
Gestion des positions ouvertes
Jours FOMC : aucune entrée USD après 19h00
```

---

## 20h00 – 21h30 — Jours FOMC uniquement

```text
20h00 : décision — observation uniquement
20h30 : conférence de presse — analyse textuelle Hermès
21h00 : réanalyse complète
  → soit exécution sur setup technique propre avant 21h30
  → soit intégration au brief de demain (choix par défaut recommandé en V1)
```

---

## 21h30 – 22h45 — Clôture

```text
21h30 : PLUS AUCUNE ENTRÉE, toutes devises
21h30 – 22h30 : time stop — chaque position encore ouverte est évaluée :
  "ce trade a-t-il encore une raison d'exister dans sa fenêtre ?"
  → non → sortie au marché
22h45 : FLAT OBLIGATOIRE — tout est fermé, sans exception
Vendredi : flat avant 21h00
```

---

## 22h45 – 23h00 — Le journal (le rituel qui fait progresser)

```text
Pour chaque décision de la journée :
  - thèse / exécution / résultat / slippage / respect des règles
  - les NO_TRADE importants aussi (un bon refus est une victoire à journaliser)
Comparaison : plan du matin vs réalité → le brief était-il bon ?
Mise à jour des métriques :
  - espérance glissante 30 / 40 trades
  - stats par session, paire, setup, jour de semaine
Régulateur statistique :
  - espérance 30 trades < 0 significative → risque ÷ 2 demain
  - espérance 40 trades < 0 → arrêt + revue complète
23h00 : reset → demain
```

---

# Règles transversales (valables à toute heure)

```text
2 nouveaux trades max / jour — 3 positions max — win-lock actif
2 SL dans la journée → arrêt immédiat
La watchlist du matin ne change que sur événement majeur
Vendredi : risque réduit d'un cran, flat 21h00
Blackout events > tout setup, même parfait
En cas de doute : NO_TRADE — demain existe toujours
```

---

# Variation hebdo — Vendredi 21h00 (après le flat)

```text
Revue hebdomadaire :
  - mise à jour du biais de fond par devise (le veto de la semaine prochaine)
  - performance par session / paire / setup
  - calibration des scénarios (Brier score)
  - dérive du quality score
  - décision : couper une session ou une paire non rentable ?
```

---

# La logique d'ensemble

**Matin = préparation, open de Londres et overlap US = action, tout le reste = observation et discipline.**

Les deux fenêtres prime (09h-11h30 et 15h15-17h30) concentrent l'essentiel des prises de risque — exactement comme un vrai day trader qui gagne sa vie sur 3-4 heures de marché, pas sur 16.
