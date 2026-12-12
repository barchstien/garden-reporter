#!/bin/bash
# Backup of InfluxDB, Grafana, the collector config and the data folder of Zigbee2MQTT into one archive. See OPERATIONS.md
#
#   backup.sh loop             one backup now, then one every BACKUP_INTERVAL (what the service runs)
#   backup.sh once             one backup, then exit
#   backup.sh list             show the archives on the server and on Google Drive
#   backup.sh fetch <archive>  download one archive from Google Drive into ./backups
#   backup.sh <command>        run a tool of this image as admin, e.g. 'influx auth list'
set -euo pipefail

: "${BACKUP_INTERVAL:=24h}" "${BACKUP_KEEP_DAILY:=7}" "${BACKUP_KEEP_WEEKLY:=5}" "${BACKUP_KEEP_MONTHLY:=12}"
: "${GDRIVE_FOLDER:=}" "${INFLUX_HOST:=http://influxdb:8086}"
BACKUP_DIR=/backups
NAME_RE='^garden-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}\.tar\.gz$'

# /run/secrets holds the files of ./secrets, read-only (see 'secrets' in compose.yaml).
# The influx CLI reads INFLUX_HOST and INFLUX_TOKEN
INFLUX_TOKEN=$(cat /run/secrets/influx_operator_token)
export INFLUX_HOST INFLUX_TOKEN
# rclone writes renewed Google tokens into its config file: give it a private copy
export RCLONE_CONFIG=/tmp/rclone.conf
cp /run/secrets/rclone.conf "$RCLONE_CONFIG"

log() { echo "$(date '+%F %T') $*"; }

# Names of the archives in a list, newest first
newest_first() { grep -E "$NAME_RE" | sort -r || true; }

# Reads archive names (newest first) and prints the ones to delete.
# Kept: the newest archive of each of the N most recent days, weeks and months that have an archive.
select_old() {
    local -A seen=()
    local days=0 weeks=0 months=0 first=yes file day week month keep
    while read -r file; do
        day=${file#garden-}; day=${day%%_*}              # 2026-12-07
        week=$(date -d "$day" +%G-W%V)                   # 2026-W50
        month=${day%-*}                                  # 2026-12
        keep=$first; first=no                            # the newest one is always kept
        if [ -z "${seen[$day]:-}" ] && [ "$days" -lt "$BACKUP_KEEP_DAILY" ]; then
            seen[$day]=1; days=$((days + 1)); keep=yes
        fi
        if [ -z "${seen[$week]:-}" ] && [ "$weeks" -lt "$BACKUP_KEEP_WEEKLY" ]; then
            seen[$week]=1; weeks=$((weeks + 1)); keep=yes
        fi
        if [ -z "${seen[$month]:-}" ] && [ "$months" -lt "$BACKUP_KEEP_MONTHLY" ]; then
            seen[$month]=1; months=$((months + 1)); keep=yes
        fi
        [ "$keep" = yes ] || echo "$file"
    done
}

# InfluxDB and Grafana may still be starting: wait for them, 5 minutes at most
wait_until_ready() {
    local deadline=$((SECONDS + 300))
    # not 'influx ping': it says OK about 1 second before a new InfluxDB accepts requests (503 until then)
    until curl -fsS "$INFLUX_HOST/api/v2/setup" >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$deadline" ] || { log "ERROR: InfluxDB does not answer at $INFLUX_HOST"; return 1; }
        sleep 5
    done
    until [ -f /data/grafana/grafana.db ]; do            # created by Grafana at its first start
        [ "$SECONDS" -lt "$deadline" ] || { log "ERROR: Grafana has not created its database yet"; return 1; }
        sleep 5
    done
}

make_archive() {
    local name
    name=garden-$(date +%F_%H%M)                         # local time, see TZ in compose.yaml
    work=$(mktemp -d)                                    # removed when the script exits
    trap 'rm -rf "$work"' EXIT
    mkdir -p "$work/$name/collector" "$work/$name/secrets"
    chmod 700 "$work/$name/secrets"

    # 'influx backup' prints one line per shard: show its output only if it fails
    influx backup "$work/$name/influxdb" >"$work/influx.log" 2>&1 \
        || { cat "$work/influx.log"; return 1; }
    # '.backup' gives a consistent copy even while Grafana is writing;
    # '.timeout': when Grafana holds a lock on its database, wait up to 60 s instead of failing
    sqlite3 -readonly -cmd '.timeout 60000' /data/grafana/grafana.db ".backup '$work/$name/grafana.db'"
    cp /data/collector/*.yaml "$work/$name/collector/"
    # The files of the data folder of Zigbee2MQTT, not its subfolders (log/, the log files).
    # The folder has no configuration.yaml before Zigbee2MQTT is set up
    if [ -f /data/zigbee2mqtt/configuration.yaml ]; then
        mkdir "$work/$name/zigbee2mqtt"
        # '+' and not ';': a cp that fails then makes find fail, and the backup with it
        find /data/zigbee2mqtt -maxdepth 1 -type f -exec cp -t "$work/$name/zigbee2mqtt/" {} +
    else
        log "Zigbee2MQTT: no configuration.yaml in zigbee2mqtt-data/, this archive holds no Zigbee2MQTT data"
    fi
    # The files of ./secrets: with them, the archive is enough to restore on a new server
    cp /run/secrets/* "$work/$name/secrets/"

    # Written under a temporary name first: a half-written file is never taken for an archive
    tar -czf "$BACKUP_DIR/$name.tmp" -C "$work" "$name"
    # An archive holds the secrets in clear text: readable only by the owner of ./backups
    chown --reference="$BACKUP_DIR" "$BACKUP_DIR/$name.tmp"
    chmod 600 "$BACKUP_DIR/$name.tmp"
    mv "$BACKUP_DIR/$name.tmp" "$BACKUP_DIR/$name.tar.gz"
    log "created $name.tar.gz ($(du -h "$BACKUP_DIR/$name.tar.gz" | cut -f1))"
}

delete_old_local() {
    local file
    ls "$BACKUP_DIR" | newest_first | select_old | while read -r file; do
        rm -f "$BACKUP_DIR/$file"
        log "deleted $file"
    done
}

drive_is_on() {
    [ -n "$GDRIVE_FOLDER" ] || { log "Google Drive: off (GDRIVE_FOLDER is empty)"; return 1; }
    rclone listremotes | grep -x 'gdrive:' >/dev/null \
        || { log "Google Drive: off (no [gdrive] section in secrets/rclone.conf)"; return 1; }
}

# 'copy' and not 'sync': an empty ./backups folder must never empty Google Drive
upload_and_delete_old_remote() {
    local remote="gdrive:$GDRIVE_FOLDER" file
    drive_is_on || return 0
    rclone copy "$BACKUP_DIR" "$remote" --max-depth 1 --include 'garden-*.tar.gz' \
        || { log "ERROR: upload to Google Drive failed; the archive stays on the server"; return 1; }
    rclone lsf "$remote" --files-only | newest_first | select_old | while read -r file; do
        rclone deletefile "$remote/$file"
        log "deleted $file on Google Drive"
    done
    log "Google Drive: $remote is up to date"
}

case "${1:-loop}" in
    once)
        wait_until_ready
        make_archive
        delete_old_local
        upload_and_delete_old_remote
        ;;
    loop)
        log "one backup every $BACKUP_INTERVAL; kept: $BACKUP_KEEP_DAILY daily, $BACKUP_KEEP_WEEKLY weekly, $BACKUP_KEEP_MONTHLY monthly"
        while true; do
            # a separate process, so that any failed step stops that run only
            "$0" once || log "ERROR: backup failed, next try in $BACKUP_INTERVAL"
            sleep "$BACKUP_INTERVAL"
        done
        ;;
    list)
        echo "On the server:"
        ls "$BACKUP_DIR" | newest_first | sed 's/^/  /'
        if [ -d "$BACKUP_DIR/keep" ]; then
            echo "On the server, in keep/ (never deleted, never uploaded):"
            ls "$BACKUP_DIR/keep" | sed 's|^|  keep/|'
        fi
        if drive_is_on; then
            echo "On Google Drive (gdrive:$GDRIVE_FOLDER):"
            rclone lsf "gdrive:$GDRIVE_FOLDER" --files-only | newest_first | sed 's/^/  /'
        fi
        ;;
    fetch)
        archive=${2:?usage: fetch <archive name>}
        drive_is_on
        rclone lsf "gdrive:$GDRIVE_FOLDER" --files-only | grep -xF "$archive" >/dev/null \
            || { echo "ERROR: $archive is not on Google Drive (see: list)"; exit 1; }
        rclone copy "gdrive:$GDRIVE_FOLDER/$archive" "$BACKUP_DIR"
        chown --reference="$BACKUP_DIR" "$BACKUP_DIR/$archive"
        chmod 600 "$BACKUP_DIR/$archive"
        echo "$archive downloaded"
        ;;
    *)
        exec "$@"
        ;;
esac
