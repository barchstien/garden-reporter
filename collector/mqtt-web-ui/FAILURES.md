# mqtt-web-ui: when something stops

This document completes [README.md](README.md) and [RULES.md](RULES.md), and uses their words. It says what happens to the heating,
to the settings of the units, to the schedule, to the page and to the history when a part of the architecture stops,
and what happens when that part works again.

The service, Mosquitto, Zigbee2MQTT and the coordinator are only the path that a command takes to reach a unit
(approach 2 of README.md). When one of them stops, the units go on as they were set, and their remote controls work.
What stops is the page and the schedule.

The table has 3 columns: the service is stopped or the server is off, 1 unit has no power, or both at the same time.
The 5 numbered cases after it give the mechanism, the return to normal, and the sources. The 2 hours of the schedule
are the value of the variable `SCHEDULE_LATE_MINUTES` ("After 2 hours a waiting entry is dropped" in RULES.md).

| | The service is stopped, or the server is off (case 2) | 1 unit has no power (case 4) | Both at the same time |
|---|---|---|---|
| **The heating** | Both units go on as they were set. The remote controls work | That unit does not heat. The other unit is not affected | A unit without power does not heat. A unit with power goes on as it was set |
| **The settings of the units** | The units keep them | It is not known whether the unit keeps them: it may start again in the mode off, or without frost protection ("Open points" 1 in README.md) | The same as for 1 unit without power |
| **The schedule** | The service handles no entry. When it is back, it handles the entries that it missed by less than 2 hours | The entries of that unit wait, 2 hours at most. The service handles the entries of the other unit | The service handles no entry. Afterwards it handles the entries of a unit that are less than 2 hours late, once the service runs and the unit answers |
| **The page** | A shown page shows the alert "No connection to the server", greys its values and locks its buttons (case 1 gives the delays). A new page does not open | The page shows the alert "No answer from this unit", with a "!" on the name of the unit, greys its values and locks its buttons ("A unit that does not answer" in RULES.md gives the delays) | The page behaves as in the first column. When the service is back before the unit, the page shows the unit without its values, then "No answer from this unit" after 30 seconds |
| **The history** | The service writes nothing during the stop: a change made with a remote control in that time is not in the history. At its start the service writes "The service started", then the entries that it missed by more than 2 hours, as "not applied" | The history gets "No answer from the unit", then "The unit answers again", then each setting that differs from before the cut, with the origin "elsewhere" | The history gets the lines of the first column, and "No answer from the unit" when the unit still does not answer after the start of the service |

A power cut of the whole house is case 5: the third column holds for the 2 units, and the coordinator and the router stop too.
In every case, only a person who looks at the page learns what happened: the service warns nobody ("Open points" 2 in README.md).

## The 5 cases

**1. A browser does not reach the server**: the phone left the Wi-Fi without the VPN, or the Wi-Fi is down.

- The service runs: the units and the schedule are not affected. When the router itself is down, Zigbee2MQTT also loses
  the coordinator, which it reaches over the home network: case 3 happens at the same time.
- A page that received nothing for 25 seconds shows the alert "No connection to the server", greys its values and locks
  its buttons, those of the schedule too. A page that was just opened or shown again, as on a phone that wakes up,
  shows the alert after 5 seconds without a line of the service. A page also shows the alert when a button press
  gets no answer, 10 seconds after the press at most. It then tries to connect again every 5 seconds. When the connection
  is back, the page receives all the values and unlocks.

**2. The service is stopped, or the server is off.**

- The page behaves as in case 1. When the server is off, a phone outside the house has no VPN either: the VPN ends on the server.
- Docker starts the container again after a crash of the service, and after a start of the server: with `restart: always`,
  Docker will "Always restart the container if it stops"
  ([Docker documentation](https://docs.docker.com/engine/containers/start-containers-automatically/)), and Docker starts
  with the server (`systemctl is-enabled docker` prints `enabled`). The service then reads its file, writes "The service started"
  in the history of each unit, connects to Mosquitto, and runs a round of each unit ("When the service starts" in RULES.md).
  It then handles the entries that it missed. When the service starts several times in a row, the history holds 1 line
  "The service started", with the time of the last start.

**3. Mosquitto or Zigbee2MQTT is stopped, or Zigbee2MQTT loses the coordinator (192.168.1.70).**

- The schedule entries wait. The page shows the alert "Zigbee2MQTT is unreachable", greys the values and locks the buttons
  of the units; a person can still edit the schedule. The service sends nothing and marks no unit (approach 4 of README.md),
  and the history gets no line for the stop. While Mosquitto is stopped, the service tries to connect again every 5 seconds.
- The service learns that Mosquitto is stopped from its own connection, which closes, and that Zigbee2MQTT is stopped
  from the topic `zigbee2mqtt/bridge/state`. Zigbee2MQTT publishes `offline` there "right before the bridge stops"
  ([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)).
  When Zigbee2MQTT is killed before it publishes `offline`, Mosquitto publishes `offline` in its place: Zigbee2MQTT left
  this message with Mosquitto when it connected (`will`, in [lib/mqtt.ts](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/mqtt.ts)).
  Mosquitto keeps nothing through a restart ("Purpose" in ../ZIGBEE.md): the topic and the list of the devices are empty
  until Zigbee2MQTT publishes them again ("Republish retained messages in case MQTT broker does not persist them",
  in `lib/mqtt.ts`). For the service, an empty topic is not `online`.
- Zigbee2MQTT stops when it loses the coordinator ("Adapter disconnected, stopping"), and when it does not reach it at its start
  ("Failed to start zigbee-herdsman", then "Exiting...", in
  [lib/controller.ts](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/controller.ts)). Docker starts it again each time,
  until the coordinator answers. How long Zigbee2MQTT takes to notice a coordinator that lost its power is not known:
  a test of it would stop the Zigbee network of the house, and no such test is among the tests of "Open points" 1 in README.md.
  Until Zigbee2MQTT notices, the page shows "No answer from this unit" for both units in place of "Zigbee2MQTT is unreachable",
  and the schedule entries wait all the same.
- When Zigbee2MQTT publishes `online` again, the service waits 15 seconds, then runs a round of each unit: the page unlocks,
  and the service handles the entries that wait ("When Zigbee2MQTT starts" in RULES.md).

**4. A unit has no power**, for example its circuit breaker tripped, **or its Zigbee module lost the network.**
The service does not tell these 2 causes apart, and the page shows "No answer from this unit" for both.

- Without power, the unit does not heat. With power and without Zigbee, it goes on as it was set, and its remote control works.
- When the power is back, the unit starts by itself: « Votre ensemble redémarre automatiquement après rétablissement
  de l’alimentation et reprend son fonctionnement normal. »
  ([Atlantic, 2023](https://www.atlantic.fr/aide/climatisation/que-se-passe-t-il-en-cas-de-coupure-de-courant-sur-ma-climatisation-murale-atlantic-fujitsu)),
  after « une temporisation automatique de quelques minutes (généralement 3 minutes) »
  ([Atlantic, 2025](https://www.atlantic.fr/aide/climatisation/tous-modeles-sauf-gainables/pourquoi-ma-pompe-a-chaleur-air-air-ne-demarre-t-elle-pas-immediatement-apres-sa-mise-sous-tension)).
  The service gets an answer at one of its next rounds, removes the mark, and handles the entries that wait.
  When "Check that Zigbee2MQTT works" of ../ZIGBEE.md shows that the module left the Zigbee network, "Pair the heat pumps again"
  of ../ZIGBEE.md brings it back. Its Zigbee address does not change, so the unit keeps its schedule.
- It is not known with which settings the unit starts again. Atlantic writes « reprend son fonctionnement normal »,
  and does not say whether the mode, the target and frost protection are those of before the cut. The power test
  of "Open points" 1 in README.md tells it. The service does not send the old settings again (approach 2 of README.md):
  the unit keeps the settings of its restart until the next schedule entry or the next button press, and the page shows them
  as current. When the service ran during the cut, the history gets each setting that differs from before the cut,
  with the origin "elsewhere". Until the test is done, assume 2 consequences:
  - A unit that starts again in the mode off does not heat until a schedule entry sets a mode, or until a person sets one
    with the page or with the remote control. In an empty house with the schedule off, nobody does, and the service warns nobody.
  - **A power cut can end frost protection.** The service then sends the commands of the schedule entries again,
    and the next entry heats the empty house to its target.

**5. The power of the whole house is cut.** Cases 2, 3 and 4 happen together. The order in which the server, the coordinator,
the units and the router come back is not known in advance, and the design does not depend on it, because each part tries again
by itself. Docker restarts Zigbee2MQTT until the coordinator answers. The service tries to connect to Mosquitto every 5 seconds
until Mosquitto answers, and it runs rounds until the units answer. 2 points are specific to this case:

- The server must start by itself when the power comes back. This is an option of its BIOS, and it is not checked
  ("Open points" 6 in README.md).
- The schedule needs the right time after the start. The server has a hardware clock (`/dev/rtc0`) and corrects it
  from the network: `timedatectl` prints `System clock synchronized: yes`.

## Other disturbances

| What happens | What the service and the page do |
|---|---|
| A person changes a unit with its remote control | The page shows the change at the next round, at most 60 seconds later on a shown page ("When a round runs" in RULES.md), and the history gets it with the origin "elsewhere". The unit keeps the change until the next schedule entry or the next button press (approach 2 of README.md) |
| A command is lost: the radio loses it, or the unit does not take it | The command is not confirmed. The page shows the previous value again, 15 seconds after the command at most, and the history says "not applied: no confirmation" ("A command and its confirmation" in MESSAGES.md). The service keeps no button press to send it later. The command of a schedule entry is sent 3 times at most, the first time included ("A command of an entry that is not confirmed is sent again" in RULES.md) |
| Mosquitto or Zigbee2MQTT stops while a command waits for its confirmation | The history says "not applied: no confirmation" at once. When the unit took the command all the same, the first round after the return of Zigbee2MQTT reads the new value, and the history gets it with the origin "elsewhere". A schedule entry waits (case 3) |
| The unit confirms a command and does not keep it | The next round reads another value, and the page shows the reading. For the target, the fan speed and the air direction, the history gets the reading with the origin "elsewhere". For the mode and for frost protection, a round follows the command at once: when this round reads another value, the history keeps the line of the command and gets no line "elsewhere" ("A confirmation is not always a reading" in MESSAGES.md) |
| A request is lost | Its value stays as it was until the next round. 1 lost request does not mark a unit: the mark needs 2 silences in a row ("A unit that does not answer" in RULES.md) |
| A person renames a unit in Zigbee2MQTT | The page shows the new name, the service runs a round of the unit, and the unit keeps its schedule and its history ("A schedule belongs to a Zigbee address" in RULES.md) |
| The disk of the server is full | The service rejects each change of the schedule, and keeps in its memory what it writes by itself ("When a write to the disk fails" in RULES.md) |
| Docker is restarted, for example by an update of its package: "By default, when the Docker daemon terminates, it shuts down running containers" ([Docker documentation](https://docs.docker.com/engine/daemon/live-restore/)) | Cases 2 and 3 happen together |

**A new version of Zigbee2MQTT renames a property, or no longer publishes the answer of an attribute read.**
The service no longer gets the value: the page keeps the last one and shows it as normal. After the next restart
of the service, the page shows the value as one that the service has not got ("The page" in RULES.md). 3 consequences follow:

- A command of a renamed property is not confirmed.
- When the renamed property is `system_mode`, and Zigbee2MQTT publishes nothing for a request of the old name,
  the first request of each round gets no answer, and the service marks the units.
- When the attribute read is concerned, the history reports the commands of frost protection, of the air direction
  and of the fan speed quiet as "not applied: no confirmation" although the unit takes them. After a restart of the service,
  the schedule entries of a unit in the mode heat then wait 2 hours, and are dropped ("An entry waits while the service
  does not know whether frost protection is on" in RULES.md).
