#!/usr/bin/env bash
# Sauvegarde PostgreSQL chiffree (PLAN section 124).
#
#   quotidienne     -> hermes-backup.timer
#   chiffree        -> AES-256 + PBKDF2, cle hors du depot
#   retention       -> BACKUP_RETENTION_DAYS jours
#   test de restore -> restore-test.sh, sur la derniere sauvegarde
#
# Pourquoi chiffrer une base de demonstration : elle ne contient pas
# d'argent, mais elle contient l'identifiant de compte broker, la trace de
# chaque decision et l'historique complet de la strategie. Un dump en clair
# sur un VPS loue est une fuite en attente.
#
# Le mot de passe PostgreSQL n'est jamais passe en argument (il serait
# visible dans `ps`) : il transite par PGPASSWORD, lu depuis le fichier
# d'environnement.

set -euo pipefail

ENV_FILE="${HERMES_ENV_FILE:-/opt/hermes-forex/.env}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/hermes-forex}"
PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/hermes-forex/backup.key}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

log() { printf '%s backup: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
fail() { log "ECHEC: $*"; exit 1; }

[[ -r "$ENV_FILE" ]] || fail "fichier d'environnement illisible : $ENV_FILE"
[[ -r "$PASSPHRASE_FILE" ]] || fail "cle de chiffrement illisible : $PASSPHRASE_FILE"

# La cle de sauvegarde ouvre l'historique complet : elle ne doit etre
# lisible que par son proprietaire (section 127).
perms="$(stat -c '%a' "$PASSPHRASE_FILE")"
[[ "$perms" == "600" || "$perms" == "400" ]] || fail "permissions de $PASSPHRASE_FILE = $perms (attendu 600)"

# shellcheck disable=SC1090
set -a; source "$ENV_FILE"; set +a

PGHOST="${POSTGRES_HOST:-localhost}"
PGPORT="${POSTGRES_PORT:-5432}"
PGUSER="${POSTGRES_USER:-hermes}"
PGDATABASE="${POSTGRES_DB:-hermes_forex}"
export PGPASSWORD="${POSTGRES_PASSWORD:-}"
[[ -n "$PGPASSWORD" ]] || fail "POSTGRES_PASSWORD absent de $ENV_FILE"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/hermes-forex-$stamp.dump.enc"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

log "dump de $PGDATABASE@$PGHOST:$PGPORT"
# --format=custom : restauration selective possible, et compresse.
pg_dump --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
        --dbname="$PGDATABASE" --format=custom --no-owner --no-privileges \
        --file="$tmp"

log "chiffrement AES-256"
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
        -in "$tmp" -out "$target" -pass "file:$PASSPHRASE_FILE"
chmod 600 "$target"

size="$(stat -c '%s' "$target")"
[[ "$size" -gt 1024 ]] || fail "sauvegarde suspecte : $size octets"
log "ecrit $target ($size octets)"

# Retention : purge apres coup, jamais avant — une purge qui precede un dump
# rate laisse un VPS sans aucune sauvegarde.
deleted="$(find "$BACKUP_DIR" -name 'hermes-forex-*.dump.enc' -mtime "+$RETENTION_DAYS" -print -delete | wc -l)"
log "retention $RETENTION_DAYS jours : $deleted fichier(s) supprime(s)"

# Une sauvegarde jamais restauree n'est pas une sauvegarde (section 124).
if [[ "${BACKUP_VERIFY:-1}" == "1" ]]; then
  log "test de restauration"
  "$(dirname "$0")/restore-test.sh" "$target"
fi

log "termine"
