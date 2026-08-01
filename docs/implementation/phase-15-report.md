# Rapport de fin de phase 15 — Hardening VPS

> Format imposé par PLAN §141. Date : 2026-08-01.
> **Dernière phase de l'implémentation assistée.** La phase 16 (burn-in démo
> longue durée) est prise en charge par l'exploitant.

La question de cette phase n'est pas « est-ce que ça tient ? » mais « quand ça
casse, est-ce que le système est **incapable de mentir** sur son exposition ? ».
Tout ce qui suit découle de là.

---

## 1. Fichiers créés / modifiés

### Séquence de démarrage — `apps/bootstrap/` (§123)

Le vrai livrable de code. Sept vérifications, dans l'ordre de
FONCTIONNEMENT §7, avant tout `TRADING_ENABLED` : base, horloge, broker,
positions, ordres, état du Risk Engine, conditions de surveillance, setups
actifs, événements non traités.

Le cœur de la conception tient dans **quatre issues distinctes**, là où un
booléen aurait suffi à passer les tests mais pas à dire la vérité :

| Issue | Sens | Trading | Kill switch |
|---|---|---|---|
| `OK` | vérifié | autorisé | non |
| `SKIPPED` | composant non câblé | bloqué | non |
| `UNAVAILABLE` | on ne sait pas | bloqué | non |
| `INCOHERENT` | contradiction constatée | bloqué | **oui** |

`UNAVAILABLE` et `INCOHERENT` bloquent tous deux, mais **ignorer n'est pas
constater**. Un broker injoignable au démarrage n'est pas la même chose qu'un
inventaire qui diverge : seul le second engage le verrou, conformément à
FONCTIONNEMENT §7 (« si incohérence : KILL_SWITCH »).

Cas particulier assumé : **base injoignable → `halted=True`, sans kill
switch**. L'état du Risk Engine, verrou compris, est persisté en base. Se
déclarer verrouillé sans pouvoir l'écrire serait un mensonge ; le processus
sort en code 1 et l'orchestrateur le relance.

- **`clock.py`** — `PostgresReferenceClock`, seconde horloge indépendante.
  `clock_timestamp()` plutôt que `now()` : le second rend l'heure de début de
  transaction et mesurerait la durée de la transaction autant que la dérive.
  **Limite assumée et documentée** : si PostgreSQL partage l'hôte, les deux
  horloges sont la même et la comparaison ne prouve rien (P15-002).

### Racine de composition — `apps/runtime.py`

Le Watcher, le Scheduler et l'Event Worker n'avaient **aucun point d'entrée
exécutable** : ils existaient comme classes, pas comme services. `apps/runtime.py`
les assemble, avec deux principes :

- **une transaction par tour** : chaque itération ouvre une session, construit
  ses dépôts dessus, exécute `run_once`, valide ou annule. Un tour raté ne
  laisse jamais un demi-état en base, et une session empoisonnée ne survit pas
  à son tour ;
- **une dépendance absente reste absente** : aucun `MockBroker` n'est branché
  en exploitation. Un mock en production fabriquerait des positions plausibles
  — exactement le mensonge que le système entier est conçu pour empêcher.

`SIGTERM` est relayé vers un `asyncio.Event` : un `docker stop` laisse le tour
en cours valider sa transaction au lieu de l'interrompre au milieu.

### Déploiement — `deploy/`

- **`docker/docker-compose.prod.yml`** — pile autonome (et non une surcharge,
  pour ne dépendre d'aucune sémantique de fusion non vérifiable ici) :
  `restart: unless-stopped` partout sauf les tâches ponctuelles (§121),
  `condition: service_healthy` sur chaque dépendance (§122), rotation des
  journaux sur chaque service (§125), plafonds mémoire, et **un seul port
  publié, sur la boucle locale**.
- **`systemd/`** — trois unités de service, deux timers (sauvegarde,
  horloge), durcissement (`NoNewPrivileges`, `ProtectSystem=strict`),
  `StartLimitBurst` dans `[Unit]` — depuis systemd 229, ces clés sont ignorées
  dans `[Service]`.
- **`backup/backup.sh` + `restore-test.sh`** (§124) — quotidienne, chiffrée
  AES-256/PBKDF2, rétention 30 jours **appliquée après le dump** (purger avant
  un dump raté laisserait un VPS sans aucune sauvegarde), suivie d'un test de
  restauration réel : restauration dans une base jetable, vérification de la
  version Alembic et des tables structurantes. Une sauvegarde jamais restaurée
  n'est pas une sauvegarde.
- **`secrets/check-permissions.sh`** (§127) — permissions, absence de secret
  dans l'image et dans l'historique de construction, détection d'un réglage de
  trading réel dans `.env`.
- **`logrotate/hermes-forex`** (§125), **`systemd/clock-check.sh`** (§126).

### Correctifs révélés par les tests

Trois défauts réels sont apparus en écrivant les tests, et ont été corrigés
plutôt que contournés :

1. **`infrastructure/db/session.py`** — `session_scope` était déclaré comme
   générateur asynchrone sans `@asynccontextmanager` : inutilisable en `async
   with`. Il n'était appelé nulle part, donc personne ne l'avait vu.
2. **`gateways/execution/gateway.py`** — le rejeu d'une requête après
   redémarrage rendait `accepted=True` **sans `position_id`**. Un appelant qui
   retente voyait « accepté, mais aucune position » et pouvait conclure qu'il
   restait quelque chose à faire. Le rejeu rend désormais le même résultat que
   l'appel initial.
3. **`domain/models/monitoring.py`** — `mae`/`mfe` déclarés `FiniteDecimal`
   avec un défaut `int`.

S'y ajoute l'apurement de la dette de lint et de typage accumulée par les
phases 9 à 14, jamais passées à `ruff`/`mypy` : 53 anomalies ruff et 26 erreurs
mypy, dont trois `type: ignore` devenus faux et une branche morte.

## 2. Architecture réalisée

```text
boot ──> DATABASE ──(échec)──> halted, code 1, aucun kill switch
   │
   ├─> CLOCK ─────────┐
   ├─> BROKER ────────┤
   ├─> POSITIONS ─────┤ INCOHERENT ──> kill switch ──> TRADING_DISABLED
   ├─> ORDERS ────────┤ UNAVAILABLE ─────────────────> TRADING_DISABLED
   ├─> RISK_STATE ────┤ SKIPPED ─────────────────────> TRADING_DISABLED
   ├─> WATCH_CONDITIONS
   ├─> SETUPS
   └─> PENDING_EVENTS ┘ tout OK ─────────────────────> TRADING_ENABLED
                                                            │
                                        watcher / scheduler / event-worker
                                        (une transaction par tour)
```

## 3. Migrations

Aucune.

## 4-5. Tests — 141

**Démarrage (29)** : un système propre autorise le trading ; les sept
vérifications de §123 sont toutes exécutées ; un reboot avec position ouverte
cohérente reprend (FONCTIONNEMENT §39) ; base indisponible → `halted` **sans**
prétendre au kill switch ; dérive d'horloge → incohérence → verrou ; horloge
injoignable → blocage **sans** verrou ; compteur du Risk Engine en désaccord
avec l'inventaire → incohérence ; kill switch hérité survit au reboot et n'est
jamais libéré par lui ; un setup périmé est compté, pas annulé.

**Chaos (29)** — les sept scénarios de §128, nommément, plus le reboot avec
positions ouvertes de MASTER §50 :

| Scénario | Ce qui est vérifié |
|---|---|
| kill watcher | les conditions survivent en base, le remplaçant les réévalue |
| kill DB | la boucle survit et reprend ; le démarrage refuse de tourner sans base |
| restart gateway | rejeu → même position, aucun compteur incrémenté deux fois |
| network timeout | issue indéterminée → `UNKNOWN`, jamais rejouée |
| broker timeout | exposition inconnue → kill switch ; reconnexion ne libère rien |
| duplicate fill | clôture comptée une fois, doublon rejeté par l'outbox |
| delayed event | traité malgré le retard ; un abandon finit visible |

Un test paramétré vérifie que chacun des sept intitulés du document apparaît
bien dans le fichier : la liste ne peut pas se réduire en silence.

**Déploiement (83)** : inventaire des services ; politique de redémarrage
(`unless-stopped`, jamais `always`) ; dépendances sur la **santé** ; un seul
port publié, sur la boucle locale ; rotation des journaux sur chaque service ;
aucun secret dans le compose ni copié dans l'image ; rétention appliquée après
le dump ; test de restauration protégeant la production ; unités systemd
non privilégiées, `StartLimit*` dans la bonne section ; scripts en
`set -euo pipefail` ; aucun mot de passe en ligne de commande (visible dans
`ps` pour tout l'hôte).

**Total du dépôt : 1174 tests, `make ci` vert.**

## 6. Commandes

```bash
python -m apps.bootstrap        # vérification de démarrage seule
python -m apps.watcher | apps.scheduler | apps.event_worker

docker compose -f deploy/docker/docker-compose.prod.yml --project-directory . up -d

sudo systemctl enable --now hermes-watcher hermes-scheduler hermes-event-worker
sudo systemctl enable --now hermes-backup.timer hermes-clock-check.timer
deploy/secrets/check-permissions.sh
```

Procédure complète : `docs/runbooks/vps-operations.md`.

## 7. Configuration nécessaire

| Variable | Rôle |
|---|---|
| `HERMES_EXECUTION_SIGNING_KEY` | **sans défaut** ; absente, toute exécution est bloquée |
| `POSTGRES_*` | base |
| `BACKUP_PASSPHRASE_FILE` | clé AES des sauvegardes, hors du VPS |
| `BACKUP_RETENTION_DAYS` | 30 par défaut |

`BootstrapConfig` : dérive d'horloge tolérée (2 s), délai par vérification
(30 s), sévérité des `DEAD_LETTER` (critique par défaut).

## 8. Limitations

1. **La pile démarre en `TRADING_DISABLED`**, et c'est correct : le connecteur
   broker (P5-006) et l'invocation Hermes (P7-001) n'existent pas. Les
   vérifications concernées répondent `SKIPPED` au lieu d'inventer un verdict.
2. `broker-mcp`, `other-mcp` et `hermes` sont absents de la pile — ce ne sont
   pas des démons (stdio, invocation par cycle). L'écart avec la liste de §120
   est documenté dans le compose et vérifié par test.
3. Événements bloqués en `PROCESSING` après un crash : signalés, **jamais
   requeués automatiquement** (P15-001) — rejouer un événement dont on ignore
   l'avancement est précisément ce qu'interdit EXEC-012.
4. Sonde d'horloge vaine si PostgreSQL partage l'hôte (P15-002).
5. Aucune alerte sortante : la supervision est en *pull* (P15-003).
6. Surveillance disque manuelle (P15-004).
7. Les scripts shell ne sont pas exécutés en CI (P15-005) ni le compose validé
   par Docker (P15-006, P1-006) : ni hôte POSIX + PostgreSQL, ni Docker sur la
   machine de développement. Leurs **invariants** sont testés, pas leur
   exécution.
8. Dépendances non épinglées par lockfile (P1-004).

## 9. Risques connus

| Risque | Mitigation |
|---|---|
| Reprise après reboot avec exposition divergente | séquence §123, kill switch sur incohérence |
| Un service tourne en se croyant vérifié | `SKIPPED`/`UNAVAILABLE` bloquent le trading |
| Un incident technique liquide des positions | kill switch = `NO_NEW_ORDERS`, aucune fermeture |
| Un ordre rejoué ouvre une position en double | `UNKNOWN` jamais rejoué, rejeu idempotent testé |
| Disque saturé par les journaux | trois mécanismes de rotation, un par flux |
| Sauvegarde illisible le jour où elle sert | test de restauration à chaque sauvegarde |
| Horloge fausse invalidant les dates | double contrôle : NTP hôte + comparaison au démarrage |
| Secret dans une image Docker | vérifié par script et par test |
| Une transaction coupée en plein tour | une transaction par tour, `SIGTERM` relayé |

## 10. Critères de sortie

| Critère | État |
|---|---|
| Compose production-like (§120) | fait, trois absences documentées et justifiées |
| `restart: unless-stopped` (§121) | fait, vérifié par test |
| Attente de la **santé** des dépendances (§122) | fait, compose + auto-vérification des services |
| Réconciliation au boot avant `TRADING_ENABLED` (§123) | fait |
| Incohérence → KILL_SWITCH (FONCTIONNEMENT §7, §39) | fait |
| Sauvegardes quotidiennes chiffrées + test de restauration (§124) | fait |
| Rotation des journaux (§125) | fait, trois flux |
| Synchronisation d'horloge (§126) | fait, deux couches |
| Secrets hors image, permissions strictes (§127) | fait, vérifié |
| Sept tests de chaos (§128) | fait |
| Reboot avec positions ouvertes (MASTER §50) | fait |
| `make ci` vert | 1174 tests |

## 11. Phase suivante

**Phase 16 — Long Demo Burn-In** (PLAN §129, MASTER §51) : **hors périmètre de
l'implémentation assistée**, prise en charge par l'exploitant.

Trois travaux la conditionnent, et aucun n'est du code à écrire ici :

1. **P5-006** — connecteur démo Capital.com (huit points de `broker-audit.md`
   §8, nécessite une clé API démo) ;
2. **P7-001** — première invocation réelle du binaire Claude Code, en mode
   OBSERVE ;
3. **P6-005** — source macro réelle, sans laquelle l'analyse fondamentale
   refuse de répondre.

Tant qu'ils ne sont pas levés, le système démarre, se vérifie, se surveille et
**refuse de trader** — ce qui est exactement le comportement attendu.
