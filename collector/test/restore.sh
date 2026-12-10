#!/bin/sh
# The restore script of the test instance. See README.md in this folder.
# test/compose.test.yaml runs this script in the service restore, in place of backup-service/restore.sh.
# It runs the restore script of production, then changes 1 setting of Grafana.

# 1. The restore script of production, unchanged: it loads the archive into InfluxDB, Grafana and the collector
/usr/local/bin/restore.sh "$@" || exit 1

# 2. The address of InfluxDB that Grafana uses.
#    The archive holds the setting of production: http://192.168.1.66:8086, the InfluxDB of production.
#    With it, the Grafana of the test instance would show the measurements of production.
#    http://influxdb:8086 is the InfluxDB of the test instance.
sqlite3 /data/grafana/grafana.db "update data_source set url = 'http://influxdb:8086' where type = 'influxdb'" || exit 1
echo "Test instance: Grafana now reads http://influxdb:8086, the InfluxDB of the test instance"
