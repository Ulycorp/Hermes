#!/usr/bin/env bash
# Test de restauration (PLAN section 124 : « restore test »).
#
# Restaure une sauvegarde chiffree dans une base jetable et verifie qu'elle
# contient bien un systeme, pas un fichier valide mais vide :
#
#   - la version Alembic est presente et non nulle ;
#   - les tables structurantes existent ;
#   - la base jetable est supprimee, succes ou echec.
#
# Ce script ne touche JAMAIS a la base de production : le nom de la base de
# restauration est verifie avant tout `DROP`.

set -euo pipefail

ENV_FILE="${HERMES_ENV_FILE:-/opt/hermes-forex/.env}"
PASSPHRASE_FILE="${BACKUP_PASSPHRASE_FILE:-/etc/hermes-forex/backup.key}"
ARCHIVE="${1:-}"

log() { printf '%s restore-test: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
fail() { log "ECHEC: $*"; exit 1; }

[[ -n "$ARCHIVE" ]] || fail "usage: restore-test.sh <sauvegarde.dump.enc>"
[[ -r "$ARCHIVE" ]] || fail "sauvegarde illisible : $ARCHIVE"
[[ -r "$ENV_FILE" ]] || fail "fichier d'environnement illisible : $ENV_FILE"

# shellcheck disable=SC1090
set -a; source "$ENV_FILE"; set +a

PGHOST="${POSTGRES_HOST:-localhost}"
PGPORT="${POSTGRES_PORT:-5432}"
PGUSER="${POSTGRES_USER:-hermes}"
PRODUCTION_DB="${POSTGRES_DB:-hermes_forex}"
export PGPASSWORD="${POSTGRES_PASSWORD:-}"

SCRATCH_DB="hermes_restore_test_$$"
# Garde-fou : un bug de nommage ne doit jamais pouvoir viser la production.
[[ "$SCRATCH_DB" != "$PRODUCTION_DB" ]] || fail "base de test identique a la production"
[[ "$SCRATCH_DB" == hermes_restore_test_* ]] || fail "nom de base de test inattendu"

psql_root() { psql --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
                   --dbname=postgres --quiet --no-align --tuples-only "$@"; }

cleanup() {
  log "suppression de $SCRATCH_DB"
  psql_root --command="DROP DATABASE IF EXISTS $SCRATCH_DB;" >/dev/null 2>&1 || true
  rm -f "$plain"
}
plain="$(mktemp)"
trap cleanup EXIT

log "dechiffrement"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
        -in "$ARCHIVE" -out "$plain" -pass "file:$PASSPHRASE_FILE" \
  || fail "dechiffrement impossible (mauvaise cle ou archive corrompue)"

log "creation de $SCRATCH_DB"
psql_root --command="CREATE DATABASE $SCRATCH_DB;" >/dev/null

log "restauration"
pg_restore --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
           --dbname="$SCRATCH_DB" --no-owner --no-privileges "$plain" >/dev/null

query() { psql --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
               --dbname="$SCRATCH_DB" --quiet --no-align --tuples-only \
               --command="$1"; }

version="$(query 'SELECT version_num FROM alembic_version LIMIT 1;')"
[[ -n "$version" ]] || fail "aucune version Alembic : la restauration est vide"
log "version de schema restauree : $version"

for table in risk_states orders positions events decisions; do
  present="$(query "SELECT to_regclass('public.$table') IS NOT NULL;")"
  [[ "$present" == "t" ]] || fail "table absente apres restauration : $table"
done

log "restauration verifiee"
