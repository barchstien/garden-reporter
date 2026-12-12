# mqtt-web-ui

The folder `collector/mqtt-web-ui/` holds a web page for phones, and the program that serves it. The page controls the 2 heat pumps
of the house, and a schedule changes their settings at set times. The program reaches the heat pumps through Mosquitto
and Zigbee2MQTT: [../ZIGBEE.md](../ZIGBEE.md) describes them, and defines Zigbee, coordinator, MQTT, topic and broker.

4 documents of this folder complete this one:

- [RULES.md](RULES.md) says what the page shows, how the program learns the values of a heat pump, and what it does
  with the schedule.
- [FAILURES.md](FAILURES.md) says what happens to the heating, the schedule and the page when the server, a heat pump
  or the network stops.
- [MESSAGES.md](MESSAGES.md) gives each message that the program exchanges with Zigbee2MQTT, for the person who changes the code.
- [test/README.md](test/README.md) describes the automated tests.

## Purpose

Each heat pump has a Zigbee module, and the web page of Zigbee2MQTT (<http://192.168.1.66:8080>) already shows both heat pumps
and changes their settings. That page is made to administer a Zigbee network: it is not made for a phone, it has no schedule,
and it does not offer the function `10°C HEAT` of the remote controls. The page of this folder is made for the people of the house.

## Words

Each of these words has 1 meaning in the documents of this folder.

- The **server** is the machine `potager` (192.168.1.66). Its **VPN** (interface `wg0`) lets a phone outside the house reach it.
- A **unit** is 1 heat pump with its Zigbee module. The house has 2: `Living Room Heat Pump` and `Up The Stairs Heat Pump`.
  Zigbee2MQTT knows a unit by this name, which a person can change, and by the **Zigbee address** of its module, which does not
  change: `0x54f283fffe01f3e3` for the Living Room unit.
- The **remote control** is the infrared remote control of a unit. It needs neither Zigbee nor the server.
- The **settings** of a unit are what a person chooses: the mode (off, heat, cool, dry, fan only); the fan speed (auto, quiet,
  low, medium, high); the air direction, which is the swing or 1 of the 4 positions of the louver; frost protection;
  and the target temperature. A remote control also sets the mode auto, which the page shows and does not offer.
  A unit keeps 2 targets, the heating target for the mode heat and the cooling target for the modes cool and dry.
  **The target** is the one of the present mode; the modes off, fan only and auto have none.
- **Frost protection** is the function `10°C HEAT` of the remote control, "communément appelé « hors gel »". Atlantic, the maker,
  gives its use: "en cas d’absence prolongée, de maintenir votre logement à une température de 10°C"
  ([Atlantic, 2021](https://www.atlantic.fr/aide/climatisation/tous-modeles-sauf-gainables/a-quoi-sert-la-touche-10-heat-de-ma-telecommande-filaire-ou-infrarouge-atlantic-fujitsu)).
- The **values** of a unit are its settings and the temperature that it measures. ../ZIGBEE.md calls them the state of a heat pump.
  The fan speed is 2 values for the service, the speed and the quiet speed, and the air direction is 2 values, the swing
  and the louver position.
- A **publication** of a unit is a message that Zigbee2MQTT publishes with the values of that unit. Each value has a name in it,
  its **property**: `system_mode` is the property of the mode.
- A **command** is a message that changes 1 setting of a unit. Its **confirmation** is a publication of the unit that comes
  after the command, and in which that setting holds the new value. A unit **takes** a command when it then holds the new value.
- A **request** is a message that asks a unit for 1 value, and a **reading** is a value that the unit gave, as an answer
  or by itself. A **round** is the series of requests that asks 1 unit for its values. A unit **refuses** a request
  when it answers the other requests and gives no value for that one.
- An **attribute** is a numbered value that a Zigbee device holds. An **attribute read** is a request that names an attribute
  by its number, and an **attribute write** is a command that does.
- The **service** is the program of this folder. It runs in 1 container, `garden-reporter-mqtt-web-ui`.
- The **page** is the web page that the service gives to the browsers. A page is **shown** while it is visible on a screen:
  only a shown page is connected to the service.
- The **schedule** of a unit is its list of **schedule entries**. An entry holds a time of day, days of the week,
  and what the unit gets at that time: a mode, a target, or both. The service **handles** an entry when the time of the entry
  has come: it runs a round of the unit, sends the commands of the entry, and writes the result in the history
  ("The schedule" in RULES.md).
- The **history** of a unit is the list of its last 50 lines: each change of a setting with its origin, each button press
  that the unit did not take, the result of each schedule entry, the times when the unit stopped answering and answered again,
  and the starts of the service.
- The service **marks** a unit that stayed without answer 2 times in a row ("A unit that does not answer" in RULES.md).
  The page then shows "No answer from this unit", and locks the buttons of the unit.

## Approach

1. **One program stands between the browsers and Mosquitto.** The page does not use MQTT. It talks to the service over HTTP,
   and the service is the only program of this folder that connects to Mosquitto. The schedule, the history and the detection
   of a unit that does not answer are then in one place, and they work when no page is shown.
2. **The unit holds its settings. The service shows them and does not enforce them.** Each unit regulates the temperature
   by itself, with the settings that it received last. The service sends a command when a person presses a button of the page,
   and when it handles a schedule entry. Between 2 entries, the remote control and the page change the unit freely,
   and the service leaves what they set. FAILURES.md says what goes on and what stops when the service stops.
3. **The page shows a new value as "sending…" until the unit confirms it.** After a button press, the page shows the new
   value at once, and the word "sending…" for the unit. The word goes at the confirmation of the command. When no confirmation
   comes, the service gives the command up after 15 seconds at most, and the page shows the previous value again.
4. **The service detects 3 failures, in this order, each by 1 signal.** Mosquitto is stopped: the connection of the service to it
   is closed. Zigbee2MQTT is stopped: the topic `zigbee2mqtt/bridge/state` does not hold `{"state":"online"}`. A unit does not answer:
   it stays without answer when the service asks it. During the first 2 failures the service sends nothing to the units,
   and marks no unit.
5. **The configuration files of Zigbee2MQTT and Mosquitto do not change**: `collector/zigbee2mqtt-data/configuration.yaml`
   and `collector/mosquitto/mosquitto.conf` stay as they are. The requests of the service have 2 effects on Zigbee2MQTT:
   more lines in its logs ("Open points" 5), and 4 more properties in its publications of each unit ("Limits").

## Architecture

```
  browsers: the phones and computers of the home network and of the VPN
          |   HTTP, port 8090
  server potager, 192.168.1.66
    MQTT-WEB-UI  --- MQTT, mosquitto:1883 --->  MOSQUITTO  <--- MQTT ---  ZIGBEE2MQTT
    (the service)                                                              |   TCP, over the home network
    its data: a Docker volume                                      Zigbee coordinator, 192.168.1.70
                                                                               |   Zigbee radio
                                                                          the 2 units
```

The service is 1 Python program with 3 parts, which run at the same time:

- **The first part is the connection to Mosquitto.** It receives what Zigbee2MQTT publishes, the list of the Zigbee devices
  and the publications of each unit, and it sends the requests and the commands of the second part.
- **The second part follows the units and runs their schedule.** A unit sends only 3 values by itself: the mode, the cooling
  target and the measured temperature. The service asks for the others: it runs 1 round of each unit, 8 requests at most,
  every 5 minutes, and every 60 seconds while a page is shown. A request changes no setting of the unit. Every 10 seconds
  this part compares the clock with the schedule entries of each unit, and handles each entry whose time has come.
  With 1 unit it does 1 action at a time: the commands of a button press, the schedule entries, or a round
  ("The service does 1 action at a time with a unit" in RULES.md).
- **The third part serves the page**, at <http://192.168.1.66:8090>. It gives the files of the page to the browsers, receives
  their button presses, and sends every change to all the shown pages. For this, each shown page keeps 1 HTTP connection open,
  on which the service writes 1 line per change (browsers call this server-sent events), and 1 line every 10 seconds:
  a page that receives nothing knows that the service is not there. The service builds each message for Zigbee2MQTT itself,
  from the name of a setting and a value, so a page makes it send only the commands that MESSAGES.md lists.
  <http://192.168.1.66:8090/api/state> gives what a page shows as JSON, for a person who looks for a fault.

When 1 of the 3 parts stops on an error, the program exits, and Docker starts it again: the container has `restart: always`.

**A page of another web site, open in a browser of the house, does not control the units.** The service answers 403
to a button press or to a change of the schedule whose `Origin` header does not name the address of the page itself.
It also answers 403 to every HTTP request under a name that is neither an IP address, nor a name without a dot, nor a name
of the variable `PAGE_HOSTS`: under another name, a page of another web site could reach the service through a browser
of the house, by making a name of its own point to the server. A program that is not a browser is not stopped
("Open points" 4).

**The data of the service** is the file `/data/mqtt-web-ui.json` and its previous version, in the Docker volume
`collector_garden-reporter-mqtt-web-ui` (`garden-reporter-mqtt-web-ui` in `compose.yaml`). "What is stored, and where"
in RULES.md gives its content.

## What the service shares with the rest of production, and what is its own

- **Its own.** The service has a container, an image, a volume and a port of its own: the container
  `garden-reporter-mqtt-web-ui`; the image `garden-mqtt-web-ui`, which Compose builds from this folder; the Docker volume
  `collector_garden-reporter-mqtt-web-ui`; and port 8090 of the server.
- **Shared.** `collector/compose.yaml` defines the service with the 6 other containers of production. The service is
  on the Docker network `collector_default` with the 5 containers that use it (the collector uses the network of the server),
  and it connects to Mosquitto only. Mosquitto and Zigbee2MQTT carry its messages to the 2 units. `compose.yaml` gives
  the service 256 MB of the memory of the server at most; it uses about 31 MB.
- **Not used.** The service reads no file of `collector/secrets/` and no folder of the server, and it sends nothing
  to the 4 containers of the garden: InfluxDB, Grafana, the collector and the backup. In its container it runs as the user
  `garden` (number 10001), which owns 1 folder, `/data`.

## Operate the service

Type the lines of this section on the server, in `collector/`. [../OPERATIONS.md](../OPERATIONS.md) gives the lines that act
on the 7 containers of production together.

**Check that the service works.** Do this check 1 minute after each start of the service.

```bash
# Show the container of the service. The column STATUS gives its state and the time since its last start
docker compose ps mqtt-web-ui
# Show what the service wrote in the last 2 minutes
docker compose logs --since 2m mqtt-web-ui
```

When the service works, the first line shows `Up` and a time that grows. The log holds 5 lines that end with the texts below,
then 1 line `unit <Zigbee address>: <name>` for each unit. Lines 3 and 4 can come in the other order. From the line `data file` on,
the log holds no line with `WARNING` or `ERROR`. A line with `is damaged or missing` or with `is not a data file of the service`
right above the line `data file` belongs to this start too. The other lines above it are those of the run before, when the same
container was stopped less than 2 minutes earlier. The page, <http://192.168.1.66:8090>, shows each unit with its values,
and none of its 4 alerts ("The page" in RULES.md).

```
INFO service: data file /data/mqtt-web-ui.json: read
INFO service: time zone Europe/Paris, Mosquitto mosquitto:1883, units all, page <12 characters>
INFO web: the page is served on port 8090
INFO hub: connected to Mosquitto
INFO hub: Zigbee2MQTT is online
```

What to do with another result:

- **`Restarting (2)` in the column STATUS.** The service does not understand a variable of `compose.yaml`, or the system
  does not let it read its data file: the last line of the log names the variable or the file ("The variables of the service").
  Docker starts the service again without end: between 2 starts, the column shows `Up` and a few seconds.
- **`Restarting (1)`.** A part of the program stopped on an error: the log holds `the task "<name>" stopped on an error`,
  then the error as Python prints it. The name is `Mosquitto`, `units` or `page`: the first, the second or the third part
  of "Architecture".
- **A line `Mosquitto (mosquitto:1883):` every 5 seconds.** The service does not reach Mosquitto: `docker compose ps mosquitto`
  gives its state. When a line `connected to Mosquitto` follows these lines, the service started before Mosquitto
  and reached it then: the service works.
- **No line `Zigbee2MQTT is online`**, and the page shows "Zigbee2MQTT is unreachable": do "Check that Zigbee2MQTT works"
  in ../ZIGBEE.md.
- **No line `unit`**, and the page shows "No heat pump is known yet.": Zigbee2MQTT lists no device that the service counts
  as a unit ("Which devices are units" in RULES.md). When `compose.yaml` sets the variable `UNITS`, compare its value
  with the Zigbee address that the web page of Zigbee2MQTT shows for the unit.
- **A line `is damaged or missing`**, and the line `data file` ends with `read from its previous version`. The service read
  the previous version of its data file: "What is stored, and where" in RULES.md says what that version lacks.
- **A line `is not a data file of the service`.** The service could not read the content of a file, and kept that file
  under a name that ends with `.damaged-<number>`. When the line `data file` ends with `not there yet`, neither file held
  a data file: the service started with no schedule and no history, and a person types the schedule entries again on the page
  ("What the service reads at its start" in RULES.md).
- **A line `<name> does not answer`**, and the page shows "No answer from this unit": see case 4 of FAILURES.md.
- **A line `schedule entries are more than <number> minutes late: dropped`.** Entries waited longer than the 2 hours
  of the variable `SCHEDULE_LATE_MINUTES`, for example because the service was stopped that long. The service works:
  the history of the unit holds them as "not applied: more than 2 h late" ("After 2 hours a waiting entry is dropped"
  in RULES.md).
- **A line `does not say whether frost protection is on`.** The schedule entries of that unit wait ("An entry waits while
  the service does not know whether frost protection is on" in RULES.md).
- **A line `is not confirmed`.** A command of a button press or of a schedule entry was not confirmed: the history
  of the unit tells whether the unit took it in the end ("A command and its confirmation" in MESSAGES.md).
- **A line `the connection to Mosquitto is lost`, or `a message was not sent to Mosquitto`.** Mosquitto stopped
  or restarted while the service ran (case 3 of FAILURES.md). The service works when a line `connected to Mosquitto` follows.
- **A line `the data file is not written`, `a change of the schedule was not written` or `is not kept as .bak`.**
  The system refused a write of the data file ("How the file is written" and "When a write to the disk fails" in RULES.md).

At another time than after a start, the second line can print nothing: the first line and the page are then the check.

**Deploy a change.** A change of `Dockerfile`, `requirements.txt`, `service/` or `page/`, or of the lines of `mqtt-web-ui`
in `compose.yaml`, is deployed with the 2 lines below, then with "Check that the service works". They take the place
of the 5 steps of "Deploy a change" in ../OPERATIONS.md, and a new version of Python or of a library ("Versions"
in ../OPERATIONS.md) is such a change.

```bash
# Run the automated tests on the changed files. About 4 minutes. The last line is "== every test passed"
./mqtt-web-ui/test/run.sh
# Build the image again and replace the container of the service. --no-deps keeps Compose from starting another container
docker compose up -d --build --no-deps mqtt-web-ui
```

With another last line, the run failed: do not type the second line. The tests do not read the lines of `mqtt-web-ui`
in `compose.yaml`: for a change of these lines, `docker compose --dry-run up -d --build --no-deps mqtt-web-ui` shows what
the second line will do, without doing it: its lines are those of a real run, with words such as `Built` and `Started`.
The second line builds the image first (`--build` means "Build images before starting containers",
[Docker documentation](https://docs.docker.com/reference/cli/docker/compose/up/)): when the build ends with an error,
the container of before keeps running.

While the container is replaced, a shown page loses its connection and connects again by itself. It shows
"No connection to the server" only when it received nothing for 25 seconds, or when a person presses a button meanwhile
(case 1 of FAILURES.md). The units keep their settings, and the volume keeps the schedule and the history. When the check
is good, commit the change and push it. To go back, put the files as they were (`git restore <file>` for a change
that is not committed, `git revert <commit>` for a committed one), and type the 2 lines again.

**Start on a new server.** "On a new server" in ../OPERATIONS.md builds the image of the service with the 2 other images,
and "Start on a new server" in ../ZIGBEE.md starts Mosquitto and Zigbee2MQTT. Then `docker compose up -d --no-deps mqtt-web-ui`
creates the volume and the container of the service, and starts it. Do "Check that the service works": the first line
of the log ends with `not there yet` in place of `read`. No archive holds the schedule ("Open points" 3): a person types
the schedule entries again on the page.

**Stop the service, or remove it.** While the service is stopped, the page does not open, no schedule entry is handled,
and the units go on as they were set (case 2 of FAILURES.md).

```bash
# Stop the service
docker compose stop mqtt-web-ui
# Start it again. A boot of the server starts it too (restart: always)
docker compose start mqtt-web-ui
```

To remove the service, type the first line below, then take the service out of the 6 files of `collector/` that name it,
`compose.yaml`, `test/compose.test.yaml` and 4 documents: `git revert <commit>` does it, with the commit that added the service
to them. While `compose.yaml` holds the service, the next `docker compose up -d` starts it again. The second and the third line
delete the volume and the image: type them when the schedule and the history are no longer needed.

```bash
# Stop the container of the service and remove it. Compose shows "Removed" for garden-reporter-mqtt-web-ui
docker compose rm --stop --force mqtt-web-ui
# Delete the volume, with the schedule and the history
docker volume rm collector_garden-reporter-mqtt-web-ui
# Delete the image
docker image rm garden-mqtt-web-ui
```

The 4 properties that Zigbee2MQTT keeps stay ("Limits").

## Automated tests

The script `test/run.sh` runs the automated tests of the service and of the page, in about 4 minutes: "Deploy a change" runs it
before each deployment. The script builds an image for the tests from this folder, and a program of the tests plays Zigbee2MQTT
and 2 units. The containers of the tests are on a Docker network that reaches neither the containers of production nor the server:
no test connects to the Mosquitto of production, and no message of a test reaches a unit. [test/README.md](test/README.md)
says what the tests check, how they are kept apart from production, what they share with it, and what they do not show.

## Limits

- **After a power cut of a unit, the service does not put its settings back.** It is not known with which settings a unit
  starts again: it may start in the mode off, or without frost protection. Case 4 of FAILURES.md gives the consequences,
  and "Open points" 1 the test.
- **A press on a remote control can undo what the page or the schedule set.** A remote control sends more than the setting
  of the pressed button: a press on `10°C HEAT` also sets the swing and the louver position that the remote control holds.
  Whether it also sends its mode and its target is not known ("Open points" 1).
- **A value on the page can be old, and nothing tells it.** When a unit refuses a request, the page keeps the last reading
  of that value and shows it as normal. A unit can refuse a request that it answers at other times: the Living Room unit
  did so for its louver position, and the reason is not known.
- **Zigbee2MQTT keeps 4 more properties**, `web_ui_frost`, `web_ui_swing`, `web_ui_louver` and `web_ui_quiet`,
  in its publications of each unit and in its file `state.json`, which the archives hold. Its own web page shows them.
  They stay when the service is removed.
- **A unit beeps at each command**, as it does at a press on its remote control: a schedule entry at night beeps too.
  A unit does not beep at a request.
- **A person checked at the unit what the buttons of the page do for the Living Room unit only.** No button of the page
  has been checked at the Up The Stairs unit.
- **The page does not show a louver position above 4.** The Up The Stairs unit gives 5 as its louver position,
  and Zigbee2MQTT and the page offer the positions 1 to 4. For another number, the page shows "–" as the air direction
  when the service has no earlier reading of the position, and that earlier reading otherwise. A press on 1 of the 4 positions
  sets that position.

4 more limits are decisions, and "Open points" describes them: the service warns nobody (point 2), no backup holds the schedule
(point 3), the page has no login (point 4), and the log of Zigbee2MQTT goes back less far (point 5).

## Open points

Points 2 to 5 are decisions of the owner of the server: each one starts with what the service does as it is written,
which stays when nothing is decided. Points 1 and 6 are tests and checks; point 1 can bring 1 more decision.

1. **3 tests on a unit are not done.** Each one needs a person at the unit:
   - The power test. Set the unit to the mode heat at 21 °C with the page, switch its circuit breaker off for 5 minutes,
     then on. The page, the log of the service and the log of Zigbee2MQTT tell with which settings the unit starts again,
     how long its Zigbee module takes to answer again, and after how many seconds Zigbee2MQTT gives up a request to a unit
     without power. Then do the same with frost protection on. If the unit loses frost protection, 1 decision follows:
     whether the service switches it on again when the unit answers again, as an exception to approach 2.
   - The remote-control test. Change a setting with the page, then press 1 button of the remote control: the page tells
     which settings the remote control put back.
   - The refusal test. Let the service run a round in each mode: the log of Zigbee2MQTT tells which requests the unit refuses.
2. **The service warns nobody.** It shows its alerts on the page only: a person who is away learns that a unit has no power
   only by opening the page. When the server is off, the page does not open, and the VPN does not work either, because the VPN
   ends on the server. The service does not compare the measured temperature with the target: a unit that answers
   and does not heat raises no alert. No warning is designed. The decision is whether a warning is wanted.
3. **No backup holds the schedule.** When the Docker volume is lost, a person types the schedule entries again.
   The decision is whether the backup holds the schedule. If it does, 2 changes follow, and they are tested on the test instance
   as a change of the backup: the lines of `backup` in `compose.yaml` mount the volume `garden-reporter-mqtt-web-ui`,
   and the scripts of `collector/backup-service/` copy the data file into each archive and put it back at a restore.
4. **The page has no login.** `compose.yaml` publishes port 8090 on every address of the server, IPv4 and IPv6, as it does
   for the 3 ports of Zigbee2MQTT and Mosquitto ("Limits" in ../ZIGBEE.md). Every machine of the home network and of the VPN
   controls the units, and a machine outside the house too, unless the router blocks the IPv6 connections that come from outside.

   1 check tells what a machine outside the house reaches. It can be done at any time, because `compose.yaml` publishes
   port 8080 in the same way. On the server, `ip -6 addr show scope global` prints the public IPv6 address of the server.
   On a phone on the mobile network, without the VPN, open `http://[<this address>]:8080`. If the web page of Zigbee2MQTT
   opens, a machine outside the house controls the units already, through ports 8080 and 9001, and port 8090 is 1 more way.

   The decision is whether the page gets a login, and whether `compose.yaml` publishes the 4 ports on the addresses
   of the home network and of the VPN only. A password on the page alone protects nothing while ports 8080 and 9001 are open.
5. **With the service, the log of Zigbee2MQTT that Docker keeps goes back about 3 weeks, in place of about 5 months**,
   and about 5 days when a page stays shown. "The log lines of Zigbee2MQTT" in MESSAGES.md gives the figures, and the maximum
   size of the 2 logs of Zigbee2MQTT, which keeps the disk from filling. The option `advanced.log_namespaced_levels`
   of Zigbee2MQTT silences these lines ("Set individual log levels for certain namespaces", in
   [settings.schema.json](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/util/settings.schema.json)).
   It is a change of `configuration.yaml`, against approach 5. The decision is whether to set this option.
6. **Whether the server starts by itself when the power comes back is not checked** (case 5 of FAILURES.md). This is an option
   of the BIOS of the server, an ASUS PN41: a person reads it once, on a screen plugged into the server. When the option
   is off, the server stays off after a power cut until a person presses its button.

## The variables of the service

`compose.yaml` sets `TZ` and `MQTT_URL` in the section `environment:` of the service. A variable that it does not set
has the value of the column "Without it". Only `TZ` is required.

| Variable | Meaning | Without it |
|---|---|---|
| `TZ` | The time zone of the schedule, `Europe/Paris` | The service does not start |
| `MQTT_URL` | The address of Mosquitto | `mqtt://mosquitto:1883` |
| `UNITS` | The Zigbee addresses of the units that the service follows, separated by spaces or commas. The service sends nothing to another unit, and the page does not show it | Every unit |
| `SCHEDULE_LATE_MINUTES` | How long a schedule entry that the service could not handle at its time waits, in minutes. From `0` to under `1`: 1 minute. A negative number: without limit; the service then looks back 400 days at most | `120` |
| `SCHEDULE_PAUSED_BY_FROST` | `yes`: the service sends no command of a schedule entry of a unit while its frost protection is on. `no`: an entry ends frost protection | `yes` |
| `PAGE_HOSTS` | The names with a dot under which browsers open the page, such as `potager.example.org`, separated by spaces or commas. The service answers under an IP address and under a name without a dot (`potager`) in every case, and answers 403 under every other name ("Architecture") | No such name |

Without `TZ`, or with a value that it does not understand in 1 of the first 5 variables, the service writes 1 line that names
the variable and exits with status 2. It does the same when the system does not let it read its data file ("What is stored,
and where" in RULES.md). Docker starts it again without end (`restart: always`): `docker compose ps` shows `Restarting (2)`
for it, and `docker compose logs mqtt-web-ui` shows the line.

1 more variable exists, for the automated tests: `TIME_SCALE` (test/README.md).

## The files of this folder

| Path | Content |
|---|---|
| `service/` | The program, in Python 3.14. `__main__.py` starts the 3 parts of the program and stops them. `hub.py` holds the rules of RULES.md: the rounds, the commands, the unit that does not answer, the handling of the schedule. Around it: `model.py` (the messages of MESSAGES.md), `schedule.py` (the times of the entries), `store.py` (the data file), `mqtt.py` (the connection to Mosquitto), `web.py` (HTTP), `config.py` (the variables and the delays) |
| `page/` | The page: HTML, CSS and JavaScript, without a library. `build.py` assembles `shell.html`, `core.js`, `parts/` and `themes/` into the 3 files of `page/built/`, which the service serves. The image builds them: `page/built/` is not in git |
| `test/` | The automated tests, and `run.sh`, which runs them |
| `Dockerfile`, `requirements.txt`, `requirements.in`, `.dockerignore`, `.gitignore` | The image of the service: `python:3.14.10-slim-trixie`, with 2 libraries, `aiohttp` 3.14.5 for HTTP and `aiomqtt` 2.5.1 for MQTT, and the 9 packages that they need. `requirements.txt` fixes the version and the hash of each; the first lines of `requirements.in` say how to change a version. `.dockerignore` gives only `requirements.txt`, `service/` and `page/` to the build, and `.gitignore` keeps `page/built/` out of git |
| `README.md`, `RULES.md`, `FAILURES.md`, `MESSAGES.md` | The documents: the top of this one says what each holds |
