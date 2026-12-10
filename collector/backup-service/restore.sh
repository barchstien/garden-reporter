#!/bin/bash
# Replaces the current data with the content of one archive:
# InfluxDB (everything), Grafana's database, the collector's config files.
#
#   restore.sh <archive name or path> [--yes]
#
# InfluxDB must be running; Grafana, the collector and the backup must be stopped. See OPERATIONS.md, "Restore"
set -euo pipefail

: "${INFLUX_HOST:=http://influxdb:8086}"
# 2 words used in the messages below: what this restore replaces, and the command to type.
# The test instance (test/README.md) sets them to "the test instance" and ./test/test.sh
: "${INSTANCE:=production}" "${COMPOSE:=docker compose}"
# The influx CLI reads INFLUX_HOST and INFLUX_TOKEN. The token: file ./secrets/influx_operator_token
INFLUX_TOKEN=$(cat /run/secrets/influx_operator_token)
export INFLUX_HOST INFLUX_TOKEN

archive=${1:?usage: restore <archive name or path> [--yes]}
[ -f "$archive" ] || archive=/backups/$archive
[ -f "$archive" ] || { echo "ERROR: no archive named $1 in backups/"; exit 1; }

# InfluxDB refuses requests while it starts (503): wait until its API answers, 30 seconds at most
deadline=$((SECONDS + 30))
until curl -fsS "$INFLUX_HOST/api/v2/setup" >/dev/null 2>&1; do
    [ "$SECONDS" -lt "$deadline" ] \
        || { echo "ERROR: the InfluxDB of $INSTANCE does not answer. It must run during a restore"; exit 1; }
    sleep 1
done
# a running container answers to its service name; a stopped one does not
if getent hosts grafana >/dev/null; then
    echo "ERROR: the Grafana of $INSTANCE is running. Stop it first: $COMPOSE stop grafana collector backup"; exit 1
fi

if [ "${2:-}" != --yes ]; then
    read -r -p "Replace ALL current data of $INSTANCE with $(basename "$archive")? Type yes: " answer
    [ "$answer" = yes ] || { echo "nothing changed"; exit 1; }
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xzf "$archive" -C "$work"
src=$(echo "$work"/garden-*)
# The operator token in use when the archive was made. It is the valid one after 'influx restore --full'
archive_token=$(cat "$src/secrets/influx_operator_token")

# A new, empty InfluxDB must first be set up with the same admin token,
# otherwise 'influx restore --full' locks itself out. The values below are placeholders:
# the restore replaces them with the users, organisation and buckets of the archive.
if curl -fsS "$INFLUX_HOST/api/v2/setup" | grep '"allowed": *true' >/dev/null; then
    influx setup --force --username restore --password "$(head -c 18 /dev/urandom | base64)" \
        --org restore --bucket restore --token "$INFLUX_TOKEN" >/dev/null
    echo "empty InfluxDB: initial setup done"
fi

influx restore --full --operator-token "$archive_token" "$src/influxdb"
echo "InfluxDB restored"

# The folders are owned too: on a new server these volumes were just created, owned by root
cp "$src/grafana.db" /data/grafana/grafana.db
rm -f /data/grafana/grafana.db-journal /data/grafana/grafana.db-wal /data/grafana/grafana.db-shm
# Grafana's search index is made from the database: without this, the dashboard list stays the old one
rm -rf /data/grafana/unified-search
chown 472:0 /data/grafana /data/grafana/grafana.db       # user 'grafana' of the Grafana image
chmod 640 /data/grafana/grafana.db
echo "Grafana database restored"

cp "$src"/collector/*.yaml /data/collector/
chown 1000:1000 /data/collector /data/collector/*.yaml   # user 'garden' of the collector image
echo "collector config restored"

if [ "$archive_token" != "$INFLUX_TOKEN" ]; then
    echo "NOTE: secrets/influx_operator_token is not the operator token of this archive."
    echo "      InfluxDB now accepts the tokens of the archive, and only them"
fi
echo "Done: $INSTANCE now holds the data of $(basename "$archive")"
