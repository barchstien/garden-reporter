# Zigbee2MQTT and Mosquitto

This document describes 2 of the 6 containers of production, and how to operate them: Zigbee2MQTT, which controls
the 2 heat pumps of the house, and Mosquitto, which Zigbee2MQTT needs. [OPERATIONS.md](OPERATIONS.md) describes
production as a whole: the server `potager` (192.168.1.66), the 4 other containers, and what the 6 have in common.

## Purpose

Zigbee is a radio protocol for home devices that use little power. Each of the 2 heat pumps of the house has a Zigbee module,
the Atlantic Group `GW003-AS-IN-TE-FC` ([its page](https://www.zigbee2mqtt.io/devices/GW003-AS-IN-TE-FC.html)).
A Zigbee network has 1 coordinator: the radio that creates the network. Pairing a device makes it join the network:
the device receives the network key, which encrypts the radio traffic. Here the coordinator is a network device at 192.168.1.70.

Zigbee2MQTT talks to the heat pumps through the coordinator. Its web page, which Zigbee2MQTT calls the frontend,
shows each heat pump with its state, and changes its settings.

MQTT is a protocol for messages between programs: a program publishes a message to a server, the broker,
and the broker passes it on to the programs that subscribed to it. Mosquitto is an MQTT broker.
Zigbee2MQTT publishes the state of the heat pumps to Mosquitto, and takes commands for them from it.
No other service of `compose.yaml` uses Mosquitto: it runs because "Zigbee2MQTT requires a MQTT-Server connection to operate"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/configuration/mqtt.html)).

## Approach

These 2 containers follow the rules of production ("Approach" in OPERATIONS.md): `compose.yaml` defines them and fixes
their versions, and their data is outside the containers. 2 more rules are specific to them.

1. **The folder `zigbee2mqtt-data/` holds all that Zigbee2MQTT knows**: its settings, the Zigbee network key
   and the paired heat pumps. With it, Zigbee2MQTT finds the heat pumps again at each start, also on another server.
   Without it, the heat pumps must be paired again. The archives of the backup do not hold this folder ("Limits").
2. **A change runs first on the real heat pumps**: the test instance does not have these 2 containers
   ([test/README.md](test/README.md), "Purpose"). So each start of Zigbee2MQTT is followed by a check
   ("Check that Zigbee2MQTT works"), and a new version starts with a copy of `zigbee2mqtt-data/`: the copy is the way back.

## Architecture

```
  2 heat pumps (Zigbee devices)
          |   Zigbee radio
  Zigbee coordinator, 192.168.1.70, port 6638
          |   TCP, over the home network
  server potager, 192.168.1.66
    ZIGBEE2MQTT  ------ MQTT, mosquitto:1883 ------>  MOSQUITTO
    web page: port 8080                               web page: port 9883
                                                      MQTT over WebSocket: port 9001
```

**The ports.**

```
service        container                      port    what answers on it                    address
zigbee2mqtt    garden-reporter-zigbee2mqtt    8080    the web page of Zigbee2MQTT           http://192.168.1.66:8080
mosquitto      garden-reporter-mosquitto      1883    MQTT                                  mqtt://mosquitto:1883
                                              9001    MQTT over WebSocket                   ws://192.168.1.66:9001
                                              9883    the web page of Mosquitto: the        http://192.168.1.66:9883
                                                      statistics of the broker
```

`compose.yaml` publishes ports 8080, 9001 and 9883 on the server. It does not publish port 1883:
only the containers of the network `collector_default` reach it, under the name `mosquitto`.
MQTT over WebSocket is the form of MQTT that a web page in a browser can use.
None of the 4 ports asks for a login: see "Limits".

**The files**, in `collector/`.

```
mosquitto/mosquitto.conf     the configuration of Mosquitto: its 3 ports. In git
zigbee2mqtt-data/            the data folder of Zigbee2MQTT, /app/data in its container. Not in git
  configuration.yaml         its settings: the address of the coordinator (serial.port: tcp://192.168.1.70:6638),
                             the address of Mosquitto (mqtt.server), the network key, the names of the heat pumps
  database.db                the paired devices
  coordinator_backup.json    a copy of the network settings of the coordinator, with the network key
  state.json                 the last state of each heat pump
  log/                       the log files of Zigbee2MQTT, 1 folder per start
```

## Check that Zigbee2MQTT works

Do this check right after each start of Zigbee2MQTT. Type the commands of this document on the server, in `collector/`.

```bash
# Show what Zigbee2MQTT printed in the last 2 minutes, and follow it. Ctrl-C stops the display, not Zigbee2MQTT
docker compose logs -f --since 2m zigbee2mqtt
```

When Zigbee2MQTT works, its log shows, within a few seconds of the start and among other lines, 5 lines that end with these texts:

```
z2m: zigbee-herdsman started (resumed)
z2m: Currently 2 devices are joined.
z2m: Connected to MQTT server
z2m: Started frontend on port 8080
z2m: Zigbee2MQTT started!
```

- `zigbee-herdsman` is the part of Zigbee2MQTT that talks to the coordinator. `(resumed)` means that it found
  on the coordinator the Zigbee network of `configuration.yaml`. After another word, such as `(reset)`, change the target
  temperature of each heat pump in the web page, check on the heat pump that it takes the new value, and set the old value back.
  A heat pump that does not take it must be paired again: "Pair the heat pumps again".
- Without `Zigbee2MQTT started!`, Docker starts Zigbee2MQTT again and again (`restart: always`).
  Stop it with `docker compose stop zigbee2mqtt`, and show its errors with `docker compose logs zigbee2mqtt | grep -i error`.
  When they name MQTT, read the log of Mosquitto too: `docker compose logs mosquitto`.

Then open <http://192.168.1.66:8080>: it lists `Living Room Heat Pump` and `Up The Stairs Heat Pump`.

## Stop, start, change the configuration

```bash
# Stop Zigbee2MQTT and Mosquitto. The 4 other containers of production keep running
docker compose stop zigbee2mqtt mosquitto
# Start them again. Then do "Check that Zigbee2MQTT works"
docker compose start mosquitto zigbee2mqtt
```

While Zigbee2MQTT is stopped, its web page is down and no command reaches the heat pumps.

**The configuration of Zigbee2MQTT** is `zigbee2mqtt-data/configuration.yaml`.
Zigbee2MQTT reads it when it starts, and writes into it while it runs:
"Zigbee2MQTT must be stopped before manually editing `configuration.yaml`, otherwise the changes will get overwritten"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/configuration/)).
So stop it with `docker compose stop zigbee2mqtt`, edit the file, start it with `docker compose start zigbee2mqtt`,
and do "Check that Zigbee2MQTT works". Do not change the network key, `network_key`:
"Changing this key requires re-pairing all devices"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/installation/14_securing.html)).

**The configuration of Mosquitto** is `mosquitto/mosquitto.conf`. Mosquitto reads it when it starts.
After a change, type `docker compose restart mosquitto`.
Zigbee2MQTT then logs MQTT errors, and `Connected to MQTT server` when Mosquitto is back:
`docker compose logs --since 1m zigbee2mqtt` shows it.

## Change a version

The lines `image:` of `zigbee2mqtt` and `mosquitto` in `compose.yaml` fix the 2 versions.
For these 2 containers, this section takes the place of "Deploy a change" in OPERATIONS.md.

**Zigbee2MQTT.** Read the release notes of the new version first: <https://github.com/Koenkk/zigbee2mqtt/releases>.
A new version can change the files of `zigbee2mqtt-data/` when it starts, so copy the folder first.

```bash
# Stop Zigbee2MQTT, so that it does not write during the copy
docker compose stop zigbee2mqtt
# Copy the folder to zigbee2mqtt-data-<date>_<time>; the time is UTC. Git ignores the copy too
cp -r zigbee2mqtt-data zigbee2mqtt-data-$(date +%F_%H%M)
```

Change the line `image:` of `zigbee2mqtt` in `compose.yaml`. Then:

```bash
# Replace the container of Zigbee2MQTT with one of the new version.
# The command names the 2 services: it leaves the 4 other containers of production as they are
docker compose up -d mosquitto zigbee2mqtt
```

Do "Check that Zigbee2MQTT works". If the new version does not work, put the old line `image:` back, then:

```bash
# Stop the new version
docker compose stop zigbee2mqtt
# Keep the folder that the new version changed, under another name
mv zigbee2mqtt-data zigbee2mqtt-data-failed-$(date +%F_%H%M)
# Put the copy in its place. ls -d zigbee2mqtt-data-* lists the copies: their names give the date and the time
mv zigbee2mqtt-data-<date>_<time> zigbee2mqtt-data
# Start the old version on the copy. Then do "Check that Zigbee2MQTT works"
docker compose up -d mosquitto zigbee2mqtt
```

**Mosquitto** keeps no data: `mosquitto.conf` does not turn on `persistence`. Change the line `image:` of `mosquitto`
in `compose.yaml`, and type `docker compose up -d mosquitto zigbee2mqtt`. The log of Zigbee2MQTT then shows
`Connected to MQTT server` again, and <http://192.168.1.66:9883> answers. If not, put the old line back and type the same command.

**Another line of these 2 services in `compose.yaml`**, such as a port, is applied in the same way:
`docker compose up -d mosquitto zigbee2mqtt`, then "Check that Zigbee2MQTT works".

## Connect a new program to Mosquitto

The address that a new program uses depends on where it runs:

- **A new service of `compose.yaml`** joins the network `collector_default`, and uses `mqtt://mosquitto:1883`.
- **A new service of `compose.yaml` with `network_mode: host`**, like the collector, uses `ws://localhost:9001`:
  the name `mosquitto` exists only on the network `collector_default`, and port 1883 is not published.
- **A web page in a browser** uses `ws://192.168.1.66:9001`.

Give a new service `depends_on: [mosquitto]`, so that Compose starts Mosquitto first.
Then remove it from the test instance, as `mosquitto` is: add the line `<service>: !reset null` to `test/compose.test.yaml`.
Without this line, every command of `./test/test.sh` fails: `depends on undefined service "mosquitto": invalid compose project`.

## Start on a new server

"On a new server" in OPERATIONS.md rebuilds the 4 containers of the garden on a new server, then sends you here.
The repository and the archives do not hold `zigbee2mqtt-data/`: copy the folder from `collector/` on the old server
to `collector/` on the new one. With it, the heat pumps are not paired again: the documentation of Zigbee2MQTT lists
"Switching the system running Zigbee2MQTT" among what does not need it, and adds
"When doing this, make sure to copy over the contents of the `data` directory"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/faq/)).

```bash
# List the data folder. A complete copy shows configuration.yaml, coordinator_backup.json, database.db, state.json and log/
ls zigbee2mqtt-data/
```

If the folder, `configuration.yaml` or `database.db` is missing, stop here: `configuration.yaml` holds the Zigbee network
and its key, and `database.db` holds the paired heat pumps. Copy the folder again.
Without a copy that holds these 2 files, follow "Pair the heat pumps again".

```bash
# Create and start the 2 containers
docker compose up -d mosquitto zigbee2mqtt
```

Then do "Check that Zigbee2MQTT works".

## Pair the heat pumps again

A heat pump must be paired again when it lost the Zigbee network. There are 2 cases: 1 heat pump that does not take
a new value, after a word other than `(resumed)` in "Check that Zigbee2MQTT works"; and both heat pumps, when `zigbee2mqtt-data/` is lost.

**When `zigbee2mqtt-data/` is lost**, Zigbee2MQTT starts from an empty folder. Create it with `mkdir -m 700 zigbee2mqtt-data`,
and start the 2 containers with `docker compose up -d mosquitto zigbee2mqtt`:
"On first start, Zigbee2MQTT will start the onboarding on port 8080"
([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/installation/02_docker.html)).
On this page, <http://192.168.1.66:8080>, give the coordinator, `tcp://192.168.1.70:6638`, with its type, `ember`
(Zigbee2MQTT calls the coordinator the adapter), and the MQTT server, `mqtt://mosquitto:1883`.

**Then pair each heat pump that must be paired again**, as the
[Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/usage/pairing_devices.html) describes:

1. In the web page of Zigbee2MQTT, click the joining button, at the top right of the navigation bar:
   "Enabling joining via the frontend will open the network for 254 seconds."
2. Within these 254 seconds, put the Zigbee module of the heat pump in pairing mode, as the manual of the module says.
3. The log of Zigbee2MQTT shows `device has successfully been paired`, and the heat pump appears in the web page.
   Give it its name there: `Living Room Heat Pump` or `Up The Stairs Heat Pump`.

## Limits

- **No port asks for a login.** Every machine of the home network, and every machine connected to the VPN of the server
  (interface `wg0`), reaches the 3 published ports:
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
- **No copy of `zigbee2mqtt-data/` leaves the server.** The backup does not copy it, and the copies of "Change a version"
  are on the same disk. If the disk is lost, the heat pumps must be paired again.
