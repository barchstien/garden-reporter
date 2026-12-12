# Operations

This document describes what runs on the server `potager`, and how to operate it.

## Purpose

The server `potager` (192.168.1.66) works for the garden and for the house, with 7 Docker containers.

**For the garden.** The garden has probes and a water controller.
A probe measures the soil moisture, the temperature, the light and its battery. It sends its measurements by radio every 15 minutes.
The water controller opens the watering valve. It sends a report over HTTP every 15 minutes, and every minute while it waters.
The server receives these measurements, stores them and displays them. 4 containers do this work:

- the **collector** receives the probes and the water controller, and writes the measurements to InfluxDB;
- **InfluxDB** stores the measurements;
- **Grafana** displays them in dashboards;
- the **backup** copies the data of these 3 into 1 archive per day.

**For the house.** The house has 2 heat pumps, and the server controls them. 3 containers do this work:

- **Zigbee2MQTT** talks to the heat pumps through a Zigbee coordinator, a radio device on the home network:
  its web page shows their state and changes their settings;
- **Mosquitto** is the MQTT broker: the message server that Zigbee2MQTT needs;
- **mqtt-web-ui** serves the web page with which the people of the house control the heat pumps from a phone,
  and changes the settings of the heat pumps at the times of a schedule.

The backup container also copies the data of Zigbee2MQTT into each archive.

This document calls these 7 containers, with their data, **production**. It describes what the 7 have in common,
and the 4 containers of the garden in full. [ZIGBEE.md](ZIGBEE.md) describes Zigbee2MQTT and Mosquitto in full,
and [mqtt-web-ui/README.md](mqtt-web-ui/README.md) describes `mqtt-web-ui` in full.

## Approach

Production is operated with 6 rules.

1. **The files of `collector/` define production.** `compose.yaml` defines the containers, and the 3 `Dockerfile` define
   the 3 images that are built on the server. A change in these files reaches the running containers when you deploy it, not before.
2. **The versions are fixed in these files**: InfluxDB, Grafana, Mosquitto, Zigbee2MQTT, rclone, Python and the Python libraries
   (see "Versions"). Docker never takes a newer one by itself: a version changes only when you change its line.
3. **The data is outside the containers**, in Docker volumes and in the folders `backups/` and `zigbee2mqtt-data/`.
   A deployment replaces containers and keeps the data.
4. **The secrets are not in git.** The tokens of InfluxDB and the Google sign-in are files of the folder `secrets/`:
   each container gets the files that it needs, read-only. The secret of Zigbee2MQTT is the Zigbee network key,
   which encrypts its radio traffic with the heat pumps: it is in `zigbee2mqtt-data/`.
5. **One archive holds the data of production, except the data of `mqtt-web-ui`**: the data of InfluxDB, the database of Grafana,
   the configuration of the collector, the files of `secrets/`, and the data folder of Zigbee2MQTT without its log files.
   With this repository, it is enough to rebuild production on a new server. No archive holds the data of `mqtt-web-ui`,
   the schedule and the history of the heat pumps: on a new server, a person types the schedule again
   ("Open points" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md)).
6. **A change of the 4 containers of the garden is tested before it is deployed, and an archive is put aside before the deployment.**
   The test runs on the test instance, a second set of these 4 containers on the same server: [test/README.md](test/README.md).
   The archive is what you restore if the deployment damages the data of the garden.
   The test instance does not have Mosquitto and Zigbee2MQTT: "Approach" in [ZIGBEE.md](ZIGBEE.md) says what takes the place of the test.
   It does not have `mqtt-web-ui` either, which has automated tests of its own
   ("Automated tests" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md)).

## Architecture

```
  probes in the garden                 water controller
       |  radio                              |  HTTP request, every 15 minutes
       v                                     v
  radio module /dev/ttyUSB0             port 8000 of the server
       |                                     |
       +------------> COLLECTOR <------------+
                          |
                          |  writes the measurements
                          v
                      INFLUXDB <------ reads ------ GRAFANA <------ you, in a browser

                       BACKUP ------> backups/ ------> Google Drive
                       copies InfluxDB, the database of Grafana, the configuration of the collector
                       and the data folder of Zigbee2MQTT

  2 heat pumps <--- Zigbee radio ---> Zigbee coordinator <--- home network ---> ZIGBEE2MQTT --- MQTT ---> MOSQUITTO
  the detail of this line: "Architecture" in ZIGBEE.md

  you, on a phone --- HTTP, port 8090 ---> MQTT-WEB-UI --- MQTT ---> MOSQUITTO, where ZIGBEE2MQTT takes the commands
  the detail of this line: "Architecture" in mqtt-web-ui/README.md
```

**The containers.** `compose.yaml` gives each of them 2 names.
A `docker compose` command takes the name of the service. A `docker` command takes the name of the container.

```
service        container                      its work
collector      garden-reporter-collector      receives the probes and the water controller, writes to InfluxDB
influxdb       garden-reporter-influxdb       stores the measurements
grafana        garden-reporter-grafana        displays the measurements in dashboards
backup         garden-reporter-backup         makes 1 archive per day, uploads it, deletes old archives
zigbee2mqtt    garden-reporter-zigbee2mqtt    controls the 2 heat pumps of the house
mosquitto      garden-reporter-mosquitto      carries the MQTT messages of Zigbee2MQTT and of mqtt-web-ui
mqtt-web-ui    garden-reporter-mqtt-web-ui    serves the web page that controls the 2 heat pumps, runs their schedule
```

`compose.yaml` defines an eighth service, `restore`, which has no permanent container:
the restore command creates a container for the time of 1 restore, then removes it ("The restore command").
`docker compose run --rm backup`, followed by a command, creates a container in the same way,
for 1 command of the backup script or 1 `influx` command ("Commands of the backup").
This container has the network and the secrets of the backup container.

**The data.**

```
volume collector_garden-reporter-influx-data      InfluxDB: measurements, users, tokens
volume collector_garden-reporter-influx-config    InfluxDB: settings of the influx command of its container.
                                                  On potager: with the first operator token, in clear text.
                                                  Not in the archives
volume collector_garden-reporter-grafana          Grafana: grafana.db (dashboards, users, data source)
volume collector_garden-reporter-mqtt-web-ui      mqtt-web-ui: the schedule and the history of the heat pumps.
                                                  Not in the archives
volume garden-collector                           collector: collector.yaml and water-web-config.yaml
folder backups/                                   the archives
folder zigbee2mqtt-data/                          Zigbee2MQTT: its settings, the Zigbee network key, the paired heat pumps.
                                                  Its folder log/ is not in the archives
```

The first 4 volumes carry the name of the Compose project, `collector`. The volume `garden-collector` does not:
`compose.yaml` declares it `external`, so Compose uses the volume of this exact name, and neither creates nor deletes it.
`docker volume ls` also shows volumes with a name of 64 characters. They are empty: the image of the backup is built on the image
of InfluxDB, which declares 2 volumes, so Docker creates 2 of them for each backup container. The image of Mosquitto declares 2 volumes too,
so Docker creates 2 for its container: they stay empty, because Mosquitto keeps no data. `docker compose down` leaves them behind.

**The network.** InfluxDB, Grafana, the backup, Mosquitto, Zigbee2MQTT and `mqtt-web-ui` are on the network `collector_default`,
which Compose creates.
On it, the name of a service is the address of its container: the backup reaches InfluxDB at `http://influxdb:8086`.
The collector uses the network of the server directly (`network_mode: host`):
it listens on ports 8000 and 8087 of the server, and reaches InfluxDB at `http://localhost:8086`.

- Grafana: <http://192.168.1.66:3000>, the dashboards.
- InfluxDB: <http://192.168.1.66:8086>, its administration page. The data source of Grafana is set to this address.
- Collector: <http://192.168.1.66:8000>, the state of the water controller and the watering schedule.
  The water controller sends its reports to this port.
- Port 8087: the serial port of the radio module over TCP, for the configuration tool of the XBee modules
  ([README.md](README.md), "TCP Serial").
- Zigbee2MQTT: <http://192.168.1.66:8080>, the state and the settings of the heat pumps.
- Mosquitto: <http://192.168.1.66:9883>, the statistics of the broker. "Architecture" in [ZIGBEE.md](ZIGBEE.md) gives its other ports.
- `mqtt-web-ui`: <http://192.168.1.66:8090>, the page that controls the heat pumps, made for a phone.

**The files of `collector/`.**

```
compose.yaml                         the 8 services: image, version, ports, volumes, settings
Dockerfile, Pipfile, Pipfile.lock    the image of the collector: Python and the Python libraries
source/                              the code of the collector
backup-service/                      the image of the backup: its Dockerfile, backup.sh and restore.sh
secrets/                             the 2 tokens of InfluxDB and the Google sign-in of rclone. Not in git
backups/                             the archives. Not in git
collector.yaml                       the repository's copies of the 2 configuration files of the collector.
water-web-config.yaml                Production reads its own, in a volume: "Configuration of the collector"
test/                                the test instance
mosquitto/mosquitto.conf             the configuration of Mosquitto
zigbee2mqtt-data/                    the data folder of Zigbee2MQTT. Not in git
mqtt-web-ui/                         the image of mqtt-web-ui: its Dockerfile, its code, its page, its tests
```

Type the commands of this document on the server, in `collector/`. There, `docker compose` reads `compose.yaml` and acts on production.
In the commands, `<archive>` stands for the name of an archive: a file `garden-<date>_<time>.tar.gz`,
for example `garden-2026-12-08_1838.tar.gz`.

## Look at the state, stop, start

```bash
# List the containers. The 7 of production are listed, each with "Up" in the column STATUS
docker compose ps
# Show the log of the collector and follow it. Ctrl-C stops the display, not the collector.
# The other services: influxdb, grafana, backup, zigbee2mqtt, mosquitto, mqtt-web-ui
docker compose logs -f collector
# Stop the 7 containers of production. The containers and the data stay on the server
docker compose stop
# Start them again, unchanged
docker compose start
```

After a start, check 4 things. `docker compose ps` lists the 7 containers with `Up`.
Zigbee2MQTT passes "Check that Zigbee2MQTT works" in [ZIGBEE.md](ZIGBEE.md).
`mqtt-web-ui` passes "Check that the service works" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md).
The collector records: check the points "In the log of the collector" in step 5 of "Deploy a change".

`docker compose stop` and `docker compose start` do not apply a change of `compose.yaml`, nor of the files that an image is built from.
`docker compose up -d` does, with or without `--build`: it is the command of a deployment ("Deploy a change").
Never type `docker compose down -v`: it deletes the volumes of InfluxDB, of Grafana and of `mqtt-web-ui`, with all the measurements
and the schedule of the heat pumps, without asking.

`compose.yaml` sets `restart: always` for every service except `restore`: Docker starts a container again when its program ends,
and starts these containers when the server boots, also the ones that you stopped
([Docker documentation](https://docs.docker.com/engine/containers/start-containers-automatically/)).

## Deploy a change

To deploy is to make production match the files of `collector/`. The command is `docker compose up -d --build`:

1. It builds the image of the collector, the image of the backup and the image of `mqtt-web-ui` again, from the files.
   Without `--build`, the command keeps the 3 images as they are.
2. It compares each container with `compose.yaml` and with its image, and replaces the containers that differ.
   A container that does not differ keeps running.
3. It leaves the volumes as they are: the data stays.

A deployment applies a change in `compose.yaml`, `Dockerfile`, `Pipfile`, `Pipfile.lock`, `source/`, `backup-service/` or `mqtt-web-ui/`.
It does not apply a change in `collector.yaml` or `water-web-config.yaml` (see "Configuration of the collector"),
nor a change in a file of `secrets/` (see "Secrets"), nor a change in the configuration of Mosquitto or of Zigbee2MQTT
("Stop, start, change the configuration" in [ZIGBEE.md](ZIGBEE.md)).

A deployment has 5 steps. They are made for a change of the 4 containers of the garden.
A change of the lines of `mosquitto` or `zigbee2mqtt` in `compose.yaml` follows "Change a version" in [ZIGBEE.md](ZIGBEE.md) instead.
A change of the folder `mqtt-web-ui/`, or of the lines of `mqtt-web-ui` in `compose.yaml`, follows "Deploy a change"
in [mqtt-web-ui/README.md](mqtt-web-ui/README.md) instead.
Deploy such a change before another one: step 4 applies every change of `compose.yaml` and of `mqtt-web-ui/` that is not deployed yet.
Zigbee2MQTT would then start in a new version without the copy of `zigbee2mqtt-data/` that "Change a version" makes first,
and `mqtt-web-ui` with a change that its automated tests did not check.

**Step 1: change the files.**
One exception: when the change concerns the service `backup` in `compose.yaml`, do step 2 first.
The backup of step 2 reads `compose.yaml` as it is, and would already run with the change.

**Step 2: make an archive and put it aside.**
The test instance of step 3 is loaded with this archive. It is also what you restore if the deployment damages the data of the garden ("Restore").

```bash
# Create the folder of the archives that are never deleted
mkdir -p backups/keep
# Make 1 backup now. Its line "created garden-<date>_<time>.tar.gz" gives the name of the new archive
docker compose run --rm backup once
# Move the new archive to backups/keep/
mv backups/<archive> backups/keep/
```

**Step 3: test the change on the test instance.**
Follow "Run the test instance" in [test/README.md](test/README.md). It ends with a decision: deploy, or do not deploy.

**Step 4: deploy.**

```bash
# Build the 3 images again and replace the containers that differ from the files
docker compose up -d --build
```

At its end, Compose shows `Started` for each container that it replaced, and `Running` for each container that it kept.
If it shows `Started` for `garden-reporter-zigbee2mqtt`, do "Check that Zigbee2MQTT works" in [ZIGBEE.md](ZIGBEE.md).
If it shows `Started` for `garden-reporter-mqtt-web-ui`, do "Check that the service works" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md).

**Step 5: check production.** Wait 20 minutes: each probe sends once every 15 minutes.

```bash
# List the containers. The 7 of production are listed, each with "Up" in the column STATUS
docker compose ps
# Show what the collector printed in the last 20 minutes
docker compose logs --since 20m collector
# Show the last lines of the log of the backup
docker compose logs --tail 20 backup
```

In the log of the collector:

- 1 or 2 lines `awakening end after sec:` for each probe that works: the collector received the probe.
- A line `-- report !`: the collector received a report of the water controller.
- No `Traceback`: this text is a Python error. After it, the collector can record nothing while its container stays `Up`.
- No `Cant reach influx-db`: this text means that a measurement was not written to InfluxDB.
  It can appear once in the first seconds after a deployment that replaced InfluxDB: InfluxDB was starting.

In the log of the backup: no line with `ERROR`.
If the deployment replaced the backup container, the container made a backup when it started: a line `created garden-<date>_<time>.tar.gz`.
`tar -tzf backups/<archive> | grep /zigbee2mqtt/` then lists the files of Zigbee2MQTT in this archive:
`configuration.yaml`, `coordinator_backup.json`, `database.db` and `state.json`.

In Grafana, <http://192.168.1.66:3000>: the curves of a dashboard go on up to the present time.

These checks cover 3 things that the test instance does not check: the hardware, the upload to Google Drive,
and the lines of `compose.yaml` that the test instance replaces (points 1 to 3 of "What the test instance does not check" in test/README.md).
If a check fails, correct the change and do steps 3 to 5 again, or go back.
When the checks are good, commit the change and push it: a new server is rebuilt from the repository ("On a new server").

### A new version of InfluxDB or of Grafana

A new version can convert the stored data when it starts, and the old version does not read converted data:

- InfluxDB: "Attempting to start an older influxd binary with a BoltDB or SQLite file that has been migrated to a newer schema
  will result in a startup error" ([InfluxDB documentation](https://docs.influxdata.com/influxdb/v2/install/upgrade/downgrade/)).
- Grafana: "the older version reads the stale legacy tables and doesn't reflect changes made in unified storage.
  To roll back, restore from the database backup you took before upgrading"
  ([Grafana documentation](https://grafana.com/docs/grafana/latest/upgrade-guide/upgrade-v13/upgrade-v13.0/)).

So the way back is a restore, and 3 things are added to the 5 steps:

1. **In step 3**, follow "When the change is a new version of InfluxDB or of Grafana" in [test/README.md](test/README.md):
   the test instance then converts a copy of the data, as production will.
2. **Just before step 4**, make a second archive and move it to `backups/keep/`, with the last 2 commands of step 2.
   The way back restores this archive: what the collector records after it is lost. Then count the values that InfluxDB holds:
   ```bash
   # Count all the values up to last midnight (00:00 UTC of today).
   # Write down the number of the column _value
   docker compose run --rm backup influx query --org potager-org \
       'from(bucket:"potager-bucket") |> range(start: 0, stop: today()) |> group() |> count()'
   ```
3. **In step 5**, count again with the same command: the same number, or a larger one if midnight UTC has passed
   between the 2 counts. The count stops at midnight so that the 2 numbers can be compared while the collector records.

### Go back after a deployment

**The change was not a new version of InfluxDB or of Grafana.**
Put the files back as they were: `git restore <file>` for a change that is not committed, `git revert <commit>` for a committed one.
Then deploy and check again: steps 4 and 5.

**The change was a new version of InfluxDB or of Grafana.**
You go back by restoring, on empty volumes, an archive made before the deployment:
the second archive of "A new version of InfluxDB or of Grafana".
An archive made after the deployment holds converted data, and the old version can refuse it.
A restore replaces the data of InfluxDB, of Grafana, of the collector and of Zigbee2MQTT together,
also when only 1 of the 2 versions changed. What changed after the archive is lost: the measurements, the changes made in Grafana,
the changes of `collector.yaml` and of the watering schedule, and the changes made in Zigbee2MQTT.

```bash
# Check the archive: the command reads it to its end, then prints "archive readable"
tar -tzf backups/keep/<archive> > /dev/null && echo "archive readable"
```

With an error in place of `archive readable`, stop here: the next commands delete the data of the new version.
Check the archive of step 2 in the same way and use it, or stay with the new version.

Put the files back as they were before the change. Then:

```bash
# Remove the 7 containers and the network. The volumes and zigbee2mqtt-data/ stay.
# Zigbee2MQTT is removed too: no command reaches the heat pumps until the last command of this block
docker compose down
# Delete the 3 volumes of InfluxDB and Grafana, which hold the converted data.
# The volume garden-collector stays: the restore writes the 2 configuration files of the archive into it
docker volume rm collector_garden-reporter-influx-data collector_garden-reporter-influx-config \
    collector_garden-reporter-grafana
# Build the 3 images again, from the files that you put back
docker compose build
# Start InfluxDB alone, in the old version, on empty volumes
docker compose up -d influxdb
# Restore the archive. The command asks: Replace ALL current data of production with <archive>? Type yes:
docker compose run --rm restore keep/<archive>
# Start the 6 other containers: Grafana, the collector, the backup, Mosquitto, Zigbee2MQTT and mqtt-web-ui
docker compose up -d
```

"The restore command", in "Restore", gives the lines that the restore prints, and what to do with each error.
Then do "Check that Zigbee2MQTT works" in [ZIGBEE.md](ZIGBEE.md) and "Check that the service works"
in [mqtt-web-ui/README.md](mqtt-web-ui/README.md), and check production as in step 5.
Delete from `backups/` the archives made between the deployment and the way back:
their names give the date and the time. They hold the data of the new version.

## Configuration of the collector

The collector has 2 configuration files. It reads them in the volume `garden-collector`, not in `collector/`:
a deployment does not replace them.

- `collector.yaml`: the probes and their calibration, the serial port, the address of InfluxDB. The collector reads it when it starts.
- `water-web-config.yaml`: the watering schedule. The web page of the collector writes it.

**Change `collector.yaml`.** `collector/collector.yaml` is the copy of the repository.
The first command replaces it with the file of production. Commit it after the change.

```bash
# Copy the file of production from the volume to collector/. It replaces collector/collector.yaml
docker cp garden-reporter-collector:/var/lib/garden-collector/collector.yaml collector.yaml
# Edit collector.yaml, then copy it back to the volume
docker cp collector.yaml garden-reporter-collector:/var/lib/garden-collector/collector.yaml
# Restart the collector: it reads collector.yaml only when it starts
docker compose restart collector
# Show what the collector printed in the last minute. Type it right after the restart
docker compose logs --since 1m collector
```

The log shows the new values in the line `Config: {...}`, and no `Traceback`.
With a `Traceback`, the collector does not record: correct `collector.yaml`, then do the last 3 commands again.

**Change the watering schedule.** Use the web page of the collector, <http://192.168.1.66:8000>.
Do not copy `collector/water-web-config.yaml` to the volume of production: it would replace the watering schedule in use
with the old one of the repository.

## Backup

All the data of production is on the disk of 1 server. The backup protects it, except the data of `mqtt-web-ui`,
against a failure of the disk or of the server, against a mistake that destroys data, and against a deployment that goes wrong.
It keeps archives in 2 places: on the server, in `backups/`, where an archive is at hand for a restore;
and on Google Drive, where the archives survive the server.

### How it works

The backup container runs the script `backup-service/backup.sh`. The script makes 1 backup when the container starts,
then 1 backup 24 hours after the end of the previous one: the daily backup stays close to the hour at which the container last started.
1 backup does 3 things:

1. It writes 1 archive in `backups/`.
2. It deletes the archives of `backups/` that the rule below no longer keeps.
3. If the upload is on, it copies to Google Drive the archives of `backups/` that are not there yet,
   and deletes on Google Drive the archives that the rule no longer keeps.

A backup that worked writes these lines in the log of the backup container:

```
2026-12-08 18:38:15 created garden-2026-12-08_1838.tar.gz (4.4M)
2026-12-08 18:38:15 Google Drive: off (no [gdrive] section in secrets/rclone.conf)
```

The second line gives the state of the upload: see "The upload to Google Drive".
A line `deleted garden-<date>_<time>.tar.gz` names each archive that the backup deletes.
A line `Zigbee2MQTT: no configuration.yaml in zigbee2mqtt-data/, this archive holds no Zigbee2MQTT data` says that
the backup found no data of Zigbee2MQTT to copy. The backup container reads the folder `zigbee2mqtt-data/` that existed
when it started: each procedure of [ZIGBEE.md](ZIGBEE.md) that renames this folder ends with `docker compose restart backup`.

A backup that failed writes lines with `ERROR`, the last one `ERROR: backup failed, next try in 24h`. Nothing else warns you:

```bash
# Search the log of the backup for failed backups. No output = no failure
docker compose logs backup | grep ERROR
```

The lines before `backup failed` name the cause: InfluxDB did not answer, InfluxDB refused the operator token
(`401 Unauthorized`), or the upload failed (see "The upload to Google Drive").
Correct the cause, then restart the backup container, which makes 1 backup: `docker compose restart backup`.

### What an archive holds

```
garden-2026-12-08_1838.tar.gz    the name gives the date and the time of the backup, Europe/Paris time
  garden-2026-12-08_1838/
    influxdb/                    InfluxDB: measurements, users, tokens. Made by "influx backup"
    grafana.db                   Grafana: dashboards, users, data source. Made by "sqlite3 .backup"
    collector/                   collector.yaml and water-web-config.yaml, from the volume garden-collector
    zigbee2mqtt/                 the files of zigbee2mqtt-data/, with the Zigbee network key in clear text.
                                 Not its subfolders: log/, the log files of Zigbee2MQTT
    secrets/                     the 3 files of secrets/, in clear text
```

On 2026-12-08 an archive was 4.4 MB, for 1.75 million values in InfluxDB.
An archive made before the backup copied `zigbee2mqtt-data/` has no folder `zigbee2mqtt/`.
`tar -tzf backups/<archive> | grep /zigbee2mqtt/` lists the files of Zigbee2MQTT that an archive holds, and prints nothing for such an archive.

Whoever reads an archive has full access to InfluxDB and, with `rclone.conf`, to the archives on Google Drive,
and knows the Zigbee network key, which encrypts the radio traffic with the heat pumps.
The script makes each archive readable by the owner of `backups/` only. Do not share the folder of Google Drive.

### Which archives are kept

The rule keeps the newest archive of each of the 7 most recent days that have an archive,
of each of the 5 most recent weeks that have one, and of each of the 12 most recent months that have one.
The backup deletes the others, in `backups/` and on Google Drive.
1 archive can be the newest of its day, of its week and of its month at once:
with 1 backup per day, the rule keeps 20 to 22 archives after 1 year, not 24.

- When 2 archives are made on the same day, the older one is deleted.
- The folder `backups/keep/` is outside the rule: the backup never deletes an archive that you move there,
  and uploads nothing from there. If the upload is on, an archive was uploaded when it was made, before you moved it:
  its copy on Google Drive follows the rule. Delete an archive of `keep/` yourself when you no longer need it:
  each one holds the secrets.

The rule and the interval are settings of the service `backup` in `compose.yaml`:
`BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY`, `BACKUP_KEEP_MONTHLY`, `BACKUP_INTERVAL`. A deployment applies a change of them.

### Commands of the backup

```bash
# Make 1 backup now
docker compose run --rm backup once
# List the archives of backups/, of backups/keep/ and of Google Drive
docker compose run --rm backup list
# Download 1 archive from Google Drive to backups/
docker compose run --rm backup fetch <archive>
# Run an influx command with the operator token of secrets/. This one lists the buckets
docker compose run --rm backup influx bucket list --org potager-org
```

Prefer the last command to `docker exec -it garden-reporter-influxdb influx`: the `influx` command inside the InfluxDB container
uses its own copy of the first operator token, in the volume `collector_garden-reporter-influx-config`.
It stops working when that token is deleted ("Replace a token"), and it has no token on a new server.

### The upload to Google Drive

The backup uploads with [rclone](https://rclone.org/drive/), under your Google account, to the folder `garden-reporter-backups`
of your Google Drive: the setting `GDRIVE_FOLDER` of the service `backup` in `compose.yaml`.
The upload is off until you do the setup of [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md), once.
At each backup, the line `Google Drive:` of the log gives the state of the upload:

- `Google Drive: off (no [gdrive] section in secrets/rclone.conf)`: the setup is not done. This is not an error.
- `Google Drive: off (GDRIVE_FOLDER is empty)`: the setting is empty in `compose.yaml`.
- `Google Drive: gdrive:garden-reporter-backups is up to date`: the upload worked.
- `ERROR: upload to Google Drive failed; the archive stays on the server`, after the error lines of rclone:
  Google did not answer, or the Google sign-in is expired or revoked.
  If the next backups fail too, sign in again: "Sign in again" in [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md).

If the server is lost, you get the archives without it: with a browser, in the folder `garden-reporter-backups`
of <https://drive.google.com>. The setup gives rclone the scope `drive.file`, and
"Files created with this scope are visible in the web interface" ([rclone documentation](https://rclone.org/drive/#scopes)).

## Restore

A restore replaces the data of production that the archives hold with the content of 1 archive:
all the data of InfluxDB (measurements, users, tokens),
the database of Grafana, the 2 configuration files of the collector, and the files of `zigbee2mqtt-data/` that the archive holds.
It replaces the 4 together, except `zigbee2mqtt-data/` in the 2 cases of "The restore command".
What changed in them after the archive is lost.
A restore changes nothing else: neither `secrets/`, nor the files of the repository, nor the log files of Zigbee2MQTT,
nor the data of `mqtt-web-ui`.
It brings back the tokens that were valid when the archive was made: if you replaced them since then
because somebody else knew them, replace them again after the restore ("Replace a token").

To get 1 dashboard back, do not run a restore: it replaces the 4 together. Load the archive into the test instance ("Run the test instance"
in [test/README.md](test/README.md)), export the dashboard from the Grafana of the test instance, and import it in the Grafana of production
([Grafana documentation](https://grafana.com/docs/grafana/latest/visualizations/dashboards/share-dashboards-panels/), "Export a dashboard as code").

### The restore command

`docker compose run --rm restore <archive>` runs the script `backup-service/restore.sh` in a new container.
`<archive>` is a file of `backups/`. For a file of `backups/keep/`, write `keep/<archive>`.

The script needs this state. Each procedure below produces it:

- InfluxDB runs: the script loads the data through InfluxDB.
- Grafana does not run: the script replaces the database file of Grafana, which a running Grafana holds open.
  The script checks this.
- Zigbee2MQTT does not run: it writes its files while it runs, and would overwrite the restored ones
  ("Stop, start, change the configuration" in [ZIGBEE.md](ZIGBEE.md)). The script checks this.
- The collector and the backup do not run: the collector would write into an InfluxDB that is being replaced,
  and a backup would copy data that is half restored. The script does not check this.

The script asks `Replace ALL current data of production with <archive>? Type yes:`.
With another answer than `yes`, it prints `nothing changed` and changes nothing.
A restore that worked prints these lines. On 2026-12-08 it took 21 seconds, for an archive of 4.4 MB.

```
2026/12/08 18:59:46 INFO: Restoring KV snapshot
2026/12/08 18:59:54 INFO: Restoring SQL snapshot
2026/12/08 18:59:54 INFO: Restoring TSM snapshot for shard 1         (about 120 lines like this one)
InfluxDB restored
Grafana database restored
collector config restored
Zigbee2MQTT data restored
Done: production now holds the data of <archive>
```

On an empty InfluxDB, a line `empty InfluxDB: initial setup done` comes first.
When the operator token of the archive is not the one of `secrets/`, the restore also prints
`WARN: Restoring KV snapshot overwrote the operator token` and
`NOTE: secrets/influx_operator_token is not the operator token of this archive.`:
InfluxDB now accepts the tokens of the archive, and "On the server that runs production" writes them into `secrets/`.

In 2 cases the restore leaves `zigbee2mqtt-data/` as it is, and prints another line in place of `Zigbee2MQTT data restored`:

- `NOTE: this archive holds no Zigbee2MQTT data. zigbee2mqtt-data/ is unchanged`: the archive has no folder `zigbee2mqtt/`
  ("What an archive holds").
- `WARN: Zigbee2MQTT data NOT restored: the archive holds another Zigbee network than zigbee2mqtt-data/`:
  `network_key`, `pan_id` or `ext_pan_id` is not the same in the `configuration.yaml` of the archive and in the one of the folder.
  The archive was made before the heat pumps were paired again on a new Zigbee network
  ("When `zigbee2mqtt-data/` is lost" in [ZIGBEE.md](ZIGBEE.md)). The coordinator and the heat pumps are on the network of the folder:
  with the files of the archive, both heat pumps would have to be paired again.

The errors, and what to do:

- `ERROR: no archive named <archive> in backups/`: the file is not in `backups/`,
  or `keep/` is missing in front of its name. Nothing has changed.
- `ERROR: the InfluxDB of production does not answer. It must run during a restore`: nothing has changed.
  Start InfluxDB with `docker compose up -d influxdb`. If it does not start because its data is damaged,
  restore on empty volumes: the last block of commands of "Go back after a deployment", with the files as they are.
- `ERROR: the Grafana of production is running. Stop it first: docker compose stop grafana collector backup`:
  run the command of the message. Nothing has changed.
- `ERROR: the Zigbee2MQTT of production is running. Stop it first: docker compose stop zigbee2mqtt`:
  run the command of the message. Nothing has changed.
- An error of `tar` or `gzip`, before the first line `INFO: Restoring`: the archive is damaged. Nothing has changed.
  Take another archive.
- `DB contains record of unknown migration`: the archive was made by a newer version of InfluxDB than the one that runs,
  which refuses it. Take an archive made before the newer version was deployed.
- `401 Unauthorized`: InfluxDB does not accept the token of `secrets/influx_operator_token`.
  This happens at a second run, when the first run already gave InfluxDB the tokens of the archive.
  Write the 2 token files of the archive into `secrets/` with the `tar` command of "On the server that runs production",
  then run the restore again.
- Any other error, after the first line `INFO: Restoring`, stops the restore in its middle.
  The data of production is then incomplete, and the archive is intact.
  Run the same command again: a restore starts from the beginning and replaces everything.

### On the server that runs production

In the commands, `<archive>` is the archive to restore. `<new archive>` is the archive that `backup once` makes here:
its line `created garden-<date>_<time>.tar.gz` gives the name.

```bash
# Move the archive to restore to backups/keep/, if it is in backups/.
# The next command makes a backup, and a backup deletes the older archives of its day
mkdir -p backups/keep
mv backups/<archive> backups/keep/
# Make an archive of the current data, and move it to backups/keep/ too: with it you can undo this restore.
# If this backup fails because the data is damaged, go on without it
docker compose run --rm backup once
mv backups/<new archive> backups/keep/
# Stop Grafana, the collector, the backup and Zigbee2MQTT. InfluxDB, Mosquitto and mqtt-web-ui keep running.
# No command reaches the heat pumps until Zigbee2MQTT starts again, with the last command of this procedure
docker compose stop grafana collector backup zigbee2mqtt
# Restore the archive. The command asks: Replace ALL current data of production with <archive>? Type yes:
docker compose run --rm restore keep/<archive>
```

Go on when the restore has printed its last line, `Done: production now holds the data of <archive>`.
Without this line, read the errors of "The restore command" first: the next command gives `secrets/` the tokens
of the archive, and they are the right ones only when InfluxDB holds the data of the archive.
After an error that changed nothing, you can also give up the restore: type only the last command below,
which starts the 4 containers again.

```bash
# Write the 2 token files of the archive over the ones of secrets/. If they are the same, nothing changes.
# After a restore, InfluxDB accepts the tokens of the archive, and only them
tar -xzf backups/keep/<archive> --strip-components=1 --wildcards '*/secrets/influx_*'
# Start the 4 stopped containers. The backup container makes 1 backup of the restored data
docker compose start grafana collector backup zigbee2mqtt
```

Then do "Check that Zigbee2MQTT works" in [ZIGBEE.md](ZIGBEE.md), and check production as in step 5 of "Deploy a change".

### On a new server

The new server needs:

- Docker, a clone of this repository, and the archive, copied to any folder of the new server.
  If the old server is lost, the archive comes from Google Drive: see the end of "The upload to Google Drive".
- The radio module, plugged in. Without `/dev/ttyUSB0`, Docker refuses to start the collector:
  `error gathering device information while adding custom device "/dev/ttyUSB0"`.
- The address 192.168.1.66. The water controller sends its reports to this address, and the data source of Grafana uses it.
- A user with the UID 1000: check with `id -u`. With another UID, see the point about the UID in "Secrets".
- No backup container running on the old server: 2 backup containers that upload to the same folder of Google Drive
  delete each other's archives.
- For Zigbee2MQTT: an archive that holds the folder `zigbee2mqtt/` ("What an archive holds").
  With an archive without it, "Start on a new server" in [ZIGBEE.md](ZIGBEE.md) says how to go on.

```bash
# Put the archive in backups/keep/. <path of the archive> is the place of the file on the new server,
# with its name: for example ~/Downloads/garden-2026-12-08_1838.tar.gz
mkdir -p backups/keep
cp <path of the archive> backups/keep/
# Create the folder secrets/ from the copy that the archive holds
tar -xzf backups/keep/<archive> --strip-components=1 --wildcards '*/secrets'
# Create the volume of the collector. compose.yaml declares it external, so Compose does not create it
docker volume create garden-collector
# Build the 3 images
docker compose build
# Start InfluxDB alone. It is empty: the restore sets it up
docker compose up -d influxdb
# Restore the archive. The command asks: Replace ALL current data of production with <archive>? Type yes:
docker compose run --rm restore keep/<archive>
# Start the 3 other containers of the garden: Grafana, the collector, the backup
docker compose up -d grafana collector backup
```

Then check the 4 containers of the garden as in step 5 of "Deploy a change": at this point, `docker compose ps` lists these 4 only.
Mosquitto, Zigbee2MQTT and `mqtt-web-ui`, the 3 other containers of production, come last: follow "Start on a new server"
in [ZIGBEE.md](ZIGBEE.md), then "Start on a new server" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md).

## Secrets

The 4 containers of the garden have 3 secrets, each in 1 file of the folder `secrets/`:

```
secrets/influx_token             an all-access token of InfluxDB: all rights in the organisation potager-org
                                 The collector writes with it. The data source of Grafana reads with it
secrets/influx_operator_token    the operator token of InfluxDB: its administrator token.
                                 The backup and the restore use it
secrets/rclone.conf              the Google sign-in of rclone, the tool that uploads. Empty file: no upload
```

`compose.yaml` gives each container the files that it needs, as read-only files `/run/secrets/<name>`:
the collector gets `influx_token`, the restore gets `influx_operator_token`, the backup gets the 3 files and copies them into each archive.

- InfluxDB keeps only a hash of each token and cannot show a token again:
  "Because hashing prevents recovery of the original token string, replace lost tokens by creating a new token"
  ([InfluxDB documentation](https://docs.influxdata.com/influxdb/v2/admin/tokens/#token-hashing)).
- After a change in a file of `secrets/`, restart the containers that read it: `docker compose restart backup`,
  and also `docker compose restart collector` for `influx_token`.
- Do not delete or rename a file of `secrets/`: a container whose file is missing does not start.
- The logins of Grafana and of the administration page of InfluxDB are not in `secrets/`:
  Grafana and InfluxDB store them with their data, so every archive holds them.
- The Zigbee network key, the secret of Zigbee2MQTT, is not in `secrets/` either: it is in `zigbee2mqtt-data/`,
  and in every archive that holds this folder ([ZIGBEE.md](ZIGBEE.md)).
- The collector runs with the UID 1000, and Docker gives it `secrets/influx_token` with the rights that the file has on the server.
  The file is readable by its owner only. So your user on the server must have the UID 1000: check with `id -u`.
  With another UID, run `chmod 644 secrets/influx_token`.

### Replace a token

Replace the 2 tokens when somebody else may know them, for example when an archive got into other hands.
An archive also holds `rclone.conf`: in that case, also do "Remove the access" in [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md).
And it holds the Zigbee network key: a new key needs a new Zigbee network, on which both heat pumps are paired again
("When `zigbee2mqtt-data/` is lost" in [ZIGBEE.md](ZIGBEE.md)).

The order is the same for both tokens: create the new token, write it into its file only if InfluxDB accepts it,
restart the containers that read the file, check that they work, and only then delete the old token.
The description of a new token ends with the date and the time of the clock of the server, which is in UTC:
the list of the tokens then tells the new token from the old ones.

**The operator token.**

```bash
# Create a second operator token, with the description "operator-<date>_<time>".
# The shell keeps the token in the variable NEW and does not display it
NEW=$(docker compose run --rm backup influx auth create --operator --org potager-org \
      --description "operator-$(date +%F_%H%M)" --hide-headers | cut -f3)
# Ask InfluxDB whether it accepts the new token, and write the token into its file only if it does.
# The command prints "written" or "not written". With "not written", stop here: no file has changed
curl -sf -o /dev/null -H "Authorization: Token $NEW" http://localhost:8086/api/v2/authorizations \
    && echo "$NEW" > secrets/influx_operator_token && echo written || echo "not written"
# Restart the backup container. It reads the new file and makes 1 backup
docker compose restart backup
# Wait 10 seconds, then show the log of this backup. A line "created garden-...": the new token works
docker compose logs --since 2m backup
```

**The token of the collector.**

```bash
# Create a second token for the collector, with the description "collector-<date>_<time>"
NEW=$(docker compose run --rm backup influx auth create --all-access --org potager-org \
      --description "collector-$(date +%F_%H%M)" --hide-headers | cut -f3)
# Write the token into its file only if InfluxDB accepts it: "written" or "not written", as above
curl -sf -o /dev/null -H "Authorization: Token $NEW" http://localhost:8086/api/v2/buckets \
    && echo "$NEW" > secrets/influx_token && echo written || echo "not written"
# Restart the 2 containers that read this file
docker compose restart collector backup
```

Grafana holds a copy of this token. In Grafana, open "Connections", "Data sources", `influxdb`.
Paste the content of `secrets/influx_token` in the field "Token", then click "Save & test".
Grafana answers `datasource is working`.

Wait 20 minutes, then read the log of the collector as in step 5 of "Deploy a change":
lines `awakening end after sec:`, and no `Cant reach influx-db`.

**The old tokens.** Delete them when the backup, the collector and Grafana work with the new ones.
In the list that the first command prints, an operator token is the line `potager's Token` or a line `operator-<date>_<time>`.
A token of the collector is the line with an empty description or a line `collector-<date>_<time>`.
Of each kind, keep the line with the newest date, which you just created. The other lines are the old tokens:
`<ID of the old token>` stands for the first column of such a line.

```bash
# List the tokens: their ID and their description
docker compose run --rm backup influx auth list | cut -f1,2
# Delete 1 old token. Type this command once for each old token
docker compose run --rm backup influx auth delete --id <ID of the old token>
```

## Versions

Each version is written in the file and the line that this table gives. To change a version, change its line, then follow
"Deploy a change". For Mosquitto and Zigbee2MQTT, follow "Change a version" in [ZIGBEE.md](ZIGBEE.md) instead.
For the 2 lines whose file is in `mqtt-web-ui/`, follow "Deploy a change" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md) instead.

```
InfluxDB            compose.yaml                 image: influxdb:2.10.1
                    backup-service/Dockerfile    FROM influxdb:2.10.1
Grafana             compose.yaml                 image: grafana/grafana:13.3.2
Mosquitto           compose.yaml                 image: eclipse-mosquitto:2.1.4-alpine
Zigbee2MQTT         compose.yaml                 image: ghcr.io/koenkk/zigbee2mqtt:2.14.4
rclone              backup-service/Dockerfile    FROM rclone/rclone:1.76.0 AS rclone
Python              Dockerfile                   FROM python:3.14.10-slim-trixie
                    mqtt-web-ui/Dockerfile       FROM python:3.14.10-slim-trixie
Python libraries    Pipfile.lock                 1 exact version per library
                    mqtt-web-ui/requirements.txt 1 exact version per library
```

- **InfluxDB** is written in 2 files: the image of the backup is built on the image of InfluxDB,
  so that the backup uses the `influx` command of the same version as InfluxDB. Change both lines together.
  Read the [release notes](https://docs.influxdata.com/influxdb/v2/reference/release-notes/influxdb/) of the new version first.
- **Grafana**: "Each minor release is supported for 9 months after its release date". The support of 13.3 ends on 2027-07-20
  ([Grafana documentation](https://grafana.com/docs/grafana/latest/upgrade-guide/when-to-upgrade/)).
  Read the [upgrade guide](https://grafana.com/docs/grafana/latest/upgrade-guide/) of the new version first.
  Grafana installs some plugins by itself at its first start. `GF_PLUGINS_PREINSTALL_AUTO_UPDATE: "false"`, in `compose.yaml`,
  stops it from updating them at each start
  ([setting `preinstall_auto_update`](https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/)).
- **rclone**: the 2 `docker run` commands of [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md) name the same image, `rclone/rclone:1.76.0`.
  Change them together with the line of `backup-service/Dockerfile`.
- **Python** 3.14 gets security fixes until 2030-10 ([Python documentation](https://devguide.python.org/versions/)).
  The command at the end of this section names the same image: change it together with the line of `Dockerfile`.
  The line of `mqtt-web-ui/Dockerfile` fixes the Python of `mqtt-web-ui`: it can change without the 2 others.
- **Python libraries.** `Pipfile` lists the libraries of the collector, without version. `Pipfile.lock` fixes the version of each one.
  The command below writes `Pipfile.lock` again, with the newest versions. The new file is a change: test it and deploy it.
  `mqtt-web-ui/requirements.txt` fixes the libraries of `mqtt-web-ui`: the first lines of `mqtt-web-ui/requirements.in`
  say how to change a version.
- **Not fixed**: 2 tools that a build installs in the images, `pipenv` in the image of the collector and the `sqlite3` command
  in the image of the backup. A build can install a newer version of them.

```bash
# Run pipenv in a container of the Python image of the collector, in the folder collector/.
# --user: the new Pipfile.lock belongs to you. HOME=/tmp: pip needs a folder that it can write
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/w -w /w python:3.14.10-slim-trixie \
    sh -c 'pip install -q pipenv && python -m pipenv lock'
```

### Before 2026-12-10

Until 2026-12-10, production was 3 containers without backup: InfluxDB 2.7.10, Grafana 11.2.0 and the collector on Python 3.10.
`compose.yaml` fixed no version (`image: influxdb:2`, `image: grafana/grafana`), and the token of the collector
was a variable of the file `env_file`. The upgrade to the versions of InfluxDB, Grafana and Python above was rehearsed
on the test instance, then done on production on 2026-12-10. The archives made just before it are in `backups/keep/`.
The procedure of this upgrade, `UPGRADE.md`, served once and is deleted: git holds it in commit `a5e9dca`.
Mosquitto and Zigbee2MQTT were added on 2026-12-11, and `mqtt-web-ui` on 2026-12-12.

2 things of that time are still on the server. Delete them when you no longer need them:

- The 2 images of the old versions, `influxdb:2` (2.7.10) and `grafana/grafana:latest` (11.2.0):
  `docker rmi influxdb:2 grafana/grafana:latest`.
- `backup_influxdb/`, the folder of the old manual backups of InfluxDB. It holds tokens in clear text. Git ignores this folder.
