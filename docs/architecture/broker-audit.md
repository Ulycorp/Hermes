# Audit broker — Capital.com

> Livrable de la phase 0, étape 0.4 (PLAN §9, MASTER §35).
> Broker retenu : **Capital.com**, API publique REST v1.
> Date de l'audit : 2026-07-31.

Sources consultées : [Capital.com Public API](https://open-api.capital.com/)
et la [collection Postman officielle](https://github.com/capital-com-sv/capital-api-postman).

**Portée et limite honnête de cet audit.** Il porte sur la documentation
publique de l'API. Aucun compte démo n'a été ouvert et aucun appel réel n'a
été effectué : les comportements qui ne s'observent qu'en exécution (charge
utile exacte des erreurs, slippage réel, comportement au gap du week-end,
taille minimale sur EUR/USD) sont listés au §8 comme **à vérifier avant
d'écrire le connecteur**. La règle « ne jamais coder contre une API supposée »
reste donc active pour ces points-là.

---

## 1. Environnement démo

| | |
|---|---|
| Base URL démo | `https://demo-api-capital.backend-capital.com/` |
| Base URL réelle | `https://api-capital.backend-capital.com/` |
| Séparation | **URL distincte**, pas un drapeau dans la charge utile |

C'est la bonne nouvelle structurelle : le démo et le réel ne se distinguent
pas par un booléen qu'on peut oublier, mais par **l'adresse même du
serveur**. `BrokerEnvironment.DEMO` se déduit donc de la base URL, et le
verrou de la phase 1 (`infrastructure/config/safety.py`) plus le refus de
construire un serveur `broker-write` hors DEMO (phase 6) restent alignés avec
la réalité du broker.

⚠️ `POST /api/v1/accounts/topUp` permet de recréditer le compte démo.
**Cet endpoint ne doit jamais être appelé par le système** : il falsifierait
l'equity de référence, donc le budget de risque journalier (RISK-030) et
toute la comptabilité du burn-in. À interdire explicitement dans le
connecteur.

## 2. Authentification

```text
1. créer une clé API dans Settings > API integrations (2FA obligatoire)
2. POST /api/v1/session   (clé API + identifiants)
3. lire les en-têtes de réponse :
       CST                -> jeton d'autorisation
       X-SECURITY-TOKEN   -> identifiant de compte financier
```

- Les deux jetons sont **valides 10 minutes**.
- `GET /api/v1/ping` sert de keep-alive ; `GET /api/v1/session` relit la
  session courante ; `PUT /api/v1/session` change de compte actif.
- Chiffrement de mot de passe optionnel : `GET /api/v1/session/encryptionKey`
  puis chiffrement RSA avant `POST /session`.

**Conséquence pour un run de plusieurs semaines** : le connecteur doit gérer
un cycle de vie de session (rafraîchissement avant expiration, reprise après
`401`). C'est une responsabilité du connecteur, invisible du reste du
système — le `BrokerAdapter` ne l'expose pas.

**Secrets à ajouter à la configuration** : clé API, identifiant, mot de passe.
Trois `SecretStr`, aucun défaut, rédaction de logs déjà en place (phase 1).

## 3. Limites de débit

| Opération | Limite |
|---|---|
| Général | 10 requêtes / seconde / utilisateur |
| Création de position ou d'ordre | 1 requête / 0,1 s |
| Création de session | 1 requête / seconde / clé API |
| Positions et ordres — **compte démo** | **1 000 requêtes / heure** |
| Top-up démo | 10/s, 100 par compte et par jour |
| Génération de clé API | 100 tentatives / 24 h |

Le système ouvre au plus **2 nouveaux trades par jour** (RISK-004) et
surveille 3 positions : ces limites sont très au-dessus du besoin. Aucun
risque de saturation, y compris pour une réconciliation périodique
raisonnable (§6).

## 4. Données de marché

| Besoin | Endpoint | Verdict |
|---|---|---|
| Cotation courante | `GET /api/v1/markets/{epic}` → `bid`, `offer` | **couvert** |
| Spread | dérivé de `offer - bid` | **couvert** — débloque `get_spread` (P6-004) |
| Historique OHLC | `GET /api/v1/history/prices/{epic}` | **couvert** |
| Résolutions | `MINUTE`, `MINUTE_5`, `MINUTE_15`, `MINUTE_30`, `HOUR`, `HOUR_4`, `DAY`, `WEEK` | **couvre exactement H1 / H4 / D1 / W1** |
| Paramètres | `resolution`, `max`, `from`, `to` (`YYYY-MM-DDTHH:MM:SS`) | pagination par fenêtre |
| Horaires de marché | `openingHours` et `marketStatus` dans `/markets/{epic}` | **couvert — et fait autorité** |
| Flux temps réel | `wss://api-streaming-capital.backend-capital.com/connect` : `marketData.subscribe`, `OHLCMarketData.subscribe` (40 instruments max, ping ≤ 10 min) | disponible pour le Watcher (phase 9) |

Deux déblocages concrets :

- **`BrokerMarketDataProvider` (P2-001) est réalisable** : les résolutions
  correspondent aux quatre timeframes structurels, sans conversion.
- **Le calendrier de sessions inventé en phase 6 devient secondaire**. Le
  broker publie `marketStatus` et `openingHours` par instrument : c'est une
  source qui fait autorité, là où nos fenêtres UTC fixes sont une convention
  documentée. P6-002 (heure d'été) et P6-003 (jours fériés) se règlent en
  préférant la réponse broker quand elle est disponible.

## 5. Ordres, stops et objectifs

### Création — `POST /api/v1/positions`

| Champ | Rôle |
|---|---|
| `epic` | instrument |
| `direction` | `BUY` / `SELL` |
| `size` | taille |
| `stopLevel` / `stopDistance` / `stopAmount` | stop, au choix en niveau, distance ou montant |
| `profitLevel` / `profitDistance` / `profitAmount` | objectif, idem |
| `guaranteedStop` | défaut `false` |
| `trailingStop` | défaut `false` |

Stop et objectif sont posés **dans le même appel** que l'ouverture : il
n'existe pas de fenêtre pendant laquelle une position serait ouverte sans
stop. C'est exactement ce que le Gateway suppose.

`guaranteedStop` et `trailingStop` doivent rester à `false` : le stop garanti
se paie par une prime qui fausserait le calcul de risque, et le trailing
n'est pas dans la stratégie (le TP simple est privilégié — stratégie
technique §18).

### Modification — `PUT /api/v1/positions/{dealId}`

Accepte `stopLevel`, `profitLevel` (et variantes) mais **pas `size`, ni
`epic`, ni `direction`**.

C'est une confirmation heureuse : `ModificationRequest` n'a délibérément
aucun champ de quantité (EXEC-015, pas de pyramidage), et l'API ne permet pas
davantage. Le contrôle « un stop ne s'éloigne jamais » (EXEC-014) reste à la
charge du Gateway — l'API, elle, accepterait n'importe quel niveau.

### Clôture et annulation

- `DELETE /api/v1/positions/{dealId}` — ferme une position.
- `GET`/`POST`/`PUT`/`DELETE /api/v1/workingorders[/{dealId}]` — ordres en
  attente (limit/stop).

### Confirmation — `GET /api/v1/confirms/{dealReference}`

Réponse : `dealStatus` (ex. `ACCEPTED`), `status` (ex. `OPEN`), `dealId`,
`level`, `direction`, `size`, et `affectedDeals`.

## 6. Les deux écarts avec notre modèle

### 6.1. Aucune clé d'idempotence fournie par le client — écart majeur

**`dealReference` est généré par le serveur** (préfixe `o_`). L'API n'accepte
aucun identifiant client, aucun en-tête d'idempotence.

Or EXEC-008 énonce : *« `client_order_id` unique, transmis au broker pour
idempotence de bout en bout »*. **Cette règle n'est pas applicable telle
quelle à Capital.com.**

Conséquence précise : si une requête d'ouverture expire sans réponse, on ne
possède pas le `dealReference` et on ne peut donc pas demander au broker
« est-ce que mon ordre est passé ? » par identifiant. Le rejeu aveugle
ouvrirait une seconde position.

Ce que le système fait déjà, et qui reste correct :

- l'ordre est **persisté avant** l'appel broker (phase 5) ;
- une réponse perdue devient `OrderStatus.UNKNOWN` + `needs_reconciliation`,
  et **n'est jamais rejouée** (EXEC-012) ;
- les trois contraintes d'unicité locales (`execution_request_id`,
  `client_order_id`, `approval_id`) empêchent tout doublon **de notre côté**.

Ce que le connecteur devra ajouter : résoudre un `UNKNOWN` en interrogeant
`GET /api/v1/positions` et `GET /api/v1/history/activity?from=…&to=…`
(filtrage FIQL sur `epic`, `status`, `type`) sur la fenêtre temporelle de la
requête perdue, plutôt que par identifiant. C'est une réconciliation par
corrélation temporelle, moins nette qu'une clé d'idempotence — donc à traiter
comme un incident et non comme un cas courant.

**EXEC-008 doit être reformulée** : l'unicité de `client_order_id` reste une
garantie *locale* ; sa transmission au broker devient conditionnelle à la
capacité du broker. Suivi au backlog **P0-010**.

### 6.2. Un ordre peut produire plusieurs deals

La documentation est explicite : *« several positions can be opened at a
time: this info will be shown in the `affectedDeals` »*.

Notre modèle associe un `Order` à une `Position` (phase 5). Deux options,
à trancher avec le connecteur :

1. traiter `affectedDeals` de longueur > 1 comme une **anomalie** →
   réconciliation et kill switch (posture prudente, cohérente avec EXEC-013) ;
2. modéliser une relation 1..n `Order → Position`.

Recommandation : l'option 1 pour le MVP. Avec 2 trades par jour et une taille
calculée à l'unité près, un fractionnement est plus probablement le signe
d'un comportement non compris que d'un fonctionnement normal — et le
document impose la prudence quand une règle est ambiguë. Rejoint P5-004.

## 7. Correspondance avec le `BrokerAdapter`

L'interface abstraite exigée par PLAN §9 **existe déjà** depuis la phase 5
(`infrastructure/broker/adapter.py`) avec exactement les huit méthodes
demandées. L'audit confirme qu'elle se projette sans distorsion :

| `BrokerAdapter` | Capital.com |
|---|---|
| `get_account()` | `GET /api/v1/accounts` |
| `get_positions()` | `GET /api/v1/positions` |
| `get_orders()` | `GET /api/v1/workingorders` |
| `place_order(request)` | `POST /api/v1/positions` puis `GET /confirms/{dealReference}` |
| `cancel_order(id)` | `DELETE /api/v1/workingorders/{dealId}` |
| `modify_stop(id, stop)` | `PUT /api/v1/positions/{dealId}` (`stopLevel`) |
| `modify_target(id, target)` | `PUT /api/v1/positions/{dealId}` (`profitLevel`) |
| `close_position(id)` | `DELETE /api/v1/positions/{dealId}` |

**Aucune méthode du protocole n'est sans correspondance.** Le connecteur
n'aura donc pas à faire fuiter de concept propre à Capital.com (`epic`,
`dealReference`, `CST`) vers le reste du système — ce qui était l'objectif de
l'interface.

Deux ajouts justifiés par l'audit, à faire **avec** le connecteur :

- `get_fills()` — `GET /api/v1/history/activity` et `/history/transactions`
  couvrent le besoin ; ceci débloque la seconde moitié de P6-004 ;
- une méthode d'instrument (`get_instrument(epic)`) alimentant
  `InstrumentMetadata` depuis `minDealSize`, `maxDealSize`, `lotSize`,
  `currency`, `marginFactor` — c'est la réponse à P4-003.

## 8. Ce qui exige un compte démo avant d'écrire le connecteur

Ces points ne sont pas vérifiables sur documentation. Ils doivent l'être
**avant** la ligne de code, conformément à la règle de la phase 0.

1. Charge utile exacte des erreurs (codes, champs) — indispensable pour
   distinguer `OrderRejected` (rejeu sûr) de `BrokerUnavailable` (issue
   inconnue, jamais de rejeu). C'est la distinction la plus critique de tout
   le Gateway.
2. `epic` réel des paires travaillées et `minDealSize` / `lotSize` associés.
3. Sémantique exacte de `size` en CFD (unités ? lots ? montant notionnel ?) —
   le sizing en dépend directement.
4. Comportement au gap de week-end et à la réouverture du dimanche.
5. Contenu réel d'`openingHours`.
6. Slippage constaté entre `level` demandé et `level` exécuté, pour calibrer
   la bande d'entrée signée du jeton (P5-002).
7. Ce que renvoie `GET /positions` juste après une clôture (latence de
   propagation), pour ne pas déclencher un faux `MISSING_BROKER`.
8. Frais de financement overnight : Capital.com est un courtier **CFD**, pas
   du spot. Le PnL réalisé inclut des frais que le post-trade devra
   attribuer, sous peine de fausser l'évaluation des décisions (phase 11).

## 9. Verdict

**Capital.com est compatible avec l'architecture.** Aucune méthode du
`BrokerAdapter` n'est orpheline, l'environnement démo est séparé par URL, les
résolutions historiques correspondent aux timeframes de la stratégie, et le
bid/ask ainsi que les horaires de marché débloquent trois éléments de backlog
(P2-001, P6-002/003, P6-004).

Un écart significatif est identifié : **l'absence de clé d'idempotence
client**, qui affaiblit EXEC-008 sans casser la sécurité — la garantie
d'idempotence reste portée par la base locale et par le refus de rejeu, tous
deux déjà implémentés et testés.

Le connecteur (§66, phase 5) n'est plus bloqué par l'ignorance de l'API. Il
reste bloqué par les huit points du §8, qui exigent une clé API démo. C'est
l'étape suivante concrète.
