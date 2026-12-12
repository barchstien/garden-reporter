# Test instance

## Purpose

**Production** is the 7 Docker containers that run on the server, with their data. 4 of them work for the garden:
InfluxDB, Grafana, the collector and the backup container. [OPERATIONS.md](../OPERATIONS.md) describes production,
and how a change in the files of `collector/` is **deployed** to it.

The **test instance** shows the result of a change of these 4 containers before you deploy it. It is a second set of the 4,
on the same server, made from the same files, and it holds a copy of their data.
Production keeps running during the test. The test instance changes nothing in the containers of production
and nothing in their data.

The test instance does not have the 3 other containers of production, Mosquitto, Zigbee2MQTT and `mqtt-web-ui`, which control
the heat pumps of the house ([ZIGBEE.md](../ZIGBEE.md), [mqtt-web-ui/README.md](../mqtt-web-ui/README.md)).
A second Zigbee2MQTT would use the Zigbee coordinator of production, the only one. And nothing that the test instance tests
uses them: the collector and the backup container need InfluxDB and Grafana, and need none of these 3.

A test has 4 steps. "Run the test instance" gives their commands.

1. Make an **archive**: 1 file that holds all the data of the 4 containers of the garden.
   The backup container makes 1 archive per day, and 1 command makes 1 at any time.
2. Create the test instance, and load the archive into it.
3. Check the result: the 4 containers run, the collector records, the backup container makes an archive, the dashboards show the data.
4. Delete the test instance.

Run a test before you deploy a change of the 4 containers of the garden: it is step 3 of "Deploy a change" in OPERATIONS.md.
The test instance is also the way to look into an archive without restoring it in production: see "Restore" in OPERATIONS.md.

## How it works

**The test instance is made from the files that you are about to deploy.**
Compose creates it from `compose.yaml`, the file that a deployment reads, and builds the image of the collector and the image
of the backup from the same files as a deployment. So the versions of InfluxDB, Grafana and Python, and the code,
are the ones that you will deploy. A second file, `test/compose.test.yaml`, replaces the values that 2 sets of containers
cannot share on 1 server, and removes the services `mosquitto`, `zigbee2mqtt` and `mqtt-web-ui`.
"How it is kept apart from production" lists these differences.

**It holds the real data.** The service `restore` of `compose.yaml` loads 1 archive into the test instance:
the measurements of InfluxDB, the database of Grafana with its dashboards and its users, and the configuration of the collector.
The change is then tested on the real measurements and the real dashboards.
The archive also holds the files of Zigbee2MQTT, with the Zigbee network key. The restore writes them into a volume
of the test instance, `garden-test_zigbee2mqtt-data`, which no other container uses: the backup and the restore
of the test instance get this volume in place of `zigbee2mqtt-data/`, the folder of the Zigbee2MQTT of production.

**A script imitates the hardware.** In production, the collector receives the measurements of the probes through a radio module
on USB (`/dev/ttyUSB0`), and the water controller calls the collector over HTTP, at `192.168.1.66:8000`.
The test instance has neither: production uses the only radio module, and the water controller calls the address of production.
The script `test/mocks.py` takes their place: every minute, it sends to the collector of the test instance
what the probes and the water controller send. The code of the collector runs unchanged. See "How the mocks work".

```
PRODUCTION, Compose project "collector"              TEST INSTANCE, Compose project "garden-test"

radio module, probes     water controller            test/mocks.py: fake radio, fake water controller
        |                      |                                        |
        v                      v                                        v
       COLLECTOR   port 8000                                 COLLECTOR   port 18000
           |  writes                                             |  writes
           v                                                     v
       INFLUXDB    port 8086                                 INFLUXDB    port 18086
           ^  reads                                              ^  reads
       GRAFANA     port 3000                                 GRAFANA     port 13000

       BACKUP  -->  1 archive in backups/  ---- restore ---->  loaded into the 3 containers above
                                                             BACKUP  -->  archives in test/backups/

       ZIGBEE2MQTT, MOSQUITTO, MQTT-WEB-UI: the heat pumps   (not in the test instance)
```

## How it is kept apart from production

Docker Compose groups the containers, the volumes and the network that it creates into a **project**, and a command acts on 1 project:
"Compose uses a project name to isolate environments from each other"
([Docker documentation](https://docs.docker.com/compose/how-tos/project-name/)).
Production is the project `collector`: `docker compose`, typed in `collector/`, takes the name of the folder as project name.
The test instance is the project `garden-test`.

**Every command for the test instance starts with `./test/test.sh`, in place of `docker compose`.**
The script `test/test.sh` creates the folder `test/backups/` if it is missing, then runs:

```
docker compose -p garden-test -f compose.yaml -f test/compose.test.yaml <the arguments that you gave>
```

`-p garden-test` names the project. The 2 options `-f` make Compose read `compose.yaml`, then apply `test/compose.test.yaml`
on top of it ([merge rules](https://docs.docker.com/reference/compose-file/merge/)). `compose.yaml` is not modified.

What differs between the two:

```
                          production                             test instance

containers                garden-reporter-influxdb, -grafana,    garden-test-influxdb, -grafana,
                          -collector, -backup, -mosquitto,       -collector, -backup
                          -zigbee2mqtt, -mqtt-web-ui
ports on the server       InfluxDB 8086, Grafana 3000,           InfluxDB 18086, Grafana 13000,
                          collector 8000 and 8087,               collector 18000
                          Zigbee2MQTT 8080,
                          Mosquitto 9001 and 9883,
                          mqtt-web-ui 8090
network                   collector_default, and the network     garden-test_default
                          of the server for the collector
volumes of InfluxDB       collector_garden-reporter-influx-data, the same 3 names, with garden-test_
and of Grafana            -influx-config and -grafana            in place of collector_
volume of the collector   garden-collector                       garden-test_garden-collector
built images              garden-collector, garden-backup,       garden-test-collector, garden-test-backup
                          garden-mqtt-web-ui
radio module              /dev/ttyUSB0                           none
program of the collector  source/collector.py                    test/mocks.py, which starts source/collector.py
restore script            backup-service/restore.sh              test/restore.sh, which runs
                                                                 backup-service/restore.sh
address of InfluxDB       http://localhost:8086 (collector),     http://influxdb:8086 (collector and Grafana)
                          http://192.168.1.66:8086 (Grafana)
folder where the backup   backups/                               test/backups/
container writes
data of Zigbee2MQTT, for  folder zigbee2mqtt-data/               volume garden-test_zigbee2mqtt-data
the backup and the restore
upload to Google Drive    when it is turned on                   never
```

The project name sets the network and the volumes of InfluxDB and of Grafana: Compose puts the project name in front of their names.
The file `test/compose.test.yaml` sets the other lines of the table. In this file, a comment next to each value
gives the value that `compose.yaml` holds.

The address of InfluxDB needs 2 more changes, because the archive holds the configuration of production.
`test/mocks.py` writes `http://influxdb:8086` in the configuration of the collector each time the collector starts,
and `test/restore.sh` writes it in the database of Grafana at each restore.
On the network `garden-test_default`, the name `influxdb` is the container `garden-test-influxdb`.

What the two share:

- The server. The test instance uses about 0.5 GB of the 15 GB of memory of the server.
- The files of `collector/`, with `secrets/` and `backups/`. The test instance reads them, and writes in `test/backups/` only.
  It does not read `mosquitto/`, `zigbee2mqtt-data/` and `mqtt-web-ui/`: `test/compose.test.yaml` removes the 3 services that use them,
  and gives the backup and the restore a volume in place of `zigbee2mqtt-data/` ("It holds the real data").
- The tokens and the passwords, because the data of the test instance is a copy. The InfluxDB of production accepts the token
  of the collector of the test instance: nothing but the address `http://influxdb:8086` keeps this collector away from it.

4 mistakes make the test act on production:

1. **`docker compose` typed in place of `./test/test.sh`.** The command acts on production, even when you type it in `collector/test/`:
   "Compose traverses the working directory and its parent directories looking for a compose.yaml"
   ([Docker documentation](https://docs.docker.com/reference/cli/docker/compose/)).
   `docker compose up -d` deploys. `docker compose down -v` removes the 7 containers of production and deletes the volumes of InfluxDB, of Grafana and of `mqtt-web-ui`, with all the measurements and the schedule of the heat pumps.
2. **The address `influxdb` replaced with `192.168.1.66`.** In `test/mocks.py`, the collector of the test instance then writes
   its fake measurements into the InfluxDB of production. In `test/restore.sh`, the Grafana of the test instance then shows
   the measurements of production.
3. **A line removed from `test/compose.test.yaml`.** The value of `compose.yaml` then applies, and it is the one of production.
   Without the 2 lines `garden-collector:` and `external: false`, the test instance uses the volume `garden-collector` of production,
   and writes the fake radio into the `collector.yaml` of production. Without the line `GDRIVE_FOLDER: ""`,
   the backup container of the test instance uploads to Google Drive, and deletes archives of production there.
   Without the line `- zigbee2mqtt-data:/data/zigbee2mqtt` of the service `restore`, a restore in the test instance
   writes the Zigbee2MQTT files of the archive into `zigbee2mqtt-data/`, while the Zigbee2MQTT of production uses this folder.
4. **The watering schedule changed on port 8000 in place of port 18000.** Port 8000 is the web page of the collector of production:
   the real water controller applies the schedule that you submit there.

This command shows on what `./test/test.sh` acts. It creates no container, no volume and no network:

```bash
# Display what the test instance would build and create, without doing it.
# Every network, volume and container of the list has a name that starts with "garden-test"
./test/test.sh --dry-run up -d --build
```

## Run the test instance

Type the commands in `collector/`. In the commands, `<archive>` stands for the name of the archive:
`garden-<date>_<time>.tar.gz`, for example `garden-2026-12-08_1838.tar.gz`.

If the change is a new version of InfluxDB or of Grafana, read "When the change is a new version of InfluxDB or of Grafana" first:
it changes the order of the steps.

### Step 1: make an archive

```bash
# Make 1 backup now: 1 archive of the data of production
docker compose run --rm backup once
```

The command prints a line `created garden-<date>_<time>.tar.gz`: this is the name of the archive. The file is in the folder `backups/`.

It is the only command of a test that starts with `docker compose`: it acts on production.
It does what the backup container does once a day ("Backup" in OPERATIONS.md), in 1 more container that lives
for the time of the backup. It also deletes an older archive of the same day.
If your change concerns the service `backup` in `compose.yaml`, make the archive before you change the file:
this command reads `compose.yaml` as it is.

Skip this step when the procedure that sent you here already made the archive and moved it to `backups/keep/`:
"Deploy a change" in OPERATIONS.md does it. In the restore command of step 2, write then `keep/<archive>`.

### Step 2: create the test instance and load the archive

```bash
# Delete what is left of a previous test instance: the containers, the volumes and the network
# of the project garden-test. When there is none, the command prints nothing
./test/test.sh down -v
# Build the 2 images of the test instance from the files of collector/
./test/test.sh build
# Start the InfluxDB of the test instance, alone.
# A restore needs InfluxDB running, and Grafana, the collector and the backup container not running
./test/test.sh up -d influxdb
# Load the archive into the test instance. The command asks a question: type yes
./test/test.sh run --rm restore <archive>
# Start the 3 other containers: Grafana, the collector with the mocks, the backup container
./test/test.sh up -d
```

The restore command reads the archive in `backups/`, the folder of production. Its container gets this folder read-only.
It asks `Replace ALL current data of the test instance with <archive>? Type yes:`.
A restore that worked ends with these 2 lines, after about 20 seconds:

```
Done: the test instance now holds the data of <archive>
Test instance: Grafana now reads http://influxdb:8086, the InfluxDB of the test instance
```

2 other messages of the restore:

- `ERROR: no archive named <archive> in backups/`. List the archives with `ls backups/ backups/keep/`.
  For an archive of `backups/keep/`, the name is `keep/<archive>`.
- A question or an error that names `production`. You typed `docker compose` in place of `./test/test.sh`.
  To the question, answer anything but `yes`: the restore then changes nothing. Type the command again, with `./test/test.sh`.

### Step 3: check the result

**The containers run.**

```bash
# List all the containers of the server, with the time since each one started
docker ps --format 'table {{.Names}}\t{{.Status}}'
```

Each of the 4 containers `garden-test-...` shows `Up` and a few minutes, for example `Up 3 minutes`.
Each of the 7 containers `garden-reporter-...` shows a time that starts before the test, for example `Up 3 days`:
the test did not restart it.
A container that shows `Restarting` starts again and again: read its log with `./test/test.sh logs <service>`,
where the service is `influxdb`, `grafana`, `collector` or `backup`.

**The collector records.** Wait 2 minutes after the containers started.

```bash
# Show what the collector of the test instance printed in the last 2 minutes
./test/test.sh logs --since 2m collector
# Search the whole log of the collector for the texts that show a problem. No output = no problem
./test/test.sh logs collector | grep -E 'Traceback|Cant reach|Error while|ERROR|FAILED'
# Count the values that the InfluxDB of the test instance received in the last 2 minutes.
# The command runs in a new container of the backup image, which holds the influx command and the operator token
./test/test.sh run --rm backup influx query --org potager-org \
    'from(bucket:"potager-bucket") |> range(start: -2m) |> group() |> count()'
```

Every minute, the log shows, among other lines, 2 lines for each probe: `[mock] fake radio: probe "<name>" wakes up`,
printed by `mocks.py`, then `<address> <name> awakening end after sec:`, printed by the collector when it has read
the measurements of the probe. It also shows `-- report !`, printed by the collector when it receives the report
of the fake water controller.

The second command finds 4 kinds of problem. `Traceback` is a Python error in the collector.
`Cant reach` is a measurement that was not written to InfluxDB. `Error while` and `ERROR, dropping record` are a measurement
that the collector dropped. `[mock] ERROR` and `FAILED` are a collector that did not start, that stopped,
or that did not answer the fake water controller: the lines above them in the log give the cause.

The count is in the column `_value`. With the 4 probes of production, the collector writes 22 values per minute:
the count is 44 or more. 0, or no output, means that nothing was written.

**The backup container makes an archive.**

```bash
# Show the log of the backup container of the test instance
./test/test.sh logs backup
```

The backup container makes 1 backup when it starts. Its log shows a line `created garden-<date>_<time>.tar.gz`,
a line `Google Drive: off (GDRIVE_FOLDER is empty)`, and no line with `ERROR`.

**The pages show the data.**

- The Grafana of the test instance, <http://192.168.1.66:13000>. Log in with your user of production:
  the users and the passwords came with the archive.
  Open each dashboard next to the same dashboard of production, <http://192.168.1.66:3000>.
  Up to the time of the archive, both show the same curves, and no panel of the test instance shows an error.
  After it, the test instance shows the fake measurements: 1 point per minute, always the same values.
- The web page of the collector of the test instance, <http://192.168.1.66:18000>. "Last report" gives the current minute.
  A watering schedule that you submit on this page stays in the test instance.

Open the Grafana of the test instance in a private window of the browser. In the same window, a login on one Grafana
ends your session on the other: "Cookies do not provide isolation by port"
([RFC 6265, section 8.5](https://www.rfc-editor.org/rfc/rfc6265.html#section-8.5)).

### Step 4: decide, then delete the test instance

- All the checks are good: the change can be deployed. Go back to the procedure that sent you here:
  for a deployment, step 4 of "Deploy a change" in [OPERATIONS.md](../OPERATIONS.md).
- A check fails: do not deploy. Correct the files, then do step 2 again: it builds the images again and loads the archive again.

When you no longer need the test instance, delete it:

```bash
# Delete the containers, the volumes and the network of the test instance
./test/test.sh down -v
# Delete the 2 images of the test instance. down -v leaves them
docker rmi garden-test-collector garden-test-backup
# Delete the archives that the backup container of the test instance made:
# each one holds the files of secrets/ and the Zigbee network key in clear text.
# Type the path in full: backups/ alone is the folder of the archives of production
rm -r test/backups
```

A test instance that you do not delete keeps running, and Docker starts it again after a reboot of the server.

### When the change is a new version of InfluxDB or of Grafana

A new version converts the data that it finds in its volume when it starts. In production it will find the data of the old version.
Steps 1 to 3 do not show this: they start the new version on an empty volume, then load the archive.
To see the conversion on the test instance, load the archive under the old version, then deploy the new version on it:

1. In `compose.yaml`, write the old version in the line `image:` of InfluxDB or of Grafana.
2. Do steps 1 and 2. The test instance now runs the old version with the data of the archive, as production does.
   Display the version of InfluxDB and the version of Grafana: each answer holds the word `version`.
   Where you changed the line `image:`, the answer gives the old version.
   ```bash
   # Display the version of the InfluxDB of the test instance, then the version of its Grafana.
   # Grafana answers about 20 seconds after its start: if the second command prints nothing, type it again
   curl -s http://localhost:18086/health
   curl -s http://localhost:13000/api/health
   ```
3. In `compose.yaml`, write the new version again.
4. Deploy on the test instance:
   ```bash
   # Replace the containers of the test instance that differ from the files. Their volumes stay:
   # it is the command of a deployment, typed for the test instance
   ./test/test.sh up -d --build
   ```
   Compose shows `Started` for each container that it replaced, and `Running` for each container that it kept.
   Display the 2 versions again, with the 2 commands of point 2: the answer now gives the new version.
5. Do step 3, with 2 differences. `Cant reach influx-db` can appear in the log of the collector for the seconds
   during which InfluxDB was replaced. And the log of the backup container can show a backup made under the old version:
   Compose keeps the backup container when its image did not change. So make 1 backup under the new version:
   ```bash
   # Make 1 backup of the test instance now
   ./test/test.sh run --rm backup once
   ```
   It prints a line `created garden-<date>_<time>.tar.gz`, and no line with `ERROR`. It can also print a line
   `deleted garden-<date>_<time>.tar.gz`: the archive that the backup container of the test instance made earlier the same day.

## What the test instance does not check

1. **The hardware**: the radio module, the real probes, the real water controller.
   The fake radio does not lose, delay or damage a frame, unlike a real radio link, and it uses neither the USB driver
   nor the access rights of `/dev/ttyUSB0`. The fake water controller does not apply the watering schedule that it receives.
2. **The upload to Google Drive**: the backup container of the test instance does not upload.
3. **The lines that `test/compose.test.yaml` replaces.** In `compose.yaml`: the names of the containers and of the 2 images,
   the ports, `network_mode: host` and `devices` of the collector, the volume `garden-collector`, `GDRIVE_FOLDER`,
   the folder `./backups` of the backup, the folder `./zigbee2mqtt-data` of the backup and of the restore,
   and the `entrypoint` of the restore. In `Dockerfile`: the line `CMD`.
4. **A change of `collector.yaml` or of `water-web-config.yaml`**, the file of the watering schedule.
   The test instance runs with the 2 files of the archive.
   A deployment does not apply these 2 files either ("Configuration of the collector" in [OPERATIONS.md](../OPERATIONS.md)).
5. **The conversion of the stored data by a new version of InfluxDB or of Grafana**,
   unless you follow "When the change is a new version of InfluxDB or of Grafana".
6. **Mosquitto, Zigbee2MQTT and `mqtt-web-ui`**: the test instance does not have them. A change of Mosquitto or of Zigbee2MQTT
   follows [ZIGBEE.md](../ZIGBEE.md). A change of `mqtt-web-ui` is checked by its own automated tests
   ([mqtt-web-ui/test/README.md](../mqtt-web-ui/test/README.md)).
   No Zigbee2MQTT starts on the files that the restore of the test instance writes.

Points 1, 2 and 3 are checked on production, after the deployment: step 5 of "Deploy a change" in [OPERATIONS.md](../OPERATIONS.md).

## How the mocks work

`test/compose.test.yaml` makes `test/mocks.py` the program of the container `garden-test-collector`.
`mocks.py` does 3 things, in this order:

1. In the `collector.yaml` that the restore put in the volume of the collector, it writes the serial port of the fake radio
   (key `xbee.port`) and the address `http://influxdb:8086` (key `influxdb.hostname`).
2. It starts the collector, `source/collector.py`.
3. Every 60 seconds, it imitates each probe of `collector.yaml`, then the water controller.

When the collector does not start, or when it stops, `mocks.py` prints a line `[mock] ERROR:` and ends.
Docker then starts the container again.

**The fake radio** takes the place of the radio module and of the probes. `mocks.py` creates a pseudo-terminal,
with the Python function `pty.openpty()`: 2 ends that are linked like the 2 ends of a serial cable.
One end is a device file, `/dev/pts/<number>`: the collector opens it as its serial port, the way it opens `/dev/ttyUSB0` in production.
`mocks.py` keeps the other end. For each probe, `mocks.py` sends the frame that the probe sends when it wakes up.
The collector then asks the probe for its measurements, and `mocks.py` answers as the probe does.
The comments of `mocks.py` give the frames.
The measurements are fixed values, the same for every probe. A fake probe wakes up every minute, a real probe every 15 minutes.

**The fake water controller** takes the place of the water controller of [water-control/](../../water-control/).
The real one sends a report to the collector every 15 minutes: the HTTP request `GET /report` on port 8000.
The collector answers with the watering schedule. `mocks.py` sends the same request every 60 seconds, with fixed values,
to the web server of the collector, which runs in the same container (`http://localhost:8000`).
