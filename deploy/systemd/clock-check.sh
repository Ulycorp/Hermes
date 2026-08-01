#!/usr/bin/env bash
# Verification de l'horloge systeme (PLAN section 126).
#
# Une horloge fausse ne provoque aucune erreur visible : elle fausse
# silencieusement tout ce qui est date, et le systeme entier est date.
#
#   - la barriere anti-look-ahead ferme les bougies sur `close_time <= as_of` ;
#   - un swing ne peut pas etre utilise avant son `confirmed_at` ;
#   - les jetons d'approbation et les setups expirent sur une duree ;
#   - les fenetres de session decident quand le marche est ouvert.
#
# Ce controle est **complementaire** de celui de la sequence de demarrage :
# celui-ci verifie que NTP fonctionne sur l'hote, celui-la compare l'horloge
# du processus a celle de PostgreSQL. Aucun des deux ne remplace l'autre —
# si les deux machines derivent ensemble, seule cette verification le voit.
#
# Sortie non nulle = unite `failed`, donc visible dans `systemctl --failed`.

set -euo pipefail

MAX_DRIFT_SECONDS="${CLOCK_MAX_DRIFT_SECONDS:-1}"

log() { printf '%s clock-check: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >&2; }
fail() { log "ECHEC: $*"; exit 1; }

command -v timedatectl >/dev/null 2>&1 || fail "timedatectl absent : synchronisation non verifiable"

synchronized="$(timedatectl show --property=NTPSynchronized --value)"
[[ "$synchronized" == "yes" ]] || fail "horloge non synchronisee (NTPSynchronized=$synchronized)"

service_active="$(timedatectl show --property=NTP --value)"
[[ "$service_active" == "yes" ]] || fail "service de synchronisation inactif (NTP=$service_active)"

timezone="$(timedatectl show --property=Timezone --value)"
# Tout le systeme raisonne en UTC et refuse les datetimes naifs ; un hote en
# heure locale n'est pas fatal, mais rend les journaux illisibles a cote des
# horodatages applicatifs.
[[ "$timezone" == "UTC" || "$timezone" == "Etc/UTC" ]] \
  || log "AVERTISSEMENT: fuseau de l'hote = $timezone (UTC recommande)"

# Derive residuelle mesuree par chrony quand il est present.
if command -v chronyc >/dev/null 2>&1; then
  offset="$(chronyc tracking 2>/dev/null | awk -F': ' '/System time/ {print $2}' | awk '{print $1}')"
  if [[ -n "${offset:-}" ]]; then
    exceeded="$(awk -v o="$offset" -v m="$MAX_DRIFT_SECONDS" 'BEGIN { print (o < 0 ? -o : o) > m ? 1 : 0 }')"
    [[ "$exceeded" == "0" ]] || fail "derive de ${offset}s (maximum ${MAX_DRIFT_SECONDS}s)"
    log "derive ${offset}s, fuseau $timezone"
    exit 0
  fi
fi

log "horloge synchronisee, fuseau $timezone"
