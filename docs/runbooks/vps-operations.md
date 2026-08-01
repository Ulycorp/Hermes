# Runbook — exploitation VPS

> Phase 15 (PLAN §120-128, MASTER §50). Complète `local-development.md`, qui
> couvre la machine de développement.
>
> **Le système est en démo.** `demo_mode=true` est le défaut, le passage en
> réel exige cinq contrôles simultanés **et** reste refusé sans condition tant
> qu'une procédure de migration n'existe pas (`infrastructure/config/safety.py`).
> Rien dans ce runbook ne l'assouplit.

---

## 1. Ce que la pile contient — et ce qu'elle ne contient pas

| Service | Nature | État |
|---|---|---|
| `postgres` | base, source de vérité opérationnelle | opérationnel |
| `migrations` | tâche ponctuelle (`alembic upgrade head`) | opérationnel |
| `control-api` | supervision, lecture + six actions auditées | opérationnel |
| `technical-engine`, `zone-engine`, `risk-engine`, `execution-gateway` | services HTTP | opérationnels |
| `watcher`, `scheduler`, `event-worker` | processus Python autonomes | opérationnels |
| `broker-mcp`, `other-mcp` | **absents volontairement** | serveurs stdio lancés par Hermes (ADR 004), pas des démons |
| `hermes` | **absent volontairement** | invocation *headless* par cycle, pas un processus résident (P7-001) |

Deux dépendances réelles manquent encore, et le système le **dit** au lieu de
le masquer :

- le **connecteur du broker de démonstration** demande un compte Capital.com
  réel (`broker-audit.md` §8). Aucun `MockBroker` n'est branché en
  exploitation : un mock fabriquerait des positions plausibles, exactement le
  mensonge que tout le système est conçu à empêcher ;
- l'**invocation Hermes** n'a jamais été validée contre le binaire installé
  (P7-001), donc le réveil d'Hermes est désactivé.

Conséquence attendue : **la pile démarre en `TRADING_DISABLED`**, les
vérifications `BROKER` / `POSITIONS` / `ORDERS` répondent `SKIPPED`, et le
journal de démarrage l'écrit noir sur blanc. Ce n'est pas une panne.

---

## 2. Installation

### 2.1. Utilisateur et arborescence

```bash
sudo useradd --system --create-home --home-dir /opt/hermes-forex hermes
sudo mkdir -p /opt/hermes-forex /etc/hermes-forex /var/backups/hermes-forex /var/log/hermes-forex
sudo chown -R hermes:hermes /opt/hermes-forex /var/log/hermes-forex
sudo chown root:hermes /etc/hermes-forex && sudo chmod 750 /etc/hermes-forex
```

### 2.2. Secrets (§127)

```bash
sudo -u hermes cp /opt/hermes-forex/.env.example /opt/hermes-forex/.env
sudo chmod 600 /opt/hermes-forex/.env

# Clé HMAC des jetons d'approbation : aucune valeur par défaut. Qui la détient
# peut forger une approbation, donc contourner le Risk Engine (EXEC-018).
python -c "import secrets; print(secrets.token_urlsafe(48))"

# Clé de chiffrement des sauvegardes.
sudo sh -c 'head -c 48 /dev/urandom | base64 > /etc/hermes-forex/backup.key'
sudo chmod 600 /etc/hermes-forex/backup.key
```

**Conservez la clé de sauvegarde hors du VPS.** Chiffrée avec une clé qui ne
survit pas à la perte de la machine, une sauvegarde ne sert à rien.

Vérification :

```bash
sudo /opt/hermes-forex/deploy/secrets/check-permissions.sh
```

### 2.3. Horloge (§126)

Tout le système est daté, et une horloge fausse ne provoque aucune erreur
visible : elle invalide silencieusement la barrière anti-look-ahead, les
`confirmed_at`, les péremptions de setups et de jetons.

```bash
sudo timedatectl set-timezone UTC
sudo timedatectl set-ntp true
timedatectl show -p NTPSynchronized -p NTP -p Timezone
```

### 2.4. Unités systemd

```bash
sudo cp /opt/hermes-forex/deploy/systemd/*.service /etc/systemd/system/
sudo cp /opt/hermes-forex/deploy/systemd/*.timer   /etc/systemd/system/
sudo chmod +x /opt/hermes-forex/deploy/systemd/clock-check.sh \
              /opt/hermes-forex/deploy/backup/*.sh \
              /opt/hermes-forex/deploy/secrets/*.sh
sudo systemctl daemon-reload
sudo systemctl enable --now hermes-watcher hermes-scheduler hermes-event-worker
sudo systemctl enable --now hermes-backup.timer hermes-clock-check.timer
```

### 2.5. Journaux (§125)

Trois flux, trois mécanismes — les confondre laisse toujours l'un des trois
grossir sans limite :

| Flux | Plafond | Où |
|---|---|---|
| services sous Docker | 10 Mo × 10 par service | `deploy/docker/docker-compose.prod.yml` |
| services sous systemd | `SystemMaxUse` | `/etc/systemd/journald.conf` |
| scripts d'exploitation | 30 rotations, 50 Mo | `deploy/logrotate/hermes-forex` |

```bash
sudo sed -i 's/^#\?SystemMaxUse=.*/SystemMaxUse=2G/' /etc/systemd/journald.conf
sudo systemctl restart systemd-journald
sudo cp /opt/hermes-forex/deploy/logrotate/hermes-forex /etc/logrotate.d/
sudo logrotate --debug /etc/logrotate.d/hermes-forex
```

---

## 3. Variante Docker

```bash
cd /opt/hermes-forex
docker compose -f deploy/docker/docker-compose.prod.yml --project-directory . up -d
docker compose -f deploy/docker/docker-compose.prod.yml --project-directory . ps
```

`--project-directory .` n'est pas optionnel : les chemins du fichier sont
relatifs à la racine du dépôt.

---

## 4. Démarrage (§123)

Avant toute activité, sept vérifications s'exécutent — c'est la porte d'entrée
du système après un redémarrage.

```bash
sudo -u hermes /opt/hermes-forex/.venv/bin/python -m apps.bootstrap
```

```text
Demarrage 2026-08-03T09:00:00+00:00 (0.42s)

  [OK          ] DATABASE          base joignable
  [OK          ] CLOCK             horloge alignee sur postgresql.clock_timestamp
  [SKIPPED     ] BROKER            aucune reconciliation configuree
  [SKIPPED     ] POSITIONS         aucune reconciliation configuree
  [SKIPPED     ] ORDERS            aucune reconciliation configuree
  [OK          ] RISK_STATE        etat reconstruit (ACTIVE)
  [OK          ] WATCH_CONDITIONS  0 condition(s) de surveillance restauree(s)
  [OK          ] SETUPS            0 setup(s) actif(s), dont 0 perime(s)
  [OK          ] PENDING_EVENTS    0 en attente, 0 en cours, 0 abandonne(s)

TRADING_DISABLED (bloquant : BROKER, POSITIONS, ORDERS)
```

Codes de sortie : `0` vérifié et autorisé, `1` base injoignable, `2`
démarrable mais trading bloqué.

**Lire les issues correctement** — la distinction porte toute la sécurité de
la phase :

| Issue | Sens | Trading | Kill switch |
|---|---|---|---|
| `OK` | vérifié | autorisé | non |
| `SKIPPED` | composant non câblé | bloqué | non |
| `UNAVAILABLE` | on ne sait pas | bloqué | non |
| `INCOHERENT` | contradiction constatée | bloqué | **oui** |

`UNAVAILABLE` et `INCOHERENT` bloquent tous deux, mais ne disent pas la même
chose : ignorer n'est pas constater. Seule une contradiction avérée engage le
verrou (FONCTIONNEMENT §7 : « si incohérence : KILL_SWITCH »).

---

## 5. Sauvegardes (§124)

```bash
sudo systemctl start hermes-backup.service          # sauvegarde immédiate
journalctl -u hermes-backup -n 50 --no-pager
ls -l /var/backups/hermes-forex/
```

Quotidienne à 02:15 UTC (hors sessions principales, après la bascule
journalière du Risk Engine), chiffrée en AES-256/PBKDF2, 30 jours de
rétention, **suivie d'un test de restauration**. Une sauvegarde jamais
restaurée n'est pas une sauvegarde.

### Restaurer

```bash
sudo systemctl stop hermes-watcher hermes-scheduler hermes-event-worker
sudo -u hermes bash -c '
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
    -in /var/backups/hermes-forex/hermes-forex-<horodatage>.dump.enc \
    -out /tmp/restore.dump -pass file:/etc/hermes-forex/backup.key
  dropdb hermes_forex && createdb hermes_forex
  pg_restore --dbname=hermes_forex --no-owner --no-privileges /tmp/restore.dump
  rm -f /tmp/restore.dump'
sudo -u hermes /opt/hermes-forex/.venv/bin/python -m apps.bootstrap   # obligatoire
```

La séquence de démarrage après restauration n'est pas une formalité : elle
compare l'état restauré au broker. Une base restaurée à une heure antérieure
diverge nécessairement de la réalité, et le kill switch doit s'engager.

---

## 6. Incidents

### 6.1. Kill switch engagé

D'abord **savoir pourquoi** : la raison est persistée avec l'état.

```bash
curl -s localhost:8000/status | python -m json.tool
journalctl -u hermes-event-worker -u hermes-scheduler --since '1 hour ago' | grep -i kill
```

Effet par défaut : `NO_NEW_ORDERS`. Les positions ouvertes **ne sont pas
liquidées** — un incident technique ne doit jamais déclencher une liquidation
(invariant 11).

Libération : manuelle, confirmée, jamais automatique (RISK-021).

```bash
curl -X POST localhost:8000/control/kill-switch \
  -H 'content-type: application/json' \
  -d '{"engage": false, "reason": "cause traitee et verifiee",
       "confirm_release": "RELEASE_KILL_SWITCH"}'
```

Vérifiez la cause avant de libérer. Un kill switch relâché sans diagnostic se
réengage au prochain tour, ou pire, ne se réengage pas.

### 6.2. Ordre à issue inconnue

Un ordre en `UNKNOWN` + `needs_reconciliation` signifie que la réponse du
broker s'est perdue : l'ordre est peut-être passé. **Il n'est jamais
rejoué** — Capital.com n'accepte aucune clé d'idempotence client
(`broker-audit.md`), donc un rejeu pourrait ouvrir une seconde position.

La résolution passe par la reconciliation par fenêtre temporelle, puis par une
décision humaine. Elle bloque le démarrage suivant tant qu'elle n'est pas
tranchée, et c'est voulu.

### 6.3. Service en échec répété

```bash
systemctl --failed
journalctl -u hermes-watcher -n 200 --no-pager
```

Après 5 échecs en 5 minutes, systemd s'arrête et laisse l'unité en `failed`
plutôt que de boucler : une panne visible vaut mieux qu'une boucle qui sature
les journaux.

### 6.4. Reboot avec positions ouvertes

Aucune action manuelle. Au redémarrage, la séquence §123 compare l'inventaire
local à celui du broker :

- cohérent → `resume monitoring`, le trading reprend ;
- divergent → kill switch, intervention humaine.

Aucune réparation automatique : choisir quel côté a raison serait une décision
métier, et le broker fait foi.

---

## 7. Vérifications périodiques

| Fréquence | Contrôle | Commande |
|---|---|---|
| horaire | horloge | `systemctl status hermes-clock-check` |
| quotidien | sauvegarde + restauration | `journalctl -u hermes-backup --since yesterday` |
| quotidien | unités en échec | `systemctl --failed` |
| quotidien | événements abandonnés | `curl -s localhost:8000/system-health` |
| hebdomadaire | disque | `df -h && du -sh /var/backups/hermes-forex` |
| hebdomadaire | permissions des secrets | `deploy/secrets/check-permissions.sh` |
| à chaque déploiement | migrations | `alembic upgrade head` |

Un événement en `DEAD_LETTER` est traité comme critique par défaut : il peut
être un `ORDER_FILLED` jamais comptabilisé, donc une exposition inconnue. Le
comportement est configurable (`BootstrapConfig.dead_letters_are_critical`)
parce que FONCTIONNEMENT §7 impose de vérifier sans fixer la sanction — pas
parce que la prudence serait optionnelle.

---

## 8. Accès distant

Aucun port n'est publié sur Internet. La supervision passe par un tunnel :

```bash
ssh -N -L 8000:127.0.0.1:8000 hermes@<vps>
```

---

## 9. Limites connues de la phase 15

| Limite | Suivi |
|---|---|
| Événements bloqués en `PROCESSING` après un crash : signalés, jamais requeués automatiquement | P15-001 |
| Sonde d'horloge vaine si PostgreSQL partage l'hôte (mêmes horloges) | P15-002 |
| Aucune alerte sortante : la supervision est en *pull* | P15-003 |
| Surveillance disque manuelle | P15-004 |
| Scripts d'exploitation non exécutés en CI (pas d'hôte POSIX + PostgreSQL) | P15-005 |
| `docker compose config` jamais validé (pas de Docker sur la machine de développement) | P15-006 |
