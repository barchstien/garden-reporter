# mqtt-web-ui: the exchange with Zigbee2MQTT

This document completes [RULES.md](RULES.md), and uses the words of [README.md](README.md). It gives the rules that the service
follows when it asks a unit for its values and when it sends a command, and each message of that exchange. It is written
for the person who changes the code of the service: README.md and RULES.md are enough to understand the design.

The rules are in `service/hub.py`, and the messages in `service/model.py`. They come from the code of the 3 packages that run
on the server, Zigbee2MQTT 2.14.4, zigbee-herdsman-converters 26.139.0 and zigbee-herdsman 11.3.0, and from tests
on the Living Room unit. `test/fake.py` plays Zigbee2MQTT and the units by the same rules, for the automated tests.

The topics belong to Zigbee2MQTT ([its documentation](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)).
`<name>` stands for the name of a unit, such as `Living Room Heat Pump`.

**1 connection to Mosquitto.** The service connects to Mosquitto under the client identifier `mqtt-web-ui`. Mosquitto keeps
1 connection per identifier:
"If the ClientId represents a Client already connected to the Server then the Server MUST disconnect the existing Client"
([MQTT 3.1.1, section 3.1.4](http://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html)). A second copy of the service
on the same Mosquitto therefore disconnects the first one, and each of the 2 then connects again every 5 seconds.

## The requests of a round

Zigbee2MQTT asks the Zigbee module of a unit to report 3 values only, the mode, the cooling target and the measured temperature
([atlantic.ts](https://github.com/Koenkk/zigbee-herdsman-converters/blob/v26.139.0/src/devices/atlantic.ts)): these are the 3 values
that a unit sends by itself ("The round" in RULES.md). A round asks for the values of the table below, in its order, 1 value
per request.

`hvacThermostat` and `hvacFanCtrl` are the names that Zigbee2MQTT gives to 2 groups of attributes, which Zigbee calls clusters,
and 4699 is the code of the maker of the Zigbee module. The names and the values of the properties `system_mode`, `fan_mode`
and of the 3 temperatures come from the description of the module in Zigbee2MQTT
([GW003-AS-IN-TE-FC](https://www.zigbee2mqtt.io/devices/GW003-AS-IN-TE-FC.html)).

| Value | Request | Where the answer comes |
|---|---|---|
| Mode | To `zigbee2mqtt/<name>/get`: `{"system_mode": ""}` | The property `system_mode` in `zigbee2mqtt/<name>` |
| Measured temperature | To the same topic: `{"local_temperature": ""}` | The property `local_temperature` |
| Fan speed: auto, low, medium or high | `{"fan_mode": ""}` | The property `fan_mode` |
| Target | In the mode heat `{"occupied_heating_setpoint": ""}`, in the modes cool and dry `{"occupied_cooling_setpoint": ""}`. No request in the modes off, fan only and auto | The property of the same name |
| Frost protection | To `zigbee2mqtt/<name>/set`: `{"read": {"cluster": "hvacThermostat", "attributes": [17019], "options": {"manufacturerCode": 4699}, "state_property": "web_ui_frost"}}` | `"web_ui_frost": {"17019": 1}` in `zigbee2mqtt/<name>`: 1 for on, 0 for off |
| Swing | The same with attribute 17012 and `web_ui_swing` | 1 for on, 0 for off |
| Louver position | The same with attribute 17011 and `web_ui_louver` | 1 to 4, from high to low. The service leaves out another number ("Limits" in README.md) |
| Quiet speed | The same with cluster `hvacFanCtrl`, attribute 4096 and `web_ui_quiet` | 1 for on, 0 for off |

- **1 request at a time.** The service sends a request when the one before is answered, or when its wait is over: 15 seconds
  for the first request, 5 seconds for each of the others. A unit that does not answer the first request gets no other request
  in that round: a round is 8 requests for a unit that heats, cools or dries, 7 for the other modes, and 1 for a unit
  that does not answer. A request is answered when a publication of the unit comes during its wait: the service does not check
  that this publication holds the value of the request.
- **A round asks for the target of the present mode only**, because a unit refuses the request of its other target:
  in the mode heat, the Living Room unit refuses the request of its cooling target.
- **The answer of an attribute read.** Zigbee2MQTT writes it in its log only, unless the message names a property (`state_property`):
  it then puts the answer in the publication of the unit under that name (`if (value.state_property != null) {`, in
  [toZigbee.ts](https://github.com/Koenkk/zigbee-herdsman-converters/blob/v26.139.0/src/converters/toZigbee.ts)).
- **A refused request.** A unit that answers the first request of a round is not silent ("A unit that does not answer"
  in RULES.md). When it refuses another request, the service keeps the value that it holds, and the page shows it as normal
  ("Limits" in README.md).
- **3 properties that the service does not read.** Zigbee2MQTT also publishes `swing_mode`, `ac_louver_position` and `quiet_fan`.
  They hold the last value that Zigbee2MQTT sent, not a reading. The service writes them in its commands, and reads
  the swing, the louver position and the quiet speed with 3 of the 4 attribute reads of the table.

## Which values of a publication the service accepts

A publication holds everything that Zigbee2MQTT remembers of the unit, not only the value that the unit just gave, and nothing
in it names the request that it answers. The service accepts a value of a publication by 2 rules:

1. **The service already holds a value.** The value of the publication replaces it.
2. **The service holds no value yet**: it has just started, or the unit refused the request of this value until then.
   The service accepts the value of the publication in 2 cases. In the first, the value is the one of the request,
   or of the command, that waits for its answer. In the second, the publication before did not hold the value, or held
   another value: Zigbee2MQTT then just got it from the unit, as an answer or as a value that the unit sent by itself.

By rule 2, a value that the service never got, and that Zigbee2MQTT gives as in its publication before, is not accepted
while no request and no command of that value waits: it is what Zigbee2MQTT remembers, perhaps for several days. The page
shows "–" for it, or shows it as off ("The page" in RULES.md), until a publication of the unit comes during the wait
of a request or of a command of that value. The service does not check that this publication answers that request
("1 request at a time", above): when the unit refuses the request and another publication comes during its wait,
the service accepts what Zigbee2MQTT remembers.

The second case of rule 2 exists because the service counts the first publication that follows a request as the answer
to that request. When a unit sends a value by itself in between, as it does after each change of mode, Zigbee2MQTT publishes it,
and the service counts that publication as the answer to the request that waits. Each real answer then comes while the next
request waits, and the second case accepts these late answers.

The second case needs a publication before. The first publication of a unit after the start of the service has none,
and neither has the first one after each time Mosquitto or Zigbee2MQTT was stopped ("When Zigbee2MQTT starts" in RULES.md).
From such a first publication, the service accepts the value of the request that waits, and the values that replace
one that it holds.

## A command and its confirmation

For a command, the service publishes the new value to `zigbee2mqtt/<name>/set`, and Zigbee2MQTT sends it to the unit by radio.
The confirmation comes in 1 of 2 ways:

- For the mode, the target and the fan speeds auto, low, medium and high, Zigbee2MQTT publishes the new value
  when the Zigbee module acknowledged the command. The service waits 15 seconds for it, because Zigbee2MQTT itself waits
  10 seconds for the answer of a device
  (`timeout: 10000`, in [endpoint.ts](https://github.com/Koenkk/zigbee-herdsman/blob/v11.3.0/src/controller/model/endpoint.ts)).
- For frost protection, the swing, the louver position and the quiet speed, Zigbee2MQTT has no reading. The service sends
  the attribute read of that value 2 seconds after the command, and waits 5 seconds at most for its answer. When the answer
  holds the previous value, or when no answer comes, it sends a second attribute read 7 seconds after the command, and waits
  5 seconds again. When the second attribute read does not bring the new value either, the command is not confirmed,
  7 to 12 seconds after the command: 12 seconds when the unit does not answer.

4 more rules hold for the commands:

- **The service sends a command only when its value differs from the last value that it got for that setting.** 3 commands
  are also sent when their value is the last one that the service got, because the command that the service sent just before
  can have changed what the unit holds:
  - the speed (auto, low, medium or high) after the quiet speed was switched off: the unit then chooses a speed by itself;
  - the louver position after the swing was switched off;
  - the heating target after frost protection was switched off.
- **A button that needs several commands** sends each one after the confirmation of the one before. After a command
  that is not confirmed, it goes on only when the round that follows reads the new value ("A command of a button press
  that is not confirmed", below); otherwise it stops there. 1 command does not stop it: the one that switches off
  the quiet speed, or the swing, of a unit that never gave that value. The history gets 1 line with the settings
  that the unit took, and 1 line with the settings that it did not take.
- **A confirmation is not always a reading.** A confirmation that Zigbee2MQTT publishes, for the mode, the target
  and the fan speeds auto, low, medium and high, proves that the Zigbee module acknowledged the command, and the next round
  reads the value from the unit. When a later round reads another value than the page shows, the page shows the reading,
  and the history gets it with the origin "elsewhere" ("The history" in RULES.md). 1 round is an exception, the one
  that follows a command of the mode or of frost protection at once: the history gets no line for the mode and the target
  that this round reads, also when the unit did not keep the mode.
- **A command of a button press that is not confirmed.** The page shows the previous value again, and the service runs
  a round at once. When the unit answers, the round reads the setting. If the unit holds the new value after all, the page
  shows that value. If not, the history gets the command with the words "not applied: no confirmation": the command was lost
  on the way, or the unit did not take it, and the service does not tell which. A command that brought no publication
  of the unit is a silence, and so is a round that the unit does not answer. The second silence in a row marks the unit
  ("A unit that does not answer" in RULES.md): the service then runs no other round for this press, and the history gets
  the same words. When Mosquitto or Zigbee2MQTT stops during the command, the service runs no round, and the history says
  "not applied: no confirmation" at once. A command of a schedule entry is first sent again ("A command of an entry
  that is not confirmed is sent again" in RULES.md).

**What the service publishes for each button.** The commands and the attribute reads go to `zigbee2mqtt/<name>/set`,
the other requests to `zigbee2mqtt/<name>/get`. The table leaves out the attribute reads that confirm a command
of frost protection, of the swing, of the louver position or of the quiet speed: 1 or 2 of them follow each
of these commands (the first list of this section).

| Button | What the service publishes, in this order |
|---|---|
| Mode | When the attribute of frost protection reads 1, what the last row of this table gives, without its round. Then `{"system_mode": "heat"}`, with 1 of the values `off`, `heat`, `cool`, `dry`, `fan_only`. A round follows, because the unit now uses the target of its new mode |
| Target | `{"occupied_heating_setpoint": 20.5}` in the mode heat, `{"occupied_cooling_setpoint": 24.0}` in the modes cool and dry. 16 to 30 °C for heating, 18 to 30 °C for cooling, by steps of 0.5 |
| Fan speed | Quiet: `{"quiet_fan": true}`. Another speed: `{"quiet_fan": false}` when the quiet speed is on or when the service has not got it, then `{"fan_mode": "low"}`, with 1 of the values `auto`, `low`, `medium`, `high` |
| Air direction | Swing: `{"swing_mode": "on"}`. A position: `{"swing_mode": "off"}` when the swing is on or when the service has not got it, then `{"ac_louver_position": "quarter_open"}`. The 4 positions, from high to low: `quarter_open`, `half_open`, `three_quarters_open`, `fully_open` |
| Frost protection, first press (on) | `{"system_mode": "heat"}`, then the request of frost protection and, when the unit answers it, the request of the heating target, then the attribute write `{"write": {"cluster": "hvacThermostat", "payload": {"17019": {"value": 1, "type": 48}}, "options": {"manufacturerCode": 4699}}}`, then a round |
| Frost protection, second press (off) | The same attribute write with `"value": 0`, then `{"occupied_heating_setpoint": <the target that the service stored>}` when it stored one and the mode is heat, then a round |

In the attribute write, 17019 is `0x427B`, and 48 is the data type of the attribute (`enum8`, an 8-bit enumeration).

## Frost protection

Frost protection is not a function that Zigbee2MQTT offers for this module. It is attribute `0x427B` of the thermostat
of the unit, 1 for on and 0 for off, verified on the Living Room unit: when 1 is written, the unit switches
to frost protection. The service switches it with an attribute write, and reads it with an attribute read.
Zigbee2MQTT documents these 2 messages "For development/debug purposes"
("Directly reading/writing ZCL attributes", in
[its documentation](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)).
The table of "A command and its confirmation" gives what the service publishes for the 2 presses on the button
of frost protection. 3 facts explain them:

- **Frost protection counts as on when the attribute reads 1 and the mode is heat.** When the attribute reads 1 in another mode,
  the page shows that mode, and the service sends the commands of the schedule entries.
- **The mode heat comes before the attribute write.** Atlantic says that the function is switched on
  "alors que votre unité intérieure est en mode heat"
  ([Atlantic, 2021](https://www.atlantic.fr/aide/climatisation/tous-modeles-sauf-gainables/a-quoi-sert-la-touche-10-heat-de-ma-telecommande-filaire-ou-infrarouge-atlantic-fujitsu)).
  Whether a unit takes the attribute write in another mode is not known.
- **The heating target is sent again after frost protection.** Switched on through Zigbee, frost protection makes the heating target
  of the unit read 16 °C, its lowest value, and the target stays at 16 °C when frost protection is switched off. The service
  therefore stores the heating target in its data file when the unit has just given it, is in the mode heat, and frost protection
  reads off. This happens at 3 moments: at the end of a round in which the unit answered the requests of the heating target
  and of frost protection, after each confirmed command of the heating target, and at the 2 requests that come before
  the attribute write, when the unit answers both.

## The log lines of Zigbee2MQTT

Zigbee2MQTT writes 1 line in its log for each publication (`MQTT publish: topic`, in
[lib/mqtt.ts](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/mqtt.ts)) and 1 line for each attribute read
(`Read result of`, in `toZigbee.ts`): 12 lines for a round of 8 requests, 8 publications and 4 attribute reads.
Without the service, the log gets about 1,100 lines a day. With the service and no page shown, each of the 2 units
gets 288 rounds a day: about 8,000 lines a day. On a day when a page stays shown, each unit gets 1,440 rounds:
about 36,000 lines.

Zigbee2MQTT writes these lines in 2 places, and each one has a maximum size:

- The output that Docker keeps: 50 MB (`max-size: 50M`, in `collector/compose.yaml`). 50 MB hold about 5 months of lines
  without the service, about 3 weeks with it, and about 5 days when a page stays shown.
- The folder `collector/zigbee2mqtt-data/log/`: 300 MB. Each start of Zigbee2MQTT gets a folder of 3 files of 10 MB at most
  (`maxFiles = 3` and `maxsize = 10000000`, in
  [lib/util/logger.ts](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/util/logger.ts)), and Zigbee2MQTT keeps
  the folders of its last 10 starts (`log_directories_to_keep`, "Number of log directories to keep before deleting the oldest one",
  in [settings.schema.json](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/util/settings.schema.json)).
