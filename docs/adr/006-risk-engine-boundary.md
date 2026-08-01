# ADR 006 — Frontière du Risk Engine

- **Statut** : accepté — appliqué depuis la phase 4
- **Date** : 2026-07-31 (rédigé rétroactivement, phase 0)
- **Source** : MASTER §1.2, §10 ; sheet §58 ; PLAN §58, §145

## Contexte

L'invariant 2 est le plus fort du système : *« Hermes décide `TRADE` ; le Risk
Engine répond `APPROVED` / `REJECTED`. Il n'y a pas d'endpoint d'override, pas
de contournement, pas de LLM dans la boucle. »*

Une frontière ne vaut que si elle ne peut pas être franchie **par erreur**.
Trois façons de la franchir sans le vouloir : ajouter un endpoint « juste pour
un test », rendre un plafond configurable, ou faire confiance à une valeur que
l'appelant transmet.

## Décision

Le Risk Engine est un composant à frontière fermée, gardée par quatre
mécanismes qui ne dépendent d'aucune discipline humaine.

### 1. Surface d'API figée

Exactement les **six endpoints du PLAN §58**, tous en lecture ou en
évaluation. Aucun n'expose une mutation de règle. Un test vérifie la surface
réelle sur l'OpenAPI : ajouter un endpoint casse la CI.

Les transitions de compteurs (`order_placed`, `order_filled`,
`position_closed`) sont des **méthodes de service sans endpoint** : seuls le
Gateway et le Watcher les appellent, en processus.

### 2. Plafonds gelés par validation

Les valeurs de sheet §58 (2 % / jour, 0,5-0,75-1,0 %, 2 trades, 3 positions,
R/R 1,5) sont `frozen=True` et re-vérifiées par un validateur : les surcharger
lève une `ValidationError`. Les interdictions (martingale, moyenne à la
baisse, pyramidage, override) sont typées `Literal[False]` — **la valeur
`True` n'est pas exprimable**.

Ce n'est pas une configuration verrouillée : c'est une configuration où la
violation n'existe pas dans le type.

### 3. Rien de ce que l'appelant transmet n'est cru

- le R/R est **recalculé** (`|target−entry| / |entry−stop|`) ; le champ `rr`
  de la proposition n'est jamais lu ;
- `TradeProposal` **n'a aucun champ de taille** : le schéma rejette toute
  tentative d'en proposer une. Le sens est toujours
  structure → stop → budget → taille ;
- l'equity de référence vient de l'état journalier, pas de l'appelant
  (RISK-030) ;
- l'état est vérifié pour cohérence : une incohérence engage le kill switch
  (`STATE_MISMATCH`), elle ne se corrige pas en silence.

### 4. Le jeton d'approbation, et son absence dans le contexte LLM

Une approbation produit un `ApprovalToken` signé en HMAC, lié à la décision,
la paire, la direction, la bande d'entrée, le stop, le target, la taille
maximale et une expiration. Il circule **du Risk Engine vers l'Execution
Gateway** (MASTER §9).

Décision prise en phase 6 : l'outil MCP `evaluate_trade` **retire le jeton**
du verdict qu'il rend. Le jeton est un moyen d'écrire chez le broker ; il n'a
rien à faire dans le contexte d'un LLM, où il pourrait être journalisé,
recopié ou rejoué. Hermes n'y perd rien puisqu'il n'exécute jamais lui-même.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| Un endpoint d'override « pour les cas exceptionnels » | explicitement interdit ; un cas exceptionnel se traite en arrêtant le système, pas en contournant le veto |
| Plafonds configurables par environnement | rendrait la règle métier dépendante d'un fichier ; sheet §58 les qualifie de non négociables |
| Faire confiance au R/R transmis par Hermes | un LLM peut se tromper de calcul ou d'arrondi ; RISK-010 impose le recalcul |
| Risk Engine comme bibliothèque appelée par Hermes | supprimerait la frontière : le décideur ne peut pas héberger son propre veto |
| Exposer le jeton à Hermes pour « simplifier » | ferait transiter un moyen d'écriture broker par un contexte LLM |

## Conséquences

- Changer un plafond exige de modifier le code **et** le document, et de
  passer les tests de verrouillage : c'est voulu.
- Le Gateway appelle le `RiskService` en processus plutôt que par HTTP,
  puisque les six endpoints ne comportent aucune mutation — l'ajout d'un
  endpoint de mutation aurait rouvert la frontière.
- Chaque refus porte ses IDs `RISK-xxx`, persistés avec l'évaluation : un
  refus est auditable des mois plus tard.
- Le Risk Engine ne crée jamais d'opportunité et ne choisit jamais de
  direction : il ne sait que dire non.
