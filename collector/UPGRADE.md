# Upgrade of production to InfluxDB 2.10.1, Grafana 13.3.2 and Python 3.14.10

This procedure is done once. Its last step deletes this file.

[OPERATIONS.md](OPERATIONS.md) and [test/README.md](test/README.md) describe production as it is after this upgrade.
Their commands need the folders `secrets/` and `backups/`, which do not exist yet: step 1 below creates them.
Until the upgrade is done, which is step 5 below:

- Follow this file, not "Deploy a change" of OPERATIONS.md.
- Do not type `docker compose up -d` in `collector/`: with the files as they are now, this command is the upgrade.
  To stop and start the containers, use `docker compose stop` and `docker compose start`.

Until step 8 is done, the way back is "Go back" of this file, not "Go back after a deployment" of OPERATIONS.md.

## Purpose

Production is the 3 containers that run on the server `potager`: InfluxDB, Grafana and the collector.
They were created from the files of `collector/` as git holds them (commit `5a914b5`).
The upgrade makes them match the files of `collector/` as they are in the working folder:
the changed `compose.yaml`, `Dockerfile`, `Pipfile.lock` and `source/influxdb_writer.py`, and the new folder `backup-service/`.
4 reasons:

- Python 3.10, in the image of the collector, reached its end of life on 2026-10-01: it gets no security fix any more
  ([Python documentation](https://devguide.python.org/versions/)).
- Grafana 11 is not supported since 2026-06-25
  ([Grafana documentation](https://grafana.com/docs/grafana/latest/upgrade-guide/when-to-upgrade/)).
- The versions were not fixed. The old `compose.yaml` said `image: influxdb:2` and `image: grafana/grafana`:
  the version was the newest one on the day of the download.
- The data had no automatic backup.

## What the upgrade changes

```
              before the upgrade                         after the upgrade
InfluxDB      2.7.10                                     2.10.1
              the old compose.yaml gives it              gets no variable: the InfluxDB server uses
              the 5 variables of env_file                none of them
Grafana       11.2.0                                     13.3.2, with 1 setting:
                                                         it does not update its plugins at each start
collector     Python 3.10.20                             Python 3.14.10, with the Python libraries
                                                         of the new Pipfile.lock
              token, ORG and BUCKET from env_file        token from secrets/influx_token,
                                                         ORG and BUCKET from compose.yaml
backup        does not exist                             new container garden-reporter-backup:
                                                         1 archive when it starts, then 1 every 24 hours
```

**`env_file` and `secrets/`.** Before the upgrade, the file `env_file` holds 5 variables, and the old `compose.yaml`
gives them all to the containers of InfluxDB and of the collector, with the line `env_file: ./env_file`.
After the upgrade, nothing reads `env_file`:

- `INFLUX_TOKEN`, the token of the collector, becomes the file `secrets/influx_token` (step 1).
- `ORG` and `BUCKET` are 2 lines of the service `collector` in `compose.yaml`: they are names, not secrets.
- `USERNAME` and `PASSWORD` are the login of the administration page of InfluxDB. They served once, to set InfluxDB up.
  InfluxDB stores them with its data, and no container needs them.

The new folder `secrets/` holds 2 more files that `env_file` never held: the operator token of InfluxDB, for the backup,
and the Google sign-in for the upload ("Secrets" in [OPERATIONS.md](OPERATIONS.md)).
Keep `env_file` until step 8: step 1 reads it, and the way back "Back to the old collector only" needs it. Step 8 deletes it.

An archive is one file that holds the data of InfluxDB, the database of Grafana, the configuration of the collector
and the secrets: see "Backup" in [OPERATIONS.md](OPERATIONS.md). Its name is `garden-<date>_<time>.tar.gz`.
In the commands of this file, `<archive>` stands for this name.

The volumes are kept. InfluxDB 2.10.1 and Grafana 13.3.2 convert the data that they find in them when they start.

## The procedure in 8 steps

1. Copy the 2 tokens of InfluxDB into files: the new `compose.yaml` gives them to the containers as files.
2. Correct 2 panels of a dashboard, which Grafana 13.3.2 refuses as they are.
3. Prepare the way back: keep the old image of the collector, download the 2 old versions, make an archive.
4. Rehearse on the test instance, a copy of production on the same server: the way back first, then the upgrade.
5. Make a last archive, then upgrade. This is the only step that replaces the containers of production.
6. Check production. The result decides: the upgrade is done, or you go back.
7. Optional: turn on the upload of the archives to Google Drive.
8. Clean up. After this step there is no way back to the old versions.

## The risk, and the way back

**The conversion of the data cannot be undone by starting the old versions again.**

- InfluxDB: "Attempting to start an older influxd binary with a BoltDB or SQLite file that has been migrated to a newer schema
  will result in a startup error" ([InfluxDB documentation](https://docs.influxdata.com/influxdb/v2/install/upgrade/downgrade/)).
  Seen on 2026-12-08: InfluxDB 2.7.10 restarts in a loop on volumes converted by 2.10.1, with the error
  `DB contains record of unknown migration "create authorizationhashedindexv1 bucket"`.
  InfluxDB has a command for this case, `influxd downgrade`. After this upgrade it "erases all stored tokens"
  ([InfluxDB documentation](https://docs.influxdata.com/influxdb/v2/admin/tokens/#token-hashing)). This procedure does not use it.
- Grafana: "If you downgrade to an earlier Grafana version after the migration, the older version reads the stale legacy tables
  and doesn't reflect changes made in unified storage. To roll back, restore from the database backup you took before upgrading"
  ([Grafana documentation](https://grafana.com/docs/grafana/latest/upgrade-guide/upgrade-v13/upgrade-v13.0/)).

**The way back is an archive made before the upgrade**, restored into the 2 old versions on empty volumes: see "Go back".
What changed in production after this archive is then lost. Step 5 makes this archive just before the upgrade.
An archive made after the upgrade is of no use for the way back: InfluxDB 2.7.10 refuses it, with the same error.

**Step 4 plays the way back, then the upgrade, on a copy of the data**, before production is touched.
It was done on 2026-12-08 on the test instance, with an archive of production of that day:

- The restore into InfluxDB 2.7.10 and Grafana 11.2.0 took 20 seconds.
- After the upgrade command, InfluxDB 2.10.1 answered after 2 seconds, and Grafana 13.3.2 after 21 seconds.
- Before and after the upgrade: 1 751 852 values up to 00:00 UTC, 10 dashboards, the 2 tokens accepted,
  and the collector recording.

It was not done on production itself, and not with the hardware.

## Before you start

```bash
# Display the versions that production runs. The answers hold "version": "v2.7.10" and "version": "11.2.0"
curl -s http://localhost:8086/health
curl -s http://localhost:3000/api/health
# Display the UID of your user: 1000
id -u
```

With other versions, stop: this procedure was written for these 2 versions.
With another UID, do step 1, then run `chmod 644 secrets/influx_token`: the collector runs with the UID 1000 and must read this file.

**Commit the files first.** The upgrade and both ways back need the files that this upgrade changed or added.
Git does not hold them yet: until they are committed, a `git restore`, a `git stash` or a `git checkout` can remove them.

```bash
# List the files that git does not hold yet: the changed ones (M) and the new ones (A, ??)
git status --short
# Put them all in the next commit. ".." is the root of the repository: 2 of the changed files are outside collector/
git add --all ..
# Commit them
git commit -m "Fixed versions of InfluxDB, Grafana and Python, backup container, test instance"
# List again: the command now prints nothing
git status --short
```

Until step 8, do not go back to an older commit.

Type all the commands on the server, in `collector/`. Steps 1 to 4 stop and replace no container of production.

## Step 1: create the folders `secrets/` and `backups/keep/`

The new `compose.yaml` gives the tokens to the containers as files of the folder `secrets/`.
The 2 tokens exist already: this step copies them into files.

```bash
# Create the folder of the secrets, and the folder of the archives that are never deleted
mkdir -p secrets backups/keep && chmod 700 secrets
# Copy the operator token into its file. The container of InfluxDB holds it in /etc/influxdb2/influx-configs
docker exec garden-reporter-influxdb sh -c \
    'sed -n "s/^ *token = \"\(.*\)\"/\1/p" /etc/influxdb2/influx-configs | head -1' \
    > secrets/influx_operator_token
# Copy the token of the collector into its file. It is the variable INFLUX_TOKEN of env_file
( . ./env_file && echo "$INFLUX_TOKEN" ) > secrets/influx_token
# Create the file of the Google sign-in, empty: no upload for now. Make the 3 files readable by you only
touch secrets/rclone.conf && chmod 600 secrets/*
# Display the size of the 3 files, then their total: 89, 89, 0 and 178.
# A token has 88 characters, followed by the end of the line
wc -c secrets/*
```

With other sizes, a token was not found: stop here. Nothing has changed in production.

## Step 2: correct 2 panels in Grafana

2 panels of the dashboard "Water Diagnostic" use the variable `w.windowPeriod`. The name that Grafana defines is `v.windowPeriod`.
Grafana 11.2.0 accepts both ([its code](https://github.com/grafana/grafana/blob/v11.2.0/pkg/tsdb/influxdb/flux/macros.go), line 25).
With Grafana 13.3.2, these 2 panels show the error `undefined identifier w`: seen on the test instance.

In Grafana, <http://192.168.1.66:3000>, open the dashboard "Water Diagnostic".
Edit the panel "Temperature": in its query, replace `w.windowPeriod` with `v.windowPeriod`.
Do the same in the panel "RSSI". Then save the dashboard.
The copy of this dashboard in the repository, `grafana-dashboards/Water Diagnostic.json`, already holds the correction.

Do it before step 3: the archive then holds the corrected dashboard.

## Step 3: prepare the way back

```bash
# Give a second name to the image of the running collector.
# The build of step 5 takes its first name, garden-collector
docker tag "$(docker inspect --format '{{.Image}}' garden-reporter-collector)" \
    garden-collector:before-upgrade
# Download the 2 old versions under their exact names. Step 4 and "Go back" use these 2 images
docker pull influxdb:2.7.10
docker pull grafana/grafana:11.2.0
# Build the image of the backup. This creates and replaces no container
docker compose build backup
# Make 1 archive of the data of production. This runs 1 more container, for the time of the backup
docker compose run --rm backup once
```

`docker tag` prints nothing. Each `docker pull` ends with the name of the image. The build ends with `Image garden-backup Built`.
The last command prints these 2 lines. The first one gives the name of the archive.

```
2026-12-08 18:38:15 created garden-2026-12-08_1838.tar.gz (4.4M)
2026-12-08 18:38:15 Google Drive: off (no [gdrive] section in secrets/rclone.conf)
```

An error `401 Unauthorized` means that `secrets/influx_operator_token` does not hold the operator token: stop here.
The only change in production so far is the dashboard of step 2.

```bash
# Move the archive to backups/keep/, where the backup never deletes it. Then list this folder: 1 archive
mv backups/<archive> backups/keep/
ls backups/keep/
```

## Step 4: rehearse on the test instance

The test instance is a second set of the containers on the same server, with its own volumes and a copy of the data.
[test/README.md](test/README.md) describes it. Read its section "How it is kept apart from production" before you type
the commands below: every command for the test instance starts with `./test/test.sh`, and the same arguments
typed after `docker compose` act on production.

The rehearsal needs what steps 1 and 3 created: the folder `secrets/`, and 1 archive in the folder `backups/keep/`.
If `ls secrets/ backups/keep/` answers `No such file or directory`, do steps 1 and 3 first.

The rehearsal plays, on the copy, the way back and then the upgrade. It has 5 points.

**Point 1: write the 2 old versions.** In `compose.yaml`, change 2 lines by hand:
`image: influxdb:2.10.1` becomes `image: influxdb:2.7.10`,
and `image: grafana/grafana:13.3.2` becomes `image: grafana/grafana:11.2.0`.

**Point 2: create the test instance in the 2 old versions, and load the archive of step 3 into it.**
"Go back" does the same restore on production.

```bash
# Delete what is left of a previous test instance. When there is none, the command prints nothing
./test/test.sh down -v
# Build the 2 images of the test instance
./test/test.sh build
# Start the InfluxDB of the test instance, alone
./test/test.sh up -d influxdb
# Load the archive of step 3 into the test instance. The command asks a question: type yes
./test/test.sh run --rm restore keep/<archive>
# Start Grafana, the collector and the backup container of the test instance
./test/test.sh up -d
# Display the version of the InfluxDB of the test instance, then the version of its Grafana.
# Grafana answers about 20 seconds after its start: if the second command prints nothing, type it again
curl -s http://localhost:18086/health
curl -s http://localhost:13000/api/health
```

In the restore command, replace `<archive>` with the name of the file that `ls backups/keep/` displays:
for the file `garden-2026-12-08_1838.tar.gz`, the command is `./test/test.sh run --rm restore keep/garden-2026-12-08_1838.tar.gz`.
The restore asks `Replace ALL current data of the test instance with <archive>? Type yes:`.
It ends with the line `Done: the test instance now holds the data of <archive>`, after about 20 seconds.
The 2 last answers hold `v2.7.10` and `11.2.0`: the test instance now runs what production runs, with the same data.

**Point 3: write the 2 new versions again.** In `compose.yaml`, put the 2 lines back:
`image: influxdb:2.10.1` and `image: grafana/grafana:13.3.2`.

**Point 4: upgrade the test instance.** Step 5 types the same command, with `docker compose`, on production.

```bash
# Replace the containers of the test instance that differ from the files. Their volumes stay
./test/test.sh up -d --build
# Display the 2 versions again. If the second command prints nothing, type it again 20 seconds later
curl -s http://localhost:18086/health
curl -s http://localhost:13000/api/health
```

The 2 answers now hold `v2.10.1` and `13.3.2`: the 2 new versions run on the data that the 2 old versions wrote.

**Point 5: check the result.** Do "Step 3: check the result" of [test/README.md](test/README.md): its 4 checks.
`Cant reach influx-db` can appear in the log of the collector for the seconds during which InfluxDB was replaced.
The log of the backup container shows a backup made under the old versions, so make 1 backup under the new ones:

```bash
# Make 1 backup of the test instance now
./test/test.sh run --rm backup once
```

It prints a line `created garden-<date>_<time>.tar.gz`, and no line with `ERROR`. It also prints a line
`deleted garden-<date>_<time>.tar.gz`: the archive that the backup container of the test instance made a few minutes earlier.

Keep the test instance: step 6 compares production with it, and step 8 deletes it.

If a check fails, or if point 2 or point 4 displays other versions, do not go on: production still runs the old versions.

The rehearsal does not show 3 things: the hardware, the old collector (the test instance runs the new one from the start),
and the upgrade command on the containers of production themselves, which step 5 displays before it runs it.

## Step 5: upgrade

Do this step in one go. If you stop in its middle, start it again at its first command when you come back:
the way back loses what production records after the archive that this step makes.

**Check the files, and note the state of production** to compare after the upgrade.

```bash
# Display the 5 lines "image:" of compose.yaml: influxdb:2.10.1, grafana/grafana:13.3.2, garden-collector,
# garden-backup, garden-backup
grep 'image:' compose.yaml
# Display the probes that the collector received in the last 20 minutes, and the reports
# of the water controller ("-- report !"). Write down the names of the probes.
# On 2026-12-08: potager sud, noisetier, potager nord, maison
docker compose logs --since 20m collector | grep -E 'awakening end after sec|report !'
```

With `influxdb:2.7.10` or `grafana/grafana:11.2.0` in the first list, the rehearsal stopped before its point 3:
go back to step 4 and do its points 3 to 5.

In Grafana, <http://192.168.1.66:3000>, count the dashboards: 10 on 2026-12-08.

**Make the archive of the way back**, just before the upgrade.

```bash
# Make 1 archive of the data of production, then move it to backups/keep/.
# The line "created garden-<date>_<time>.tar.gz" gives its name
docker compose run --rm backup once
mv backups/<archive> backups/keep/
# List backups/keep/: the archive of step 3 and this one.
# If this one is missing, the move failed: do it again
ls backups/keep/
```

**Count the values that InfluxDB holds.**

```bash
# Count all the values up to last midnight (00:00 UTC of today). Write down the number of the column _value
docker compose run --rm backup influx query --org potager-org \
    'from(bucket:"potager-bucket") |> range(start: 0, stop: today()) |> group() |> count()'
```

**Display what the upgrade will do.**

```bash
# This command changes nothing: it prints the lines of the real command and stops there.
# grep keeps the lines that say which containers Compose replaces or creates
docker compose --progress plain --dry-run up -d --build 2>&1 | grep -E 'Recreate *$|Creating *$'
```

It prints these 4 lines, in any order, and no other line:

```
 Container garden-reporter-influxdb Recreate
 Container garden-reporter-grafana Recreate
 Container garden-reporter-collector Recreate
 Container garden-reporter-backup Creating
```

`Recreate` means that Compose replaces the container and keeps its volumes. `Creating` means a new container.
With other lines, stop here. A line `Volume ... Creating` or `Network ... Creating` means that Compose does not find
the volumes or the network of production: InfluxDB and Grafana would start on new, empty volumes.

**Upgrade.**

```bash
# Build the 2 images, replace the 3 containers with the new versions, create the backup container
docker compose up -d --build
```

At its end, Compose shows the 4 containers with the word `Started`.
InfluxDB, Grafana and the collector are stopped while Compose replaces them, for less than 1 minute.

The command builds the 2 images before it touches a container. If it stops on an error during a build,
production still runs the old versions: correct the cause, then start this step again.
If it stops later, after a line `Container ... Recreate`, some containers are replaced and the others are not.
Type the command again: it replaces the containers that still differ from the files.
If it stops again, go to step 6: its checks tell which way back applies.

## Step 6: check production

Wait 1 minute after the upgrade command. On the test instance, InfluxDB 2.10.1 answered after 2 seconds
and Grafana 13.3.2 after 21 seconds. A `curl` command that prints nothing means that the server does not answer yet:
type it again 1 minute later.

```bash
# List the containers: 4 lines, each with the status "Up"
docker compose ps
# Display the versions: the first answer holds "version":"v2.10.1", the second "version": "13.3.2"
curl -s http://localhost:8086/health
curl -s http://localhost:3000/api/health
# Count the values up to last midnight again: the same number as at step 5,
# or a larger one if midnight UTC has passed between the 2 counts
docker compose run --rm backup influx query --org potager-org \
    'from(bucket:"potager-bucket") |> range(start: 0, stop: today()) |> group() |> count()'
# Show the log of the backup: a line "created garden-<date>_<time>.tar.gz", and no line with "ERROR"
docker compose logs backup
```

In Grafana, <http://192.168.1.66:3000>: the same number of dashboards as at step 5, and they look as they did
on the test instance at step 4. The count stops at midnight, so the curves are the check for the values of today:
they show no gap before the minute of the upgrade.

Wait 20 minutes: each probe sends once every 15 minutes. Then:

```bash
# Display the probes that the collector received in the last 20 minutes: the same names as at step 5
docker compose logs --since 20m collector | grep -E 'awakening end after sec|report !'
# Search the whole log of the collector for the 2 texts that show a problem
docker compose logs collector | grep -E 'Traceback|Cant reach'
# Count the values that InfluxDB received in the last 20 minutes, with 1 line per kind of measurement:
# "jardin-pa-bakken" is the values of the probes, "water-web-control" the values of the water controller
docker compose run --rm backup influx query --org potager-org \
    'from(bucket:"potager-bucket") |> range(start: -20m)
     |> group(columns: ["_measurement"]) |> count() |> group()'
```

The last command prints 2 lines, each with its number in the column `_value`.
A kind of measurement that received nothing has no line.

A line `Cant reach influx-db` in the first seconds after the upgrade is normal: InfluxDB was starting.
A probe that is missing can have missed 1 radio exchange: look again 15 minutes later.
If it is still missing while the others are received, do not go back for it:
the collector receives all the probes through the same radio module, with the same code.

What to do with the result. "Back to the old collector only" loses nothing.
"Back to InfluxDB 2.7.10 and Grafana 11.2.0" loses what production recorded after the archive of step 5: decide it early.

- **Every check is good**: the upgrade is done. OPERATIONS.md now describes production.
- **InfluxDB or Grafana does not work**: 5 minutes after the upgrade command, its container is not `Up`,
  or its version does not answer or is still the old one. Or the count is smaller than at step 5, dashboards are missing,
  or a curve shows a gap before the minute of the upgrade.
  "Go back", "Back to InfluxDB 2.7.10 and Grafana 11.2.0".
- **InfluxDB and Grafana pass their checks, and the collector does not record the probes**: its container is not `Up`,
  its log shows `Traceback`, or `Cant reach influx-db` again and again, or no line `awakening end after sec`,
  or the last count has no line `jardin-pa-bakken`. "Go back", "Back to the old collector only".
- **Panels show an error or no curve, and the checks above are good**: do not go back at once.
  Nothing is lost: the collector records, and InfluxDB holds the values.
  Open the same dashboard on the test instance of step 4, <http://192.168.1.66:13000>.
  If the panel fails there too, its query does not suit Grafana 13.3.2: correct it, as in step 2.
  If it works there, the cause is specific to production and this file does not cover it:
  the way back to the 2 old versions stays open until step 8.
- **Only the backup has a problem**: its container is not `Up`, or its log shows `ERROR`. Do not go back.
  Correct what the lines of its log name, then type `docker compose restart backup`
  ("How it works", in "Backup" of OPERATIONS.md).

## Step 7: turn on the upload to Google Drive

This step is optional, and you can do it later. Follow [GOOGLE-DRIVE.md](GOOGLE-DRIVE.md).

## Step 8: clean up

Do this step when you are sure that you keep the new versions. After it, "Go back" is no longer possible.

1. Delete the test instance, if it still exists: step 4 of "Run the test instance" in [test/README.md](test/README.md).
2. Write down the values `USERNAME` and `PASSWORD` of `env_file`: they are the login of the administration page of InfluxDB.
   Then delete `env_file`: nothing reads it any more.
3. Delete the old images:
   ```bash
   # Delete the old image of the collector, and the 2 old versions under their 2 names
   docker rmi garden-collector:before-upgrade influxdb:2.7.10 influxdb:2 \
       grafana/grafana:11.2.0 grafana/grafana:latest
   ```
4. Keep or delete the archives of `backups/keep/`: the backup never deletes them.
5. Keep or delete `backup_influxdb/`, the folder of the old manual backups of InfluxDB. It holds tokens in clear text.
6. Delete this file (`rm UPGRADE.md`) and the note "Before the first use" at the top of OPERATIONS.md
   and of test/README.md, then commit.

## Go back

Both ways back need `secrets/`, `backups/` and the new `compose.yaml`: do not go back to an older commit.

### Back to the old collector only

Use this when InfluxDB and Grafana work in the new versions, and the new collector does not record.
In `compose.yaml`, service `collector`, make 3 changes:

- Replace `image: garden-collector` with `image: garden-collector:before-upgrade`.
- Delete the 2 lines `build:` and `context: .`. With them, a later build would give the name of the old image to a new image.
- Add the line `env_file: ./env_file`. The old collector reads its token in the variable `INFLUX_TOKEN` of this file.

```bash
# Replace the container of the collector with a container of the old image. The others keep running
docker compose up -d collector
```

Compose shows `Started` for the collector. Then check the collector as in step 6.
Tried on 2026-12-08 on the test instance: the old collector wrote to InfluxDB 2.10.1.

Production then runs the new InfluxDB, the new Grafana and the backup, with the old collector on Python 3.10.
In step 8, skip points 2 and 3 as long as the old collector runs: it needs `env_file` and its image.

To try the new collector again, undo the 3 changes, then type `docker compose up -d --build collector`
and check the collector as in step 6.

### Back to InfluxDB 2.7.10 and Grafana 11.2.0

Use this when InfluxDB or Grafana does not work in the new version.
What changed in production after the archive of step 5 is lost: the measurements, the changes made in Grafana,
and a change of the watering schedule.

**First, check the archive.** In the commands, `<archive>` is the archive of step 5: the newest of `backups/keep/`.

```bash
# Check the archive: the command reads it to its end, then prints "archive readable"
tar -tzf backups/keep/<archive> > /dev/null && echo "archive readable"
```

With an error in place of `archive readable`, check the archive of step 3 in the same way, and use it as `<archive>`.
If neither is readable, stop here and stay with the new versions. Change nothing in `compose.yaml`:
the rest of this section deletes the data of the new versions.

**Then write the 2 old versions.** In `compose.yaml`, change 2 lines by hand:
`image: influxdb:2.10.1` becomes `image: influxdb:2.7.10`,
and `image: grafana/grafana:13.3.2` becomes `image: grafana/grafana:11.2.0`. Change nothing else,
also not `backup-service/Dockerfile`: the collector and the backup stay in their new versions.
Both work with InfluxDB 2.7.10: the new backup made the archives of steps 3 and 5 from it,
and the new collector wrote to it on the test instance on 2026-12-08.

**Then replace the data.**

```bash
# Remove the 4 containers and the network. The volumes stay
docker compose down
# Delete the 3 volumes of InfluxDB and Grafana, which hold the converted data.
# The volume garden-collector stays: the restore writes the 2 configuration files of the archive into it
docker volume rm collector_garden-reporter-influx-data collector_garden-reporter-influx-config \
    collector_garden-reporter-grafana
# Start InfluxDB 2.7.10 alone, on empty volumes
docker compose up -d influxdb
# Restore the archive. The command asks: Replace ALL current data of production with <archive>? Type yes:
docker compose run --rm restore keep/<archive>
# Start Grafana 11.2.0, the collector and the backup
docker compose up -d
```

The restore ends with the line `Done: production now holds the data of <archive>`. On 2026-12-08 it took 20 seconds.
If it stops on an error, type the restore command again. If it stops again, type it with the archive of step 3:
a restore replaces everything, so the volumes need not be emptied again.
"The restore command" in [OPERATIONS.md](OPERATIONS.md) explains each error.
If no archive can be restored into the 2 old versions, write the 2 new versions in `compose.yaml` again
and type the last block again, from `docker compose down`: it then restores the archive into the 2 new versions,
which worked on the test instance on 2026-12-08.

Then check production as in step 6. The 2 versions are then `v2.7.10` and `11.2.0`.

Production then runs the 2 old versions, with the new collector and the new backup.
`backups/` can hold archives made between the upgrade and the way back: their names give the date and the time.
InfluxDB 2.7.10 refuses them, so delete them. The backup that just started has already deleted the one of today.
To try the upgrade again later, write the 2 new versions in `compose.yaml` again and do steps 5 and 6 again.
The display of step 5 then shows `Recreate` for InfluxDB and Grafana only.
