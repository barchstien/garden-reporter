# The automated tests of mqtt-web-ui

This document says what the tests of the folder `collector/mqtt-web-ui/` check, how to run them, and how they are kept apart
from production. It uses the words of [../README.md](../README.md).

## Purpose

The tests tell whether the service and the page follow the rules of [../RULES.md](../RULES.md) and of [../MESSAGES.md](../MESSAGES.md).
Run them after each change of `collector/mqtt-web-ui/`, before the change is deployed ("Deploy a change" in ../README.md):
the deployment builds the image of production, `garden-mqtt-web-ui`, from the same files.

These tests are not the test instance that `collector/test/README.md` describes. The test instance runs the 4 containers
of the garden a second time, it has no service `mqtt-web-ui`, and its script `collector/test/test.sh` does not run
the tests of `collector/mqtt-web-ui/`.

## Approach

1. **No test talks to Zigbee2MQTT or to a unit.** The program `fake.py` plays both. It answers the messages of the service
   by the rules that MESSAGES.md gives for Zigbee2MQTT 2.14.4, and its 2 units misbehave on demand: a unit loses its power,
   refuses a request, does not take a command, confirms a command and does not keep it, or changes a setting as a remote control
   does; the radio also loses a message on demand. The fake Zigbee2MQTT also stops, starts, and publishes a new list
   of the devices, in which a unit is added, renamed or removed.
2. **The tests of the rules run the code of `service/` alone**, without network and without Mosquitto. The tests
   of `test_logic.py` and of `test_schedule.py` run on a clock that jumps to the moment when the next wait of the service ends:
   the 15 seconds of a unit that does not answer and the 2 hours of a late schedule entry take no time.
3. **The other tests run the image of the service in a container**, with a Mosquitto and a browser, as production does.
   There the service runs with the variable `TIME_SCALE=0.1`: each delay of `service/config.py`, and the wait of a late
   schedule entry, lasts a tenth of its time. A unit that does not answer is marked after 3 seconds, in place of 30.

## Architecture

`run.sh` builds an image of the service from `collector/mqtt-web-ui/`, under the name `garden-mqtt-web-ui-test`,
then runs 116 tests in 3 stages.

1. **The rules of the service: 78 tests, 10 seconds.** `test_parts.py`, `test_logic.py` and `test_schedule.py` run in 1 container
   without network. They check the messages of MESSAGES.md, the rounds, the unit that does not answer, each button,
   the history, the schedule, the data file and the variables.
2. **The service in its container: 35 tests, about 3 minutes.** The script starts the 3 containers of the drawing. `test_live.py`
   sends HTTP requests to the service (11 tests). `test_page.py` opens the page in the browser, presses its buttons and reads
   what it shows (24 tests): the 3 themes and the 3 languages, the schedule editor, a unit without power, Zigbee2MQTT stopped,
   the server off, a network that freezes.
3. **Restarts: 3 tests, 15 seconds.** The script runs the class `Before` of `test_restart.py`, restarts the Mosquitto
   of the tests, runs the class `AfterMosquitto`, stops and starts the service, then runs the class `AfterService`.
   The service must connect again by itself, and find its schedule and its history. The script itself checks the stop:
   5 seconds at most, exit status 0, no `Traceback` in the log, and no warning for the connection to Mosquitto
   that the stop ends.

```
  Docker network mqtt-web-ui-test: no route to the containers of production, to the server, to the home network, to the Internet

  mqtt-web-ui-test-chrome                      mqtt-web-ui-test-service             mqtt-web-ui-test-mosquitto
  a Chromium browser without a screen          the image of the service      -----> the image of Mosquitto
        |   opens the page through             TIME_SCALE=0.1, port 8090            that collector/compose.yaml names
  the tests: a relay, HTTP requests    ----->                                               ^
        |                                                                                   |
        +------- fake.py publishes what Zigbee2MQTT and 2 units would publish --------------+
```

In the second and third stages, each run of tests has a container of its own, which uses the network connection of the browser
container: the tests reach the service and the Mosquitto, and they drive the browser through its debugging port. The browser
opens the page through a relay that runs with the tests: a test cuts the relay to play a server that is off, and freezes it
to play a phone that left the Wi-Fi.

## What is separate from production, and what is shared

- **The network.** The script creates the network `mqtt-web-ui-test` with 3 options: `--internal`, `--ipv6=false`
  and `-o com.docker.network.bridge.gateway_mode_ipv4=isolated`. With `--internal`, "Containers on an internal
  network may communicate between each other, but not with any other network"
  ([Docker documentation](https://docs.docker.com/reference/cli/docker/network/create/)). With the gateway mode `isolated`,
  "No address is assigned to the bridge" ([Docker documentation](https://docs.docker.com/engine/network/port-publishing/)):
  the server has no address on this network, so the containers reach no port of the server either. A container
  of a network created with `--internal` alone connects to a port of the server; with the gateway mode `isolated` it does not.
  This gateway mode is for IPv4 only, and `--ipv6=false` keeps IPv6 off on this network. The 3 containers publish no port.
- **The Mosquitto.** No test connects to `garden-reporter-mosquitto`, the Mosquitto of production: no message of a test reaches
  Zigbee2MQTT or a unit. The 2 fake units carry the names and the Zigbee addresses of the 2 real units, so on the Mosquitto
  of production a message of a test would be a command for a real unit. The tests are kept away from it in 2 ways:
  the network above, and the address that `run.sh` gives to the service and to the tests, `mqtt-web-ui-test-mosquitto`,
  a name that exists on that network only.
- **What a person gives to the script.** The script takes 1 argument and 4 variables ("Run the tests"). None of them names
  a container, a network or a broker: `run.sh` fixes these names in its variables `IMAGE`, `NET`, `BROKER`, `SERVICE`
  and `BROWSER`.
- **The data.** The service under test writes its data file into a Docker volume without a name, which the script removes.
- **Shared.** The Docker of the server runs the tests, with the processor, the memory and the disk of the server; the browser
  gets 1 GB at most. The script reads 1 line of `collector/compose.yaml`, the image of Mosquitto, and starts the Mosquitto
  of the tests from that image. It gives the folder `test/` to the containers that run the tests, which read it
  and do not write it. The build cache of Docker serves the image of the tests and the image of production.

This line shows the separation. Type it in a second terminal during the second stage; it changes nothing:

```sh
# List the containers of the tests with their network and their ports
docker ps --filter name=mqtt-web-ui-test --format '{{.Names}}   {{.Networks}}   {{.Ports}}'
```

It prints 3 lines. Each one names the network `mqtt-web-ui-test` and no other, and no line holds `0.0.0.0`,
which Docker writes for a published port.

## Run the tests

```sh
# In collector/mqtt-web-ui/. Takes about 4 minutes
./test/run.sh
```

When every test passed, the script printed 5 lines that start with `==`, and 5 times `OK`: after `Ran 78 tests`,
after `Ran 35 tests`, and 3 times after `Ran 1 test`. Its last line is `== every test passed`, and its exit status is 0.
The first stage also prints warnings and errors of the service, such as `is not a data file of the service`:
its tests cause them on purpose.

When a test fails, the script prints the name of the test with what it expected, and exits with status 1. In the second
and third stages it then prints `== a test failed. The log of the service:` and the last 80 lines of the log of the service
under test. The first stage has no service container, so no log. In the third stage, the script ends in the same way,
with the log and status 1, after a line that starts with 1 of 4 other texts: `== the service took more than 5 seconds to stop`,
`== the service did not stop with status 0`, `== the service wrote an error while it ran or stopped`,
or `== the service wrote a warning when it stopped`.

The script takes 1 argument and 4 variables:

| What a person types | What it changes |
|---|---|
| `./test/run.sh logic` | The script builds the image and runs the first stage only |
| `LIVE=test_page.Troubles ./test/run.sh` | The script builds the image, runs the first stage, then only the tests that `LIVE` names, in place of the second stage, and no third stage. `LIVE` takes a file, a class or 1 test of `test_live.py` and `test_page.py`, as `python -m unittest` names them |
| `SHOTS=/a/folder ./test/run.sh` | `test_page.py` saves 6 pictures of the page into that folder, where they replace the files of the same names. It is the only place outside Docker where the tests write |
| `FONTS=/a/folder ./test/run.sh` | The browser gets the fonts of that folder: it has few of its own |
| `LOG_LINES=200 ./test/run.sh` | After a failure, the script prints the last 200 lines of the log of the service, in place of 80 |

The runs of the first 2 lines of the table exit with status 0 when their tests passed, without the line
`== every test passed`. `SHOTS` and `FONTS` take the absolute path of a folder that exists: with another value,
the script says so and exits with status 2 before it starts a container.

The script ends early in 3 more cases. When `collector/compose.yaml` names no image `eclipse-mosquitto`, it says so
and exits with status 2. When Docker does not build the image, create the network or start 1 of the 3 containers,
the script ends with the error of Docker and a status that is not 0. When a person interrupts it, the status is 130
after Ctrl-C, 129 after the terminal closed, and 143 after `kill`.

The script removes its 3 containers, their volumes and its network when it ends: after a success, after a failure,
and when a person interrupts it with Ctrl-C or closes its terminal. Docker removes the containers that run the tests
when their tests end: 1 for the first stage, 1 for the second stage, and 3 for the third stage, one after the other.
To see that nothing is left:

```sh
# Each line prints its header line, and no line under it
docker ps -a --filter name=mqtt-web-ui-test
docker network ls --filter name=mqtt-web-ui-test
```

When the script was killed with `kill -9`, or when the server lost its power during a run, these 2 lines list what is left.
The next `./test/run.sh` removes it before it starts its own containers. The image `garden-mqtt-web-ui-test` stays
for the next run. When a run builds another image, after a change of `Dockerfile`, `requirements.txt`, `service/` or `page/`,
the script removes the image of the run before.

**What a run downloads.** The script builds the image of the service at each run. At each build, Docker asks Docker Hub
which image the name `python:3.14.10-slim-trixie` stands for. It takes that image and the 11 packages of `requirements.txt`
from its build cache, and downloads them from Docker Hub and PyPI when the cache does not hold them: at the first run
on a machine, and after a change of `Dockerfile` or `requirements.txt`. The Mosquitto and the browser start from 2 images
that the server holds, and that the script does not download (`--pull never`): the image of Mosquitto of `collector/compose.yaml`,
and the image of the browser, which the variable `BROWSER_IMAGE` of `run.sh` names. On a machine without them,
type `docker pull <image>` for each one first.

## Limits

- **The fake is not Zigbee2MQTT.** It follows the code of Zigbee2MQTT 2.14.4 and tests on the Living Room unit.
  A real unit can behave in another way: the Up The Stairs unit gives 5 as its louver position,
  a number that the fake never gives ("Limits" in ../README.md).
- **The browser is Chromium 124 on Linux.** No test runs Safari on an iPhone or Chrome on Android.
- **The tests start the service without `collector/compose.yaml`**: they do not show that the lines of `mqtt-web-ui`
  in that file are right.

## Reference

| File | Content |
|---|---|
| `run.sh` | Builds the image, starts and removes the containers, runs the 3 stages |
| `fake.py` | The fake Zigbee2MQTT and its 2 units |
| `rig.py` | For the first stage: the clock that jumps, and the code of the service wired to `fake.py` |
| `live.py` | For the 2 other stages: `fake.py` connected to the Mosquitto of the tests, the HTTP requests, the browser, and the relay between the browser and the service |
| `test_*.py` | The tests. The first lines of each file say what it checks |
