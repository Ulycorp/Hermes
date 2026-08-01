# ADR 003 — Interface broker abstraite, Capital.com comme première implémentation

- **Statut** : accepté — protocole livré en phase 5, connecteur à écrire
- **Date** : 2026-07-31 (phase 0, après `broker-audit.md`)
- **Source** : PLAN §9, §66 ; MASTER §8.6, §22

## Contexte

Le PLAN §9 est catégorique : *« le reste du système ne dépend jamais
directement de l'API native du broker »*, et le connecteur ne doit être écrit
qu'après l'audit. Les phases 1 à 6 ont donc été construites contre un
protocole abstrait et un `MockBroker`, sans qu'aucune API broker ne soit
supposée.

Le broker retenu est **Capital.com** (API REST publique v1). L'audit complet
est dans `docs/architecture/broker-audit.md`.

## Décision

**`infrastructure/broker/adapter.py` définit un `Protocol` de huit méthodes** —
exactement la liste du PLAN §9 — et il est la seule frontière entre le système
et un broker.

Aucun concept propre à Capital.com (`epic`, `dealReference`, `CST`,
`X-SECURITY-TOKEN`) ne traverse cette frontière. Le connecteur traduit ; le
domaine ignore.

La hiérarchie d'erreurs distingue deux cas, et cette distinction est la plus
importante de tout le Gateway :

- `OrderRejected` — refus **explicite** du broker : l'issue est connue, un
  rejeu est sûr ;
- `BrokerUnavailable` — issue **inconnue** : ne jamais rejouer, marquer
  `OrderStatus.UNKNOWN` + `needs_reconciliation`.

## Conséquence majeure de l'audit : pas de clé d'idempotence client

Capital.com **génère** `dealReference` côté serveur et n'accepte aucun
identifiant fourni par le client. La règle EXEC-008 (« `client_order_id`
transmis au broker pour idempotence de bout en bout ») n'est donc pas
applicable telle quelle.

Décision : **l'idempotence reste locale**, portée par les trois contraintes
d'unicité de la table `orders`, et la résolution d'un `UNKNOWN` se fait par
**corrélation temporelle** (`GET /positions` + `GET /history/activity` sur la
fenêtre de la requête perdue), traitée comme un incident et non comme un cas
courant.

C'est un affaiblissement réel, mais il ne casse pas la sécurité : le refus de
rejeu et la persistance avant appel — tous deux déjà implémentés et testés —
restent les garanties actives. Reformulation d'EXEC-008 suivie en P0-010.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| Coder directement contre l'API Capital.com | interdit par PLAN §9 ; rendrait tout changement de broker structurel |
| MetaTrader 5 | dépend d'un terminal graphique installé sur le VPS, fragile pour un run 24/7 non surveillé |
| Attendre un broker offrant une clé d'idempotence | aucun candidat évident ; le mécanisme local + réconciliation couvre le risque |
| Utiliser `guaranteedStop` de Capital.com | se paie par une prime qui fausserait le calcul de risque (sens du sizing : structure → stop → budget) |

## Conséquences

- Le connecteur devra gérer un cycle de vie de session (jetons valides
  10 minutes) — invisible du reste du système.
- Trois secrets s'ajoutent à la configuration (clé API, identifiant, mot de
  passe), en `SecretStr`, sans valeur par défaut.
- `POST /accounts/topUp` est **interdit au système** : recréditer le compte
  démo falsifierait l'equity de référence, donc le budget de risque.
- Deux méthodes s'ajouteront au protocole avec le connecteur : `get_fills()`
  et une lecture d'instrument alimentant `InstrumentMetadata`.
- Huit points doivent être vérifiés sur un compte démo réel avant la première
  ligne du connecteur (broker-audit §8).
