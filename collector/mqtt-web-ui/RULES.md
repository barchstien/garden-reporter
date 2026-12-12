# mqtt-web-ui: the rules of the page and of the service

This document completes [README.md](README.md) and uses its words. It says what the page shows, how the service learns the values
of a unit, what it does with the schedule, and what it stores. [FAILURES.md](FAILURES.md) says what happens when the server, a unit
or the network stops, and [MESSAGES.md](MESSAGES.md) gives the messages that the service exchanges with Zigbee2MQTT.

## The page

The page shows 1 unit at a time: a press on the name of a unit, at the top, shows that unit. For the unit it shows:

- the temperature that the unit measures, and the target with its buttons − and +;
- 1 button for each of the 5 modes, and the button of frost protection;
- the fan speed and the air direction;
- the schedule of the unit, and its next entry;
- the history;
- the strength of the Zigbee signal of the unit, and the age of its last publication.

**The target.** While frost protection is on, the page shows 10 °C as the target. The buttons − and + are locked
when the unit has no target to change: in the modes off, fan only and auto, and while frost protection is on.

**Frost protection.** A press on the button switches the unit to the mode heat, then switches frost protection on.
A second press, or a press on a mode button, switches frost protection off. The service then sends the unit the heating target
that it stored, the last one that the unit gave in the mode heat while frost protection was off. When it stored none,
it sends no target: the unit keeps the heating target that it holds, which is 16 °C when frost protection was switched on
through Zigbee. "Frost protection" in MESSAGES.md gives the mechanism, and the reason for the stored target.

**The history.** Each change of a setting carries its origin in the history: "this page" (a button of the page, in any browser),
"schedule", "schedule, late" (entries that the service handled more than 60 seconds after their time), or "elsewhere".
"elsewhere" is a change that a round found, and that neither the page nor the schedule made: a person used the remote control
or the web page of Zigbee2MQTT, the unit did not keep a value that it had confirmed, or the unit started again
with other settings after a power cut. The service does not tell these causes apart. 2 changes of the target made
from the page within 60 seconds are 1 line, when the history got no other line between them.

The page shows a value in 1 of 4 ways:

| How | When |
|---|---|
| Normal | The value is the last one that the service got from the unit |
| The new value, with the word "sending…" | From a button press until the confirmation of its command, or until the service gives the command up. The page shows the word in 1 place for the whole unit. A button that needs several commands keeps the word until the confirmation of the last one, or until 1 of its commands is not confirmed |
| Grey, with its buttons locked | No command reaches the unit, and the value is the last one that the service got. 1 of the first 3 alerts below says why |
| "–" | The service has not got this value since its start: the unit has not answered yet, or it refuses the request of this value. The page also shows "–" as the target in the modes off, fan only and auto, where the unit has none |

3 values are on or off, and have no "–": frost protection, the quiet speed and the swing. Until the service gets 1 of them,
the page shows it as off. A unit in the mode heat whose frost protection the service has not got therefore shows the mode heat
and its heating target. For a mode that the service has not got, the page lights no mode button.

On its screen, the theme Remote control draws "–" as "--.-", and draws "0FF" as the target in the mode off.

**A button of a value that shows "–"** sends its command, except − and +, which are locked because they start from the present
target. For the mode and for the fan speeds auto, low, medium and high, the confirmation gives the value. For the air direction
and for the fan speed quiet, the confirmation is the answer to an attribute read ("A command and its confirmation"
in MESSAGES.md): when the unit refuses that attribute read, the page keeps what it showed, and the history says
"not applied: no confirmation", also when the unit took the command.

The page has 4 alerts. The table gives the first words of each one, in English:

| Alert | Meaning | Case of FAILURES.md |
|---|---|---|
| "No connection to the server" | The page receives nothing from the service: the browser does not reach the server, the service is stopped, or the server is off | 1 and 2 |
| "Zigbee2MQTT is unreachable" | The service has no connection to Mosquitto, or the topic `zigbee2mqtt/bridge/state` does not hold `{"state":"online"}`, or Zigbee2MQTT published it less than 15 seconds ago ("When Zigbee2MQTT starts"). The cause is Mosquitto, Zigbee2MQTT or the coordinator: the page does not tell them apart | 3 |
| "No answer from this unit", with the age of the last publication of the unit and the button "Ask now" | The service marked the unit. Its name carries a "!". A press on "Ask now" makes the service run a round of the unit at once, and the page shows "sending…" during that round | 4, and 3 while Zigbee2MQTT has not noticed that the coordinator lost its power |
| "No heat pump is known yet." | The service knows no unit: Zigbee2MQTT lists no device that the service counts as a unit ("Which devices are units"), or the service has not got this list yet and its data file holds no unit | None |

4 more rules hold for the page:

- **Several pages.** The service sends every change to all the shown pages, and the last button press wins.
- **The buttons − and +.** The page sends a press on − or + when 0.6 second passes without another press, or at once
  when another button is pressed: only the last target is sent.
- **A page that is not shown**, on a phone that sleeps or in a tab behind another one, closes its connection to the service.
  It connects again as soon as it is shown.
- **A new version of the page.** When the service serves a new version of the page files, a shown page loads itself again, once.

**Language and theme.** The globe at the top lists the 3 languages (French, English, Norwegian), and the line "Theme" at the end
of the page lists the 3 themes (Night owls, Paper, Remote control). The page changes at once, without loading again,
and sends the choice to the service, which answers with a cookie, `heatpump_lang` or `heatpump_theme`. The page reads these 2 cookies
at the next visit. A browser without them gets its own language when it is 1 of the 3, else English, and the theme Night owls.
An address that ends with `?lang=en` or `?theme=owls` shows that language or that theme, and leaves the cookies as they are.
The service sets the cookies, and the script of the page does not, because Safari deletes "all of a website’s script-writable
storage after seven days of Safari use without user interaction on the site"
([WebKit, 2020](https://webkit.org/blog/10218/full-third-party-cookie-blocking-and-more/)). The cookies last 400 days, the most
that Chrome accepts ("cookies can no longer set an expiration date more than 400 days in the future",
[Chrome](https://developer.chrome.com/blog/cookie-max-age-expires)), and the service sets them again at each visit.

## How the service follows a unit

[MESSAGES.md](MESSAGES.md) gives each message of this section. `<name>` stands for the name of a unit in Zigbee2MQTT,
such as `Living Room Heat Pump`.

- **Which devices are units.** The topic `zigbee2mqtt/bridge/devices` "Contains the devices connected to the bridge, this message
  is published as retained" ([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/usage/mqtt_topics_and_messages.html)):
  Mosquitto gives this list to each program that subscribes. The service counts as a unit every device of this list whose model
  (`definition.model`) is `GW003-AS-IN-TE-FC`, the Zigbee module of the 2 heat pumps. It leaves out a device that Zigbee2MQTT
  lists as disabled, and a device whose name is empty or holds `+` or `#`, 2 characters that mean "any" in a topic.
  A third unit with the same module appears on the page without a change of the service. The variable `UNITS` limits the service
  to the Zigbee addresses that it lists ("The variables of the service" in README.md). A unit that leaves the list of devices
  of Zigbee2MQTT disappears from the page, and the service keeps its schedule and its history for the day when it is listed again.
- **The round.** Zigbee2MQTT publishes the values of a unit to the topic `zigbee2mqtt/<name>`. A unit sends 3 of them by itself
  when they change: the mode, the cooling target and the measured temperature. The service learns the others only by asking,
  also after a change made with the remote control. A round asks for the mode first and, when the unit answers,
  for the other values, 1 request at a time. Of the 2 targets, it asks only for the one of the present mode. 4 of these requests
  are attribute reads: frost protection, the swing, the louver position and the quiet speed ("The requests of a round"
  in MESSAGES.md).
- **When a round runs.** The service runs a round of each unit every 60 seconds while at least 1 page is shown, and every 5 minutes
  otherwise. A change made with the remote control therefore appears on a shown page at most 60 seconds later, plus the time
  of the round. The service also runs a round of a unit at once in 4 cases: a page is opened or shown again, and the last round
  of the unit started more than 10 seconds before; a person presses "Ask now"; the unit sends by itself a setting that changed;
  Zigbee2MQTT lists the unit for the first time, or under a new name. The other points of this document, and "A command
  and its confirmation" in MESSAGES.md, name the other rounds: after a silence, after a command that is not confirmed,
  after a change of the mode or of frost protection, at the time of a schedule entry, when a marked unit sends a value,
  and when Zigbee2MQTT or the service starts.
- **The service does 1 action at a time with a unit**: it sends the commands of a button press, it handles the schedule
  entries whose time has come, or it runs a round. When several of them wait, the button press comes first, then the schedule
  entries, then the round. A button press interrupts a round, which starts again after the press. Nothing interrupts
  a button press or the handling of an entry.
- **A unit that does not answer.** A silence is a round whose first request brought no publication of the unit within 15 seconds,
  or a command that brought none before the service gave it up. After a silence the service runs a round at once,
  and 2 silences in a row mark the unit. A unit that stops answering is therefore marked about 30 seconds after a button press
  for it: 12 or 15 seconds for the command ("A command and its confirmation" in MESSAGES.md), then 15 seconds for the round.
  It is marked 30 seconds after a page is opened: 2 rounds of 15 seconds. While a page stays shown and nobody presses a button,
  the mark comes at most 90 seconds after the unit stopped answering: 60 seconds until the next round, then 2 rounds
  of 15 seconds. With no page shown, the mark and its line in the history come up to 5 minutes 30 seconds after the unit
  stopped answering. Until the mark, the page shows the last values as normal.
- **The service does not use the function "availability" of Zigbee2MQTT**, which tells which devices answer: the service
  finds a unit that does not answer by its own requests, in the delays of the point before. The function is off
  on the server: `configuration.yaml` does not set it, and its option `enabled`, "Enable availability checks", is off by default
  ([settings.schema.json](https://github.com/Koenkk/zigbee2mqtt/blob/2.14.4/lib/util/settings.schema.json)). With it, devices
  on mains power "have to check-in every 10 minutes. If they don't, they will be pinged, if that fails the device will be marked
  as offline" ([Zigbee2MQTT documentation](https://www.zigbee2mqtt.io/guide/configuration/device-availability.html)).
- **A marked unit.** The page locks its buttons, and its schedule entries wait; a person can still edit its schedule.
  The rounds go on at their times, and a silent round is no longer followed by another round at once. A publication of the unit
  that comes during a round removes the mark: the service counts it as the answer to a request of that round ("1 request
  at a time" in MESSAGES.md). When a marked unit sends a value by itself, the service runs a round at once. A unit that sends
  values by itself and answers no request therefore keeps its mark, unless it sends a second value during the 15 seconds
  of that round. The history gets 1 line when the mark is set, "No answer from the unit", and 1 line when it is removed,
  "The unit answers again". A mark stays while Zigbee2MQTT is stopped. The service does not store the marks: after its own
  restart, a unit that still does not answer gets the mark and its line again.
- **When Zigbee2MQTT starts.** The topic `zigbee2mqtt/bridge/state` holds `{"state":"online"}` while Zigbee2MQTT runs,
  and `{"state":"offline"}` while it is stopped; the documents of this folder write `online` and `offline`. When Zigbee2MQTT
  starts, it publishes `online`, then 1 publication per unit with the values that it saved before it stopped: its option
  `cache_state_send_on_startup`, "Send cached state on startup", is on by default (settings.schema.json, linked above).
  These values can be old, and they do not prove that a unit works. So when the topic becomes `online` while the service runs,
  the service ignores the publications of the units for 15 seconds, then runs a round of each unit. During these 15 seconds
  the page still shows "Zigbee2MQTT is unreachable".
- **When the service starts.** The service connects to Mosquitto, which gives it the list of the devices and what the topic
  `zigbee2mqtt/bridge/state` holds. When the topic holds `online`, the service runs a round of each unit at once.
  Until the unit gives a value, the page shows "–" for it, or shows it as off ("The page").

## The schedule

Each schedule entry has its own on/off switch, and each unit has 1 switch for its whole schedule. A unit has 50 entries at most.

- **A change of the schedule that the service rejects.** The service rejects an entry that has the same time as another entry
  of the unit and a day in common with it, also when 1 of the 2 is switched off. It rejects a 51st entry, and each change
  that it could not write to its data file. The page then says why: another entry has the same time on 1 of these days,
  the schedule of the unit is full, or the server could not save the change.
- **An entry that is saved 2 times is 1 entry.** When a new entry equals a switched-on entry in its time, days, mode and target,
  the service answers that it is saved and adds nothing. This happens when the answer of the service to the page is lost:
  the editor of the page stays open, and the person saves the entry a second time.
- **A schedule belongs to a Zigbee address.** The service stores the schedule and the history of a unit under the address
  of the Zigbee module (`0x54f283fffe01f3e3` for the Living Room), not under the name of the unit: a unit that is renamed
  in Zigbee2MQTT keeps both.
- **The time is the time of the house.** The service reads its clock in the time zone `Europe/Paris`, which the variable `TZ`
  of its container names; the server itself runs in UTC. Every time and every age on the page come from the clock of the service:
  the clock of a phone plays no part. When the 2 clocks are more than 2 minutes apart, as on a phone in another time zone,
  the page shows the line "Time of the server" above the schedule.
- **What the service does at the time of an entry.** It first runs a round, to know what the unit holds. It then sends
  each command of the entry whose value differs from the value that the unit holds. It sends the mode first. When the unit
  took a new mode, the service runs a second round, which reads the target of that mode; it then sends the target.
  The history gets each entry with its result: 1 line with the settings that the unit took, 1 line "not applied"
  with the cause for the settings that it did not take, or 1 line "already set" when nothing differed.
- **A command of an entry that is not confirmed is sent again.** After a command that is not confirmed, the service runs a round.
  When the unit answers it and does not hold the new value, the service sends the command again, 3 times at most, the first time
  included: the radio can lose a message. After the third time the history says "not applied: no confirmation". The command
  of a button press is sent once, because the person sees the result on the page.
- **An entry with a target and no mode** changes the target when its round shows that the unit heats, cools or dries.
  Otherwise the service sends nothing, and the history says "not applied: no target in this mode". A target under 18 °C
  becomes 18 °C for a unit that cools or dries.
- **An entry that the service could not handle at its time waits.** An entry waits in 3 cases: the service, Mosquitto
  or Zigbee2MQTT is stopped; the unit does not answer, at the round of the entry or after 1 of its commands; the unit
  is in the mode heat and has not told the service, since the start of the service, whether frost protection is on.
  The page shows "Waiting for the unit" with an entry that is more than 20 seconds late. The service handles a waiting entry
  when its cause has ended. In the first case, this is the moment when the service sends to the units again: at once
  when the service connects to Mosquitto and the topic `zigbee2mqtt/bridge/state` holds `online` ("When the service starts"),
  and 15 seconds after the topic becomes `online` while the service is connected ("When Zigbee2MQTT starts").
  In the second case, it is the first round that the unit answers. In the third case, it is the first round in which the unit
  tells whether frost protection is on, or is no longer in the mode heat. A waiting entry that a person saves again,
  switches off or deletes is not handled.
- **An entry waits while the service does not know whether frost protection is on.** This is the third case above:
  the entry could switch off a unit that protects the house from frost, so it waits until a round brings that value.
  Meanwhile the page shows the unit in the mode heat with frost protection off, and its buttons are not locked:
  a press on − or + sends a heating target to a unit that may be in frost protection.
- **Several entries that wait become 1 change.** When several entries of a unit wait, the service computes the mode
  and the target that the unit would hold if all had been handled in their order, and sends these 2 values only.
  The history gets the times of these entries together, in 1 line, or in 2 lines when the unit took 1 of the 2 values
  and not the other.
- **After 2 hours a waiting entry is dropped.** The history then says "not applied: more than 2 h late": 1 line per dropped
  entry, or 1 line with their count when they are more than 4. 2 hours cover a restart of the server and a short power cut,
  and they keep an entry of the morning from changing the unit in the afternoon. While an entry waits because the service,
  Mosquitto, Zigbee2MQTT or the unit does not answer, the remote control is the only way to change the unit, and the service
  does not see that change: the late entry replaces it. The variable `SCHEDULE_LATE_MINUTES` changes the 2 hours
  ("The variables of the service" in README.md). With 1 minute, a restart of the service at 06:30 loses the heating
  of the morning. Without limit, the unit gets what the schedule says for the present time, also after a day without power.
- **How the service knows what it missed.** For each unit it stores the time up to which it handled the schedule: after a restart,
  the entries between that time and the present are the ones that it missed. It also stores, for each entry, the time
  when the entry was last saved or switched on, and for each unit the time when its whole schedule was last switched on.
  An entry is handled on a day only when its time of that day comes after the time when the entry was last saved or switched on,
  and after the time when the schedule of the unit was last switched on. An entry that is added after its time of the day
  is therefore not handled before its next day.
- **While frost protection is on, the service sends no command of an entry of the unit**, because frost protection
  is the setting of a long absence. The round of an entry reads frost protection. When it is on, the history says
  "not applied: frost protection", and the entry does not wait. The service sends the commands of the first entry whose time
  comes after a person switched frost protection off, with the page or with the remote control. The rule follows the frost
  protection that the unit holds: if a power cut ends it, the service sends the commands of the entries again (case 4
  of FAILURES.md). With the variable `SCHEDULE_PAUSED_BY_FROST` set to `no`, the service first ends frost protection,
  then sends the commands of the entry: a person who leaves must then switch the schedule off too, or the first entry
  heats an empty house ("The variables of the service" in README.md).
- **The change of clock.** On the night when the clock jumps from 02:00 to 03:00, an entry set from 02:00 to 02:59 is handled
  at 03:00. On the night when the hour from 02:00 to 03:00 comes twice, such an entry is handled once, the first time.

## What is stored, and where

| What | Where | What loses it |
|---|---|---|
| The settings of a unit | In the unit | It is not known whether a power cut of the unit loses them ("Open points" 1 in README.md) |
| The schedule entries and their switches, with the time when each was last saved or switched on. The history. For each unit: its name, the time up to which the schedule was handled, and the heating target to send after frost protection | `/data/mqtt-web-ui.json` | Deleting the Docker volume. No backup holds it ("Open points" 3 in README.md) |
| The theme and the language of a browser | 2 cookies in that browser | The browser deletes its cookies |

**How the file is written.** The service replaces its file in a way that a power cut does not break: it writes a new file,
makes the disk store it (`fsync`), links the old file as `mqtt-web-ui.json.bak`, then renames the new file over the old one.
When the system does not allow the link, the service replaces the file without a `.bak`, and writes a warning in its log.

**What the service reads at its start.** It reads the `.bak` when the file is missing, or when the content of the file
is not a data file. It keeps a file whose content is not a data file under the name `mqtt-web-ui.json.damaged-<number>`
(`mqtt-web-ui.json.bak.damaged-<number>` for the `.bak`). When neither file holds a data file, the service starts
with no schedule and no history. The `.bak` is the file as it was before the last write. A start that reads it lacks
what that write held: the last change of the schedule, or the last lines of the history. When that write held the result
of a schedule entry, the service handles the entry again. When the system does not let the service read a file that exists,
for example because another user owns it, the service does not start: it writes 1 line,
`the service may not read <path>: <cause>`, and exits with status 2 ("The variables of the service" in README.md).

**When a write to the disk fails**, for example because the disk is full, the service rejects each change of the schedule,
and the page says so. What the service writes by itself stays in its memory: the history, the time up to which the schedule
was handled, the name of a unit, and the heating target to send after frost protection. The service tries the write again
every 10 seconds, and what is in its memory is lost if it restarts before a write succeeds. Its log gets 1 line that starts
with `the data file is not written` when a write that the service makes by itself fails for the first time, and then 1 line
`the data file is written again` when such a write succeeds. Each change of the schedule that the service rejects adds 1 line,
`a change of the schedule was not written: <cause>`.
