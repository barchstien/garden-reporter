# Image of the 'backup' and 'restore' services.
# It adds two tools to the InfluxDB image (which already has the 'influx' command):
#   rclone  : uploads to Google Drive
#   sqlite3 : copies Grafana's database while Grafana is running
FROM rclone/rclone:1.76.0 AS rclone

FROM influxdb:2.10.1
RUN apt-get update \
 && apt-get install -y --no-install-recommends sqlite3 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY backup.sh restore.sh /usr/local/bin/

ENTRYPOINT ["/usr/local/bin/backup.sh"]
CMD ["loop"]
