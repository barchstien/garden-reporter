# Zigbee2MQTT and Mosquitto

This document describes 2 of the 7 containers of production, and how to operate them: Zigbee2MQTT, which controls
the 2 heat pumps of the house, and Mosquitto, which Zigbee2MQTT needs. [OPERATIONS.md](OPERATIONS.md) describes
production as a whole: the server `potager` (192.168.1.66), the 5 other containers, and what the 7 have in common.

## Purpose

Zigbee is a radio protocol for home devices that use little power. Each of the 2 heat pumps of the house has a Zigbee module,
the Atlantic Group `GW003-AS-IN-TE-FC` ([its page](https://www.zigbee2mqtt.io/devices/GW003-AS-IN-TE-FC.html)).
A Zigbee network has 1 coordinator: the radio that creates the network. Pairing a device makes it join the network:
the device receives the network key, which encrypts the radio traffic. Here the coordinator is a device on the home network,
at 192.168.1.70: it is not plugged into the server, and Zigbee2MQTT reaches it over TCP.

Zigbee2MQTT talks to the heat pumps through the coordinator. Its web page, which Zigbee2MQTT calls the frontend,
shows each heat pump with its state, and changes its settings.

MQTT is a protocol for messages between programs: a program publishes a message under a name, the topic, to a server,
the broker, and the broker passes the message on to the programs that subscribed to this topic. Mosquitto is an MQTT broker.
Zigbee2MQTT publishes the state of the heat pumps to Mosquitto, and takes commands for them from it:
"Zigbee2MQTT requires a MQTT-Server connection to operate"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/configuration/mqtt.html)).
1 other service of `compose.yaml` uses Mosquitto: `mqtt-web-ui`, which serves the web page for phones that controls the heat pumps.
It reads their state from Mosquitto, and publishes there the commands that Zigbee2MQTT takes
([mqtt-web-ui/README.md](mqtt-web-ui/README.md)).
Mosquitto keeps nothing on disk: `mosquitto/mosquitto.conf` does not turn on `persistence`.

## Approach

Rules 1 to 5 of production ("Approach" in OPERATIONS.md) hold for these 2 containers as for the 4 containers of the garden.
Rule 6, the test before a deployment, covers the 4 containers of the garden only. These 2 containers have 2 rules of their own.

1. **The folder `zigbee2mqtt-data/` holds all that Zigbee2MQTT knows**: its settings, the Zigbee network key
   and the paired heat pumps. With it, Zigbee2MQTT finds the heat pumps again at each start, also on another server.
   Without it, the heat pumps must be paired again. The backup copies it into each archive, without `log/`.
2. **A change of these 2 containers is not tested before it reaches the real heat pumps.** The test instance,
   a second set of the 4 containers of the garden, has neither Mosquitto nor Zigbee2MQTT ("Purpose" in [test/README.md](test/README.md)).
   2 measures take the place of the test: a check after each start of Zigbee2MQTT, and a copy of `zigbee2mqtt-data/`
   before a new version of Zigbee2MQTT. If the new version fails, the old version starts again on this copy.

## Architecture

```
  2 heat pumps (Zigbee devices)
          |   Zigbee radio
  Zigbee coordinator, 192.168.1.70, port 6638
          |   TCP, over the home network
  server potager, 192.168.1.66
    ZIGBEE2MQTT  ------ mqtt://mosquitto:1883 ------>  MOSQUITTO
    web page: http://192.168.1.66:8080                 web page, the statistics of the broker: http://192.168.1.66:9883
                                                       MQTT over WebSocket, for web pages: ws://192.168.1.66:9001
```

`compose.yaml` publishes ports 8080, 9883 and 9001 on the server, and not port 1883: "Connect a new program to Mosquitto"
gives the address for each kind of program. None of the 4 ports asks for a login: see "Limits".

**The files**, in `collector/`.

```
mosquitto/mosquitto.conf     the configuration of Mosquitto. In git
zigbee2mqtt-data/            the data folder of Zigbee2MQTT, /app/data in its container. Not in git
  configuration.yaml         its settings: the address of the coordinator (serial.port: tcp://192.168.1.70:6638),
                             the address of Mosquitto (mqtt.server), the network key, the names of the heat pumps
  database.db                the paired heat pumps
  coordinator_backup.json    a copy of the network settings of the coordinator, with the network key
  state.json                 the last state of each heat pump
  log/                       the log files of Zigbee2MQTT, 1 folder per start. Not in the archives
```

Type the commands of this document on the server, in `collector/`.

## Check that Zigbee2MQTT works

Do this check 10 seconds after each start of Zigbee2MQTT: on 2026-12-11 it printed its 5 lines 2 seconds after its start.

```bash
# Show the container of Zigbee2MQTT. The column STATUS gives its state and the time since its last start
docker compose ps zigbee2mqtt
# Show the lines that Zigbee2MQTT printed at each of its starts. The command ends by itself. The times are Europe/Paris time
docker compose logs zigbee2mqtt | grep -E 'zigbee-herdsman started|devices are joined|Connected to MQTT server|Started frontend on port|Zigbee2MQTT started!'
```

When Zigbee2MQTT works, the first command shows `Up` and a time that grows, for example `Up 2 minutes`.
The second command shows 5 lines for each start, and the last 5 carry the time of the last start. They end with these texts:

```
z2m: zigbee-herdsman started (resumed)
z2m: Currently 2 devices are joined.
z2m: Connected to MQTT server
z2m: Started frontend on port 8080
z2m: Zigbee2MQTT started!
```

Then open <http://192.168.1.66:8080>: it lists `Living Room Heat Pump` and `Up The Stairs Heat Pump`.

What to do with another result:

- **Another word than `(resumed)`**, such as `(reset)`. `zigbee-herdsman`, the part of Zigbee2MQTT that talks to the coordinator,
  did not find on the coordinator the Zigbee network of `configuration.yaml`. Do "The test of the heat pumps".
- **Another number than `2`**: `database.db` no longer holds both heat pumps. Pair the missing one again ("Pair the heat pumps again").
- **`Restarting` in the column STATUS**, or `Up` and a few seconds each time you type the first command: Zigbee2MQTT fails
  at each start, and Docker starts it again (`restart: always`). Stop it with `docker compose stop zigbee2mqtt`,
  and show its errors with `docker compose logs zigbee2mqtt | grep -i error`. When they name MQTT, read the log of Mosquitto too:
  `docker compose logs mosquitto`. When the cause is corrected, type `docker compose start zigbee2mqtt` and do this check again.

**The test of the heat pumps.** Do it after another word than `(resumed)`, and when a procedure of this document asks for it.
The 5 lines show that Zigbee2MQTT started and read its files, not that a heat pump answers.
In the web page of Zigbee2MQTT, change the target temperature of each heat pump, check at the heat pump itself
that it takes the new value, and set the old value back. A heat pump that does not take it must be paired again.

## Stop, start, change the configuration

```bash
# Stop Zigbee2MQTT and Mosquitto. The 5 other containers of production keep running
docker compose stop zigbee2mqtt mosquitto
# Start them again. Then do "Check that Zigbee2MQTT works"
docker compose start mosquitto zigbee2mqtt
```

While Zigbee2MQTT is stopped, its web page is down and no command reaches the heat pumps.
The page of `mqtt-web-ui` then shows "Zigbee2MQTT is unreachable", and its schedule waits
(case 3 in [mqtt-web-ui/FAILURES.md](mqtt-web-ui/FAILURES.md)).

**The configuration of Zigbee2MQTT** is `zigbee2mqtt-data/configuration.yaml`.
Zigbee2MQTT reads it when it starts, and writes into it while it runs:
"Zigbee2MQTT must be stopped before manually editing `configuration.yaml`, otherwise the changes will get overwritten"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/configuration/)).
So stop it with `docker compose stop zigbee2mqtt`, edit the file, start it with `docker compose start zigbee2mqtt`,
and do "Check that Zigbee2MQTT works". Do not change `network_key` or `pan_id`, the key and the identifier of the Zigbee network.
The documentation lists, among what requires to pair all the devices again:
"Changing the network key (`network_key`) or panID (`pan_id`) in `configuration.yaml`"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/faq/)).

**The configuration of Mosquitto** is `mosquitto/mosquitto.conf`. Mosquitto reads it when it starts.
After a change, type `docker compose restart mosquitto`, then `docker compose ps mosquitto`: the column STATUS shows `Up`.
With `Restarting`, Mosquitto refuses the file: `docker compose logs --tail 20 mosquitto` gives the error. Correct the file
and restart Mosquitto again. Zigbee2MQTT connects again by itself: `docker compose logs --since 1m zigbee2mqtt`
shows `Connected to MQTT server`. `mqtt-web-ui` does too: `docker compose logs --since 1m mqtt-web-ui`
shows `connected to Mosquitto`.

## Change a version

For these 2 containers, this section takes the place of "Deploy a change" in OPERATIONS.md.

**Zigbee2MQTT.** Read the release notes of the new version first: <https://github.com/Koenkk/zigbee2mqtt/releases>.
A new version can change the files of `zigbee2mqtt-data/` when it starts, so copy the folder first.

```bash
# Stop Zigbee2MQTT, so that it does not write during the copy
docker compose stop zigbee2mqtt
# Copy the folder to zigbee2mqtt-data-<date>_<time>; the time is UTC. Git ignores the copy too
cp -r zigbee2mqtt-data zigbee2mqtt-data-$(date +%F_%H%M)
```

`cp` prints nothing when it worked. If it prints an error, the copy is not complete:
start Zigbee2MQTT again with `docker compose start zigbee2mqtt`, and stop here.
Change the line `image:` of `zigbee2mqtt` in `compose.yaml`. Then:

```bash
# Replace the container of Zigbee2MQTT with one of the new version.
# The command names the 2 services: it leaves the 5 other containers of production as they are
docker compose up -d mosquitto zigbee2mqtt
```

If the command ends with an error, the new version did not start: put the old line `image:` back and type the command again.
Otherwise do "Check that Zigbee2MQTT works", with the test of the heat pumps. If one result is not the expected one, go back:
do not pair a heat pump again under the new version. Put the old line `image:` back, then:

```bash
# Stop the new version
docker compose stop zigbee2mqtt
# Keep the folder that the new version changed, under another name
mv zigbee2mqtt-data zigbee2mqtt-data-failed-$(date +%F_%H%M)
# Put the copy in its place: the folder without "failed" in its name. ls -d zigbee2mqtt-data-* lists them
mv zigbee2mqtt-data-<date>_<time> zigbee2mqtt-data
# Start the old version on the copy. Then do "Check that Zigbee2MQTT works"
docker compose up -d mosquitto zigbee2mqtt
# Restart the backup container: it still reads the folder that you renamed. It makes 1 backup
docker compose restart backup
```

Each copy holds the network key. Delete a copy when you no longer need it: `rm -r zigbee2mqtt-data-<date>_<time>`.
A folder `zigbee2mqtt-data-failed-<date>_<time>` holds files that belong to root: `sudo rm -r`.

**Mosquitto** has no data to copy. Change the line `image:` of `mosquitto` in `compose.yaml`, and type
`docker compose up -d mosquitto zigbee2mqtt`. Then `docker compose logs --since 1m zigbee2mqtt` shows `Connected to MQTT server`,
`docker compose logs --since 1m mqtt-web-ui` shows `connected to Mosquitto`, and <http://192.168.1.66:9883> answers.
If not, put the old line back and type the same command.

**Another line of these 2 services in `compose.yaml`**, such as a port, is applied with the same command.
A line of `zigbee2mqtt` replaces the container of Zigbee2MQTT: do "Check that Zigbee2MQTT works".
A line of `mosquitto` replaces the container of Mosquitto only: check as for a new version of Mosquitto.

## Connect a new program to Mosquitto

The address depends on where the program runs:

- **In a container of the network `collector_default`**: `mqtt://mosquitto:1883`. A new service of `compose.yaml` is on this network,
  unless it sets `network_mode`.
- **On the server, outside this network**: `ws://localhost:9001`. This is the case of a service with `network_mode: host`,
  like the collector: the name `mosquitto` exists only on the network `collector_default`, and port 1883 is not published.
- **On another machine**: `ws://192.168.1.66:9001`. This is the case of a web page in a browser.

Port 9001 carries MQTT over WebSocket, the form of MQTT that a web page in a browser can use. Zigbee2MQTT publishes the state of a heat pump under the topic `zigbee2mqtt/<name of the heat pump>`
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)).

A new service of `compose.yaml` needs 2 more lines:

1. In `compose.yaml`, `depends_on: [mosquitto]`, so that Compose starts Mosquitto before it.
2. In `test/compose.test.yaml`, under `services:`, the line `<service>: !reset null`, next to `mosquitto: !reset null`.
   `!reset null` removes from the test instance a service that `compose.yaml` defines.

With the first line and without the second, every command of `./test/test.sh`, the script of the test instance, fails:
`depends on undefined service "mosquitto": invalid compose project`. With neither line, no command fails:
the test instance starts a second copy of the service. If its address is `ws://localhost:9001` or `ws://192.168.1.66:9001`,
this copy connects to the Mosquitto of production.

The service `mqtt-web-ui` is connected in this way: it has the address `mqtt://mosquitto:1883` and these 2 lines.

## Put `zigbee2mqtt-data/` back from an archive

An archive holds the files of `zigbee2mqtt-data/` in its folder `zigbee2mqtt/` ("What an archive holds" in OPERATIONS.md).
A restore puts them back with the data of the garden ("Restore" in OPERATIONS.md). The commands below put them back alone:
use them when the folder is lost or damaged, and the data of the garden is good.
What changed in Zigbee2MQTT after the archive is lost: a pairing, a name, a setting.
Take an archive made after the last time that the heat pumps were paired on a new Zigbee network
("When `zigbee2mqtt-data/` is lost"): an older one holds another network, and both heat pumps would have to be paired again.
For an archive of `backups/keep/`, write `backups/keep/<archive>` in the 2 `tar` commands.

```bash
# List the folder zigbee2mqtt/ of the archive: configuration.yaml, coordinator_backup.json, database.db and state.json
tar -tzf backups/<archive> | grep /zigbee2mqtt/
```

If the command prints nothing, this archive holds no data of Zigbee2MQTT: stop here, nothing has changed, and take another archive.

```bash
# Stop Zigbee2MQTT. No command reaches the heat pumps until it starts again, 4 commands below
docker compose stop zigbee2mqtt
# Keep the folder in use under another name. When there is none, mv prints "No such file or directory": go on
mv zigbee2mqtt-data zigbee2mqtt-data-old-$(date +%F_%H%M)
# Create the empty data folder. -m 700: only your user opens it, as it holds the network key
mkdir -m 700 zigbee2mqtt-data
# Extract the files of Zigbee2MQTT from the archive into it
tar -xzf backups/<archive> -C zigbee2mqtt-data --strip-components=2 --wildcards '*/zigbee2mqtt/*'
# Start Zigbee2MQTT. On a new server, the command creates the 2 containers first
docker compose up -d mosquitto zigbee2mqtt
# Restart the backup container: it still reads the folder that you renamed. It makes 1 backup
docker compose restart backup
```

Then do "Check that Zigbee2MQTT works", with the test of the heat pumps. A folder `zigbee2mqtt-data-old-<date>_<time>`
holds the network key and files that belong to root: delete it with `sudo rm -r` when you no longer need it.

## Start on a new server

"On a new server" in OPERATIONS.md comes first: it rebuilds the 4 containers of the garden, and its restore writes
`zigbee2mqtt-data/` from the archive. With this folder, the heat pumps need no new pairing: the documentation of Zigbee2MQTT
lists "Switching the system running Zigbee2MQTT" among the changes that need none, and adds "When doing this, make sure
to copy over the contents of the `data` directory" ([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/faq/)).

1. Read the lines that the restore printed. With `Zigbee2MQTT data restored`, do steps 2 to 4.
   With `NOTE: this archive holds no Zigbee2MQTT data. zigbee2mqtt-data/ is unchanged`, do step 2. Then, in place of steps 3 and 4,
   do "Put `zigbee2mqtt-data/` back from an archive" with an archive that holds the folder `zigbee2mqtt/`.
   Without such an archive, follow "Pair the heat pumps again" in place of steps 3 and 4.
2. On the old server, if it still runs, remove the container of Zigbee2MQTT: 2 Zigbee2MQTT would use the same Zigbee coordinator.
   `docker compose rm --stop --force zigbee2mqtt` stops it and removes it, without asking. `zigbee2mqtt-data/` stays.
   A container that is only stopped starts again when the old server boots (`restart: always`).
   From this command to step 3, no command reaches the heat pumps.
3. On the new server, create and start the 2 containers: `docker compose up -d mosquitto zigbee2mqtt`.
4. Do "Check that Zigbee2MQTT works", with the test of the heat pumps.

## Pair the heat pumps again

A heat pump must be paired again when it is no longer on the Zigbee network of Zigbee2MQTT. There are 2 cases.

- "Check that Zigbee2MQTT works" told you to pair a heat pump again: go to "Pair a heat pump".
- `zigbee2mqtt-data/` is lost, and no archive holds it: do "When `zigbee2mqtt-data/` is lost", then "Pair a heat pump" for both heat pumps.
  With an archive that holds it, do "Put `zigbee2mqtt-data/` back from an archive": no heat pump is paired again.

**When `zigbee2mqtt-data/` is lost**, Zigbee2MQTT starts from an empty folder and asks for its settings again.

```bash
# Stop Zigbee2MQTT, if it runs
docker compose stop zigbee2mqtt
# Rename the folder zigbee2mqtt-data/ if there is one, also an empty one: on a new server, Docker created it, owned by root.
# When there is none, mv prints "No such file or directory": go on
mv zigbee2mqtt-data zigbee2mqtt-data-old-$(date +%F_%H%M)
# Create the empty data folder. -m 700: only your user opens it, as it will hold the network key
mkdir -m 700 zigbee2mqtt-data
# Start Zigbee2MQTT. On a new server, the command creates the 2 containers first
docker compose up -d mosquitto zigbee2mqtt
# Restart the backup container: it still reads the folder that you renamed. It makes 1 backup
docker compose restart backup
```

With an empty folder, <http://192.168.1.66:8080> shows a setup page in place of the list of the heat pumps.
Zigbee2MQTT calls it the onboarding: "On first start, Zigbee2MQTT will start the onboarding on port 8080"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/installation/02_docker.html)). Give it 3 values:

- the type of the coordinator, which this page calls the adapter: `ember`;
- the address of the coordinator: `tcp://192.168.1.70:6638`;
- the MQTT server: `mqtt://mosquitto:1883`.

**Pair a heat pump**, as the
[Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/usage/pairing_devices.html) describes:

1. In the web page of Zigbee2MQTT, click the joining button, at the top right of the navigation bar:
   "Enabling joining via the frontend will open the network for 254 seconds."
2. Within these 254 seconds, put the Zigbee module of the heat pump in pairing mode, as the manual of the module says.
3. `docker compose logs --since 5m zigbee2mqtt | grep 'successfully been paired'` shows 1 line, and the web page lists the heat pump.
   Give it its name there: `Living Room Heat Pump` or `Up The Stairs Heat Pump`.
   If the line does not come within the 254 seconds, do steps 1 and 2 again.

## Limits

- **No port asks for a login.** `compose.yaml` publishes 3 ports of these 2 containers on every address of the server, IPv4 and IPv6.
  Every machine of the home network, and every machine connected to the VPN of the server (interface `wg0`), reaches them.
  The server also has a public IPv6 address (`ip -6 addr show scope global`): a machine outside the house reaches them too,
  unless the router blocks the IPv6 connections that come from outside. The 3 ports:
  - Port 8080, the web page of Zigbee2MQTT. `configuration.yaml` does not set `frontend.auth_token`, the setting that adds
    a password ([frontend settings](https://www.zigbee2mqtt.io/guide/configuration/frontend.html)), and
    "Anyone who can reach the frontend has full control over Zigbee2MQTT, same as MQTT"
    ([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/installation/14_securing.html)).
  - Port 9001, MQTT over WebSocket. `mosquitto.conf` sets `allow_anonymous true`, a "Global boolean value that determines
    whether clients that connect without providing a username are allowed to connect"
    ([mosquitto.conf documentation](https://mosquitto.org/man/mosquitto-conf-5.html)).
    A program that connects there reads the state of the heat pumps and sends them commands.
  - Port 9883, the web page of Mosquitto. No password is possible: "Authentication is not currently possible"
    (same documentation, option `protocol`). The page only displays numbers.

  Port 8090, the page of `mqtt-web-ui`, is published in the same way, and controls the heat pumps without a login too
  ("Open points" in [mqtt-web-ui/README.md](mqtt-web-ui/README.md)).
- **An archive holds `zigbee2mqtt-data/` as it was at the last backup.** The backup runs once a day: if the disk is lost,
  a pairing, a name or a setting changed since the last backup is lost with it. After such a change,
  `docker compose run --rm backup once` makes an archive at once.
- **Each archive holds the network key in clear text**, on the server and, when the upload is on, on Google Drive
  ("What an archive holds" in OPERATIONS.md).
