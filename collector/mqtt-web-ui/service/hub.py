"""Follows the units: asks them for their values, sends them the commands of the page and of the schedule,
and tells when one stops answering.

RULES.md gives the rules ("How the service follows a unit", "The schedule"), MESSAGES.md the messages.

The Hub holds 1 Unit per heat pump, and runs 1 task per unit, its worker. A worker does 1 thing at a time with its unit,
in this order of priority: a button press of the page, the schedule entries whose time has come, a round of requests.
A button press interrupts a round; nothing interrupts a button press or the handling of schedule entries.

The Hub does not know MQTT or HTTP. mqtt.py gives it what Zigbee2MQTT publishes and sends what it asks;
web.py gives it the button presses and reads from it what the pages show.
"""
import asyncio
import collections
import dataclasses
import datetime
import logging

from . import model, schedule
from .store import StoreError

log = logging.getLogger('hub')

APPLIED, ALREADY, FAILED = 'applied', 'already', 'failed'      # what became of 1 value that the service wanted a unit to hold
SETTINGS = ('mode', 'target', 'fan', 'flap', 'frost')          # the settings that a button of the page changes
ENTRY_TRIES = 3             # a command of a schedule entry is sent this many times at most
LATE_LINES = 4              # more entries than this, dropped at the same time, are 1 line of the history


class LinkDown(Exception):
    """Raised by the link when a message could not be given to Mosquitto."""


class Refused(Exception):
    """A request of a page that the service does not carry out. `code` is translated by the page."""

    def __init__(self, code, status=409):
        super().__init__(code)
        self.code, self.status = code, status


class _Abort(Exception):
    """Mosquitto, Zigbee2MQTT or the unit left while the worker was talking to the unit."""


class _Preempted(Exception):
    """A button press came while the worker was running a round."""


class _Silent(Exception):
    """The unit stopped answering while the worker was sending it commands."""


@dataclasses.dataclass
class Action:
    """A button press of the page."""
    setting: str
    value: object


class Unit:
    def __init__(self, addr, name, rev=0):
        self.addr, self.name = addr, name
        self.present = False        # whether the unit is in the list of devices that Zigbee2MQTT publishes
        self.values = {}            # the last value that the service got for each key of model.KEYS
        self.shown = None           # the values of the last publication, taken or not; None: no publication to compare with
        self.lqi = None             # strength of the Zigbee signal, 0 to 255
        self.last = None            # time of the last publication
        self.pubs = 0               # count of the publications, to tell that one came
        self.expect = set()         # keys of the request or command in flight: their value is taken from each publication
        self.marked = False         # "no answer"
        self.silences = 0           # silences in a row: a round, or a command, that brought no publication
        self.sending = {}           # setting of the page -> the value that a button press is sending, in the order of the presses
        self.actions = collections.deque()
        self.asking = False         # a person pressed "Ask now"
        self.frost_wait = False     # its schedule entries wait until the service has read whether frost protection is on
        self.round_wanted = False
        self.round_at = float('-inf')   # loop time of the start of the last round
        self.in_round = False
        self.busy = False           # a button press or schedule entries are being handled
        self.acting = None          # the button press being handled
        self.baseline = None        # the settings as the history last accounted for them: see Hub._note_elsewhere
        self.rev = rev              # grows with each change of the unit that the pages must show
        self.sched_rev = rev        # the same for its schedule
        self.waiters = []
        self.task = None


def _changes(old, new):
    """What differs between 2 views of the settings (model.view), as items of a history line."""
    items = []
    if None not in (old['mode'], new['mode']) and old['mode'] != new['mode']:
        if new['mode'] == 'frost':
            items.append({'k': 'frost', 'v': True})
        else:
            items.append({'k': 'mode', 'v': new['mode']})
            if new['temp'] is not None:
                items.append({'k': 'temp', 'v': new['temp']})
    elif None not in (old['temp'], new['temp']) and not model.same(old['temp'], new['temp']):
        items.append({'k': 'temp', 'v': new['temp']})
    for key in ('fan', 'flap'):
        if None not in (old[key], new[key]) and old[key] != new[key]:
            items.append({'k': key, 'v': new[key]})
    return items


class Hub:
    def __init__(self, config, store, link, clock):
        self.config, self.store, self.link, self.clock = config, store, link, clock
        self.t = config.timings
        self.units = {}             # Zigbee address -> Unit
        self.connected = False      # to Mosquitto
        self.bridge = None          # what zigbee2mqtt/bridge/state holds: 'online', 'offline', or None when it is empty
        self.settling = None        # handle of the timer that ends the wait after 'online'
        self.pages = 0              # open pages
        self.listeners = []         # functions (kind, addr) called at each change: kind is 'hub', 'unit', 'sched' or 'hist'
        self._group = None
        self._unsaved = False
        self._save_after = float('-inf')    # loop time before which a save that the disk refused is not tried again
        now = clock()
        for addr, data in store.known().items():
            if config.units is None or addr in config.units:
                self.units[addr] = Unit(addr, data['name'], self._first_rev())
                self._started_line(addr, now)
        self._flush()

    # ------------------------------------------------------------------ the tasks

    async def run(self):
        """Runs the workers of the units until it is cancelled. A worker that fails ends the program."""
        async with asyncio.TaskGroup() as group:
            self._group = group
            for unit in self.units.values():
                unit.task = group.create_task(self._worker(unit))
            await asyncio.Event().wait()

    async def _worker(self, unit):
        loop = asyncio.get_running_loop()
        while True:
            try:
                if unit.actions:
                    await self._run_action(unit, unit.actions.popleft())
                    continue
                self._flush()           # a save that the disk refused is tried again
                self._drop_late(unit)
                if self._can_talk(unit):
                    waits = unit.marked or (unit.frost_wait and self._frost_unknown(unit))
                    if not waits and self._due(unit) and await self._run_entries(unit):
                        continue
                    if unit.round_wanted or loop.time() >= unit.round_at + self._period():
                        await self._round_job(unit)
                        continue
            except _Preempted:
                unit.round_wanted = True        # the round starts again after the button press
                continue
            except _Abort:
                pass
            await self._idle(unit)

    async def _idle(self, unit):
        """Waits for something to do: a wake-up, the time of the next round, or the next look at the schedule."""
        loop = asyncio.get_running_loop()
        if unit.actions:
            return
        delay = self.t.tick
        if self._can_talk(unit):
            if unit.round_wanted:
                return
            delay = min(delay, unit.round_at + self._period() - loop.time())
        if delay <= 0:
            return
        future = loop.create_future()
        unit.waiters.append(future)
        try:
            async with asyncio.timeout(delay):
                await future
        except TimeoutError:
            pass
        finally:
            if future in unit.waiters:
                unit.waiters.remove(future)

    def _period(self):
        return self.t.round_open if self.pages > 0 else self.t.round_idle

    def _first_rev(self):
        """Where the count of the changes of a unit starts. It grows with the time: a page that was open before
        the service restarted takes what the new service says as newer than what it shows."""
        return int(self.clock() * 1000)

    # ------------------------------------------------------------------ what Mosquitto and Zigbee2MQTT say

    @property
    def ready(self):
        """Whether commands and requests can reach Zigbee2MQTT, and its publications are readings."""
        return self.connected and self.bridge == 'online' and self.settling is None

    def _can_talk(self, unit):
        return self.ready and unit.present

    def link_up(self):
        self.connected = True
        log.info('connected to Mosquitto')
        self._link_changed()

    def link_down(self, stopping=False):
        """The connection to Mosquitto ended. stopping: the service itself stops, which is not a failure to report."""
        if self.connected and not stopping:
            log.warning('the connection to Mosquitto is lost')
        self.connected = False
        self.bridge = None
        self._cancel_settling()
        self._link_changed()

    def bridge_state(self, state, retained):
        """What zigbee2mqtt/bridge/state holds. retained: Mosquitto kept it from before the service subscribed."""
        state = state if state in ('online', 'offline') else None
        if state == self.bridge:
            return
        log.info('Zigbee2MQTT is %s', state or 'not known')
        self.bridge = state
        self._cancel_settling()
        if state == 'online' and not retained:
            # Zigbee2MQTT just started: it now publishes the values that it saved before it stopped. They are not readings
            self.settling = asyncio.get_running_loop().call_later(self.t.settle, self._settled)
        self._link_changed()

    def _settled(self):
        self.settling = None
        self._link_changed()

    def _cancel_settling(self):
        if self.settling is not None:
            self.settling.cancel()
            self.settling = None

    def _link_changed(self):
        for unit in self.units.values():
            if self.ready:
                unit.round_wanted = True
            else:
                unit.shown = None       # what Zigbee2MQTT publishes next is compared with nothing
                if unit.asking:
                    unit.asking = False
                    self._changed(unit, 'unit')
            self._wake(unit)
        self._notify('hub', None)

    def devices(self, devices):
        """The list of devices that Zigbee2MQTT publishes to bridge/devices."""
        found = model.units_of(devices, self.config.units)
        now = self.clock()
        for addr, name in found.items():
            unit = self.units.get(addr)
            if unit is None:
                unit = self.units[addr] = Unit(addr, name, self._first_rev())
                if self._group is not None:
                    unit.task = self._group.create_task(self._worker(unit))
            data = self.store.unit(addr, now)
            if data['name'] != name:
                data['name'] = name
                self._unsaved = True
            if unit.name != name or not unit.present:
                # 1 line per unit at each start of the service, also for a unit that its data file holds, and 1 per new name
                log.info('unit %s: %s', addr, name)
                unit.name, unit.present, unit.round_wanted = name, True, True
                self._changed(unit, 'unit')
            self._wake(unit)
        for addr in [a for a in self.units if a not in found]:
            unit = self.units.pop(addr)
            log.info('unit %s (%s) is no longer in the list of Zigbee2MQTT', addr, unit.name)
            unit.present = False
            if unit.task is not None:
                unit.task.cancel()
        self._flush()
        self._notify('hub', None)

    def names(self):
        """The names of the units, which are their topics under zigbee2mqtt/."""
        return {unit.name: unit for unit in self.units.values() if unit.present}

    def publication(self, unit, payload):
        """A publication of a unit: Zigbee2MQTT publishes it when the unit answered, or sent a value by itself.

        A publication holds everything that Zigbee2MQTT remembers of the unit: most of its values are not readings,
        and nothing tells which request it answers. The service takes a value from it in 3 cases:
        - it is the value of the request or of the command in flight;
        - the publication before did not hold it, or held another value: Zigbee2MQTT just got it from the unit.
          This is how the answer to a request is taken when a value that the unit sent by itself came in between;
        - it differs from the value that the service holds.
        A value that the service never got, and that Zigbee2MQTT gives as before, is what Zigbee2MQTT remembers: not taken."""
        if not self._can_talk(unit):
            return
        alone = not unit.expect and not unit.in_round and not unit.busy
        found, before, changed = model.parse(payload), unit.shown, False
        unit.shown = found
        for key, value in found.items():
            held = unit.values.get(key)
            news = before is not None and not model.same(before.get(key), value)
            if (key in unit.expect or news or held is not None) and not model.same(held, value):
                unit.values[key] = value
                changed = changed or key != 'local'
        quality = model.link_quality(payload)
        if quality is not None:
            unit.lqi = quality
        unit.last = self.clock()
        unit.pubs += 1
        unit.silences = 0
        if unit.marked and unit.in_round:
            unit.marked = False
            log.info('%s answers again', unit.name)
            self._history(unit, {'src': 'unit', 'ev': 'back'})
        elif unit.marked:
            # the unit sent a value by itself: a round asks it at once, and the mark leaves when it answers a request.
            # A unit that sends and does not answer keeps its mark
            unit.round_wanted = True
        if changed and alone:
            unit.round_wanted = True        # a setting changed elsewhere: a round reads the others at once
        self._changed(unit, 'unit')
        self._wake(unit)

    # ------------------------------------------------------------------ talking to a unit

    def _wake(self, unit):
        waiters, unit.waiters = unit.waiters, []
        for future in waiters:
            if not future.done():
                future.set_result(None)

    async def _wait(self, unit, done, timeout, preemptible=False):
        """Waits until done() holds; it is looked at when a publication of the unit comes. False when the time passed first."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if not self._can_talk(unit):
                raise _Abort
            if done():
                return True
            if preemptible and unit.actions:
                raise _Preempted
            left = deadline - loop.time()
            if left <= 0:
                return False
            future = loop.create_future()
            unit.waiters.append(future)
            try:
                async with asyncio.timeout(left):
                    await future
            except TimeoutError:
                pass
            finally:
                if future in unit.waiters:
                    unit.waiters.remove(future)

    async def _send(self, unit, suffix, message):
        if not self._can_talk(unit):
            raise _Abort
        try:
            await self.link.publish(f'{self.config.base_topic}/{unit.name}/{suffix}', message)
        except LinkDown:
            raise _Abort from None

    async def _ask(self, unit, key, timeout, preemptible=False):
        """Sends the request for 1 value. True when a publication of the unit came within the time."""
        suffix, message = model.request(key)
        seen, expected = unit.pubs, key in unit.expect
        unit.expect.add(key)
        try:
            await self._send(unit, suffix, message)
            return await self._wait(unit, lambda: unit.pubs > seen, timeout, preemptible)
        finally:
            if not expected:
                unit.expect.discard(key)

    async def _round(self, unit, preemptible):
        """Asks the unit for all its values, 1 request at a time. False when the first request brought no publication."""
        unit.round_wanted = False
        unit.round_at = asyncio.get_running_loop().time()
        unit.in_round = True
        try:
            if not await self._ask(unit, 'mode', self.t.answer, preemptible):
                return False
            answered = set()
            for key in model.round_keys(unit.values.get('mode')):
                if await self._ask(unit, key, self.t.value, preemptible):
                    answered.add(key)
            if {'heat', 'frost'} <= answered:
                self._keep_heat(unit)
            return True
        finally:
            unit.in_round = False

    def _silence(self, unit):
        """Counts a silence of the unit. True when the unit is marked "no answer": it was, or this silence is the second."""
        unit.silences += 1
        if not unit.marked and unit.silences >= 2:
            unit.marked = True
            log.warning('%s does not answer', unit.name)
            self._history(unit, {'src': 'unit', 'ev': 'lost'})
            self._changed(unit, 'unit')
        return unit.marked

    async def _checked_round(self, unit, preemptible=False):
        """Runs a round. A silent round is followed at once by a second one; 2 silences mark the unit. True when it answered."""
        while True:
            if await self._round(unit, preemptible):
                return True
            if self._silence(unit):
                return False

    async def _round_job(self, unit):
        try:
            answered = await self._checked_round(unit, preemptible=True)
        finally:
            if unit.asking and not unit.round_wanted:      # "Ask now" pressed during this round: the next round is its round
                unit.asking = False
                self._changed(unit, 'unit')
        if answered:
            self._note_elsewhere(unit)

    async def _command(self, unit, key, value):
        """Sends 1 command and waits for its confirmation: a publication that comes after it and holds the value.

        For a property that Zigbee2MQTT knows, that publication is the one that Zigbee2MQTT makes once the unit
        acknowledged the command. For the others, it is the answer to an attribute read that the service sends."""
        loop = asyncio.get_running_loop()
        start = loop.time()
        seen = None if key in model.READ_BACK else unit.pubs        # the confirmation comes after this count of publications

        def confirmed():
            return seen is not None and unit.pubs > seen and model.same(unit.values.get(key), value)

        unit.expect.add(key)
        try:
            await self._send(unit, 'set', model.command(key, value))
            if key not in model.READ_BACK:
                return await self._wait(unit, confirmed, self.t.answer)
            # Zigbee2MQTT has no reading of this value: the service asks the unit for it, twice at most.
            # When both answers hold the previous value, the unit did not take the command
            for at in (self.t.readback, self.t.reread):
                if await self._wait(unit, confirmed, start + at - loop.time()):
                    return True
                if seen is None:
                    seen = unit.pubs
                await self._ask(unit, key, min(self.t.value, start + self.t.answer - loop.time()))
                if confirmed():
                    return True
            return False
        finally:
            unit.expect.discard(key)

    async def _ensure(self, unit, key, value, tries=1, force=False):
        """Makes the unit hold a value, and says what happened: ALREADY, APPLIED or FAILED.

        The command is sent only when the value differs from the last one that the service got. A command that is not
        confirmed is followed by a round, which reads the value; with tries > 1 the command is then sent again.
        force: the command is sent in every case, because a command sent just before can have changed the value
        that the unit holds.
        """
        if not force and model.same(unit.values.get(key), value):
            return ALREADY
        for attempt in range(1, tries + 1):
            seen = unit.pubs
            log.info('%s: command %s = %s%s', unit.name, key, value, f' (time {attempt})' if attempt > 1 else '')
            if await self._command(unit, key, value):
                return APPLIED
            log.warning('%s: command %s = %s is not confirmed', unit.name, key, value)
            if unit.acting is not None:
                self._forget_sending(unit, unit.acting)     # the page shows the previous value again
            if unit.pubs == seen and self._silence(unit):
                raise _Silent
            if not await self._checked_round(unit):
                raise _Silent
            if model.same(unit.values.get(key), value):
                return APPLIED
        return FAILED

    def _keep_heat(self, unit):
        """Keeps the heating target of a unit that heats without frost protection: frost protection replaces it with 16,
        and the service gives it back afterwards. Called when the unit has just given this target.
        A unit that has not said yet whether frost protection is on can hold the 16: nothing is kept."""
        values = unit.values
        if values.get('mode') == 'heat' and values.get('frost') == 0 and values.get('heat') is not None:
            data = self.store.unit(unit.addr, self.clock())
            if not model.same(data['kept_heat'], values['heat']):
                data['kept_heat'] = values['heat']
                self._unsaved = True
                self._flush_soon()

    async def _read_kept(self, unit):
        """Before frost protection is switched on: asks the unit whether it is on already, then for its heating target,
        and keeps that target. The last round can be 5 minutes old, and in another mode it did not ask for this target."""
        if await self._ask(unit, 'frost', self.t.value) and await self._ask(unit, 'heat', self.t.value):
            self._keep_heat(unit)

    @staticmethod
    def _frost_unknown(unit):
        """Whether the unit heats and has not said yet whether frost protection is on: the service then knows
        neither its mode as the page names it (heat, or frost protection) nor what its target means."""
        return unit.values.get('mode') == 'heat' and unit.values.get('frost') is None

    # ------------------------------------------------------------------ a button press

    def press(self, addr, setting, value):
        """A person pressed a button of the page. The command is sent by the worker of the unit."""
        unit = self._unit(addr)
        words = {'mode': model.MODES, 'fan': model.FAN_SPEEDS, 'flap': model.FLAPS}
        if setting == 'frost':
            valid = isinstance(value, bool)
        elif setting == 'target':
            valid = not isinstance(value, bool) and isinstance(value, (int, float)) and 16 <= value <= 30 and not (value * 2) % 1
        else:
            valid = isinstance(setting, str) and isinstance(value, str) and value in words.get(setting, ())
        if not valid:
            raise Refused('invalid', 400)
        if not self._can_talk(unit):
            raise Refused('unreachable')
        if unit.marked:
            raise Refused('no_answer')
        if setting == 'target':
            if model.target_key(self._mode_ahead(unit)) is None:
                raise Refused('no_target')
            value = float(value)
        for queued in [a for a in unit.actions if a.setting == setting]:
            unit.actions.remove(queued)         # the last press wins over one that is not sent yet
        unit.actions.append(Action(setting, value))
        unit.sending.pop(setting, None)         # the new press is the last one of the order
        unit.sending[setting] = value
        self._changed(unit, 'unit')
        self._wake(unit)

    @staticmethod
    def _mode_ahead(unit):
        """The mode that the unit will have once the button press that is being sent and the ones that wait are sent;
        'frost' in frost protection. A press on + that follows a press on a mode is then for the target of that mode."""
        mode = 'frost' if model.frost_on(unit.values) else unit.values.get('mode')
        for action in ([unit.acting] if unit.acting is not None else []) + list(unit.actions):
            if action.setting == 'mode':
                mode = action.value
            elif action.setting == 'frost':
                mode = 'frost' if action.value else 'heat'
        return mode

    async def _run_action(self, unit, action):
        applied, failed, cause, follow = [], [], 'noconf', False
        if not self._can_talk(unit) or unit.marked:
            failed = self._items(unit, action)      # the unit or Zigbee2MQTT left while the press waited
        else:
            unit.busy, unit.acting = True, action
            try:
                cause, follow = await self._press(unit, action, applied, failed)
            except (_Silent, _Abort):
                failed = failed or self._items(unit, action)
            finally:
                unit.busy, unit.acting = False, None
        self._forget_sending(unit, action)
        if applied and not failed and self._merged_target(unit, action, applied):
            pass
        elif applied:
            self._history(unit, {'src': 'page', 'c': applied})
        if failed:
            self._history(unit, {'src': 'page', 'c': failed, 'res': cause or 'noconf'})
        own = {'target': ('temp',), 'fan': ('fan',), 'flap': ('flap',)}.get(action.setting, ('mode', 'temp'))
        if follow and self._can_talk(unit):
            # after a change of the mode or of frost protection, the unit uses another target: a round reads all its values
            unit.busy = True
            try:
                answered = await self._checked_round(unit)
            except _Abort:
                answered = False
            finally:
                unit.busy = False
            self._rebase(unit, own)
            if answered:
                self._note_elsewhere(unit)
            return
        self._rebase(unit, own)

    def _forget_sending(self, unit, action):
        if not any(a.setting == action.setting for a in unit.actions):
            unit.sending.pop(action.setting, None)
        self._changed(unit, 'unit')

    def _items(self, unit, action):
        """A button press as items of a history line."""
        if action.setting == 'frost':
            if action.value:
                return [{'k': 'frost', 'v': True}]
            kept = self.store.unit(unit.addr, self.clock())['kept_heat']
            return [{'k': 'mode', 'v': 'heat'}] + ([{'k': 'temp', 'v': kept}] if kept is not None else [])
        return [{'k': 'temp' if action.setting == 'target' else action.setting, 'v': action.value}]

    def _merged_target(self, unit, action, applied):
        """2 changes of the target made from the page within a minute are 1 line of the history: the second replaces the first."""
        now = self.clock()
        history = self.store.unit(unit.addr, now)['history']
        if action.setting != 'target' or not history:
            return False
        line = history[0]
        if line.get('src') != 'page' or line.get('res') or [i['k'] for i in line.get('c', [])] != ['temp'] or now - line['t'] > self.t.target_merge:
            return False
        line['c'], line['t'] = list(applied), now
        self._unsaved = True
        self._flush_soon()
        self._changed(unit, 'hist')
        return True

    @staticmethod
    def _noted(result, items, applied, failed):
        if result == APPLIED:
            applied.extend(items)
        elif result == FAILED:
            failed.extend(items)
        return ('noconf' if result == FAILED else None), False

    async def _press(self, unit, action, applied, failed):
        """Sends the commands of a button press. `applied` gets the settings that the unit took, `failed` the ones
        that it did not take, both as items of a history line: they are filled as the commands go, so that they are right
        when the unit goes silent in the middle. Returns (the cause when a setting failed, whether a round must follow)."""
        values, setting, value = unit.values, action.setting, action.value

        if setting == 'target':
            key = None if model.frost_on(values) else model.target_key(values.get('mode'))
            if key is None:
                failed.append({'k': 'temp', 'v': value})
                return 'notarget', False
            value = model.clamp_target(key, value)
            result = await self._ensure(unit, key, value)
            if result == APPLIED and key == 'heat':
                self._keep_heat(unit)
            return self._noted(result, [{'k': 'temp', 'v': value}], applied, failed)

        if setting == 'fan':
            if value == 'quiet':
                result = await self._ensure(unit, 'quiet', 1)
            else:
                result = await self._after_off(unit, 'quiet', 'fan', value)
            return self._noted(result, [{'k': 'fan', 'v': value}], applied, failed)

        if setting == 'flap':
            if value == 'swing':
                result = await self._ensure(unit, 'swing', 1)
            else:
                result = await self._after_off(unit, 'swing', 'louver', int(value))
            return self._noted(result, [{'k': 'flap', 'v': value}], applied, failed)

        if setting == 'mode':
            if not await self._out_of_frost(unit, applied, failed, 1):
                return 'noconf', bool(applied)
            result = await self._ensure(unit, 'mode', value)
            if result == FAILED:
                failed.append({'k': 'mode', 'v': value})
            elif result == APPLIED:
                applied[:] = [{'k': 'mode', 'v': value}]
            return ('noconf' if failed else None), bool(applied)

        if value:           # frost protection on: the mode heat, the heating target to give back later, then the attribute
            result = await self._ensure(unit, 'mode', 'heat')
            if result == APPLIED:
                applied.append({'k': 'mode', 'v': 'heat'})
            if result != FAILED:
                await self._read_kept(unit)
                result = await self._ensure(unit, 'frost', 1)
            if result == FAILED:
                failed.append({'k': 'frost', 'v': True})
            elif result == APPLIED:
                applied[:] = [{'k': 'frost', 'v': True}]
            return ('noconf' if failed else None), bool(applied)

        ok = await self._out_of_frost(unit, applied, failed, 1)     # frost protection off
        return (None if ok else 'noconf'), bool(applied)

    async def _after_off(self, unit, off_key, key, value):
        """Gives a value to the unit once another one is switched off: a fan speed after the quiet speed,
        a position of the louver after the swing."""
        known, first = unit.values.get(off_key) is not None, ALREADY
        if unit.values.get(off_key) != 0:
            first = await self._ensure(unit, off_key, 0)
            if first == FAILED and known:
                return FAILED
            # a unit that never gave this value got the command all the same, and the press goes on
        # the first command can have changed the value: after the quiet speed, the unit is on another speed than before
        second = await self._ensure(unit, key, value, force=first == APPLIED)
        if second == FAILED:
            return FAILED
        return APPLIED if APPLIED in (first, second) else ALREADY

    async def _out_of_frost(self, unit, applied, failed, tries):
        """Switches frost protection off, then gives the unit the heating target that the service kept: switched on
        through Zigbee, frost protection leaves that target at 16. False when the unit did not take one of the 2."""
        if unit.values.get('frost') != 1:
            return True
        if await self._ensure(unit, 'frost', 0, tries) == FAILED:
            failed.append({'k': 'mode', 'v': 'heat'})
            return False
        applied.append({'k': 'mode', 'v': 'heat'})
        kept = self.store.unit(unit.addr, self.clock())['kept_heat']
        if kept is None or unit.values.get('mode') != 'heat':
            return True
        if await self._ensure(unit, 'heat', kept, tries, force=True) == FAILED:
            failed.append({'k': 'temp', 'v': kept})
            return False
        applied.append({'k': 'temp', 'v': kept})
        return True

    def ask(self, addr):
        """"Ask now", the button of a unit that does not answer."""
        unit = self._unit(addr)
        if not self._can_talk(unit):
            raise Refused('unreachable')
        unit.round_wanted = True        # also during a round: its request left before the press
        unit.asking = True
        self._changed(unit, 'unit')
        self._wake(unit)

    def set_pages(self, count):
        """How many pages are open: with 1 or more, the rounds are closer together."""
        opened = count > self.pages
        self.pages = count
        if opened:
            loop = asyncio.get_running_loop()
            for unit in self.units.values():
                if loop.time() - unit.round_at >= self.t.round_min:
                    unit.round_wanted = True
                self._wake(unit)

    # ------------------------------------------------------------------ the history

    def _history(self, unit, line):
        now = self.clock()
        line['t'] = now
        self.store.add_history(unit.addr, line, now)
        self._unsaved = True
        self._flush_soon()
        self._changed(unit, 'hist')

    def _started_line(self, addr, now):
        """"The service started". A service that restarts several times in a row writes the line once."""
        history = self.store.unit(addr, now)['history']
        if history and history[0].get('ev') == 'started':
            history[0]['t'] = now
        else:
            self.store.add_history(addr, {'src': 'service', 'ev': 'started', 't': now}, now)
        self._unsaved = True

    def _note_elsewhere(self, unit):
        """After a round: a setting that differs from what the history last accounted for was changed elsewhere,
        with the remote control or the web page of Zigbee2MQTT, or the unit did not keep a command."""
        if unit.baseline is not None:
            items = _changes(unit.baseline, self._settings(unit))
            if items:
                log.info('%s: changed elsewhere: %s', unit.name, items)
                self._history(unit, {'src': 'elsewhere', 'c': items})
        self._rebase(unit)

    def _settings(self, unit):
        """The 4 settings of a unit for the history: model.view, without the mode and the target while the unit
        has not said whether frost protection is on. "heat" then "frost protection" would be a change that nobody made."""
        view = model.view(unit.values)
        if self._frost_unknown(unit):
            view['mode'] = view['temp'] = None
        return view

    def _rebase(self, unit, keys=('mode', 'temp', 'fan', 'flap')):
        """The history now accounts for these settings as the unit holds them. A setting that the service
        does not have keeps what the history last knew of it."""
        view = self._settings(unit)
        if unit.baseline is None:
            unit.baseline = dict.fromkeys(view)
        for key in keys:
            if view[key] is not None or key == 'temp':
                unit.baseline[key] = view[key]

    def _flush_soon(self):
        asyncio.get_running_loop().call_soon(self._flush)

    def _flush(self):
        """Writes the data file when something changed. A save that the disk refused is tried again by the workers,
        1 time per tick: without it, what changed would wait for the next change, which can be hours away."""
        if not self._unsaved:
            return
        now = asyncio.get_running_loop().time()
        if now < self._save_after:
            return                  # the disk refused a moment ago
        if self.store.save_quietly():
            self._unsaved = False
        else:
            self._save_after = now + self.t.tick

    # ------------------------------------------------------------------ the schedule

    def _due(self, unit):
        """The entries of the unit whose time has come and that are not finished: a list of (time, entry)."""
        now = self.clock()
        data = self.store.unit(unit.addr, now)
        return schedule.occurrences(data, self.config.tz, data['handled'], now)

    def _late_limit(self):
        """How long an entry waits. With "never", it still gets the time of 2 rounds and 2 commands."""
        return None if self.config.late is None else max(self.config.late, 4 * self.t.answer)

    def _drop_late(self, unit):
        """Drops the entries that waited too long, and says so in the history."""
        limit = self._late_limit()
        if limit is None:
            return
        now = self.clock()
        data = self.store.unit(unit.addr, now)
        old = schedule.occurrences(data, self.config.tz, data['handled'], now - limit)
        if not old:
            return
        minutes = round(limit / 60)
        log.warning('%s: %d schedule entries are more than %d minutes late: dropped', unit.name, len(old), minutes)
        if len(old) <= LATE_LINES:
            for _t, entry in old:
                self._history(unit, {'src': 'schedule', 'at': [entry['time']], 'c': schedule.wanted([entry]), 'res': 'late', 'lim': minutes})
        else:
            self._history(unit, {'src': 'schedule', 'n': len(old), 'res': 'late', 'lim': minutes})
        data['handled'] = old[-1][0]
        self._unsaved = True
        self._flush_soon()
        self._changed(unit, 'sched')

    async def _run_entries(self, unit):
        """Handles the entries of the unit whose time has come. False when they still wait, because the unit is silent."""
        unit.busy = True
        applied, line = [], {'src': 'schedule'}
        try:
            return await self._entries(unit, applied, line)
        except (_Silent, _Abort):
            if applied:         # what the unit took before it went silent: the entries wait for the rest
                self._history(unit, {**line, 'c': applied})
                self._rebase(unit, ('mode', 'temp'))
            return False
        finally:
            unit.busy = False

    async def _entries(self, unit, applied, line):
        """`applied` gets the settings that the unit took, as the commands go. `line` gets what every history line
        of these entries holds: their times, and whether they are late."""
        if not await self._checked_round(unit):
            return False
        self._note_elsewhere(unit)
        now = self.clock()
        due = self._due(unit)
        if not due:
            return True
        values = unit.values
        if self._frost_unknown(unit):
            # an entry sent now could switch off a unit that protects the house from frost: the entries wait,
            # as for a unit that does not answer, until a round brings the value
            if not unit.frost_wait:
                unit.frost_wait = True
                log.warning('%s does not say whether frost protection is on: its schedule entries wait', unit.name)
            return False
        unit.frost_wait = False
        # copies: a person can change an entry on the page while its commands are sent
        entries, last = [dict(entry) for _t, entry in due], due[-1][0]
        line['at'] = [entry['time'] for entry in entries]
        if now - due[0][0] > self.t.late_label:
            line['late'] = True
        asked = schedule.wanted(entries)

        failed, sent = [], False
        if model.frost_on(values):
            if self.config.frost_pauses:
                self._finish(unit, last, [{**line, 'c': asked, 'res': 'frost'}])
                return True
            sent = await self._out_of_frost(unit, applied, failed, ENTRY_TRIES)

        mode, target_key, target = schedule.folded(entries, values.get('mode'))
        if mode is not None and not failed:
            result = await self._ensure(unit, 'mode', mode, ENTRY_TRIES)
            if result == FAILED:
                failed.append({'k': 'mode', 'v': mode})
            elif result == APPLIED:
                sent = True
                applied[:] = [{'k': 'mode', 'v': mode}]
        if sent and not failed:
            # the unit now uses the target of its new mode: a round reads it before the target of the entry is compared
            if not await self._checked_round(unit):
                raise _Silent
            mode, target_key, target = schedule.folded(entries, values.get('mode'))
        if target_key is not None and not failed:
            result = await self._ensure(unit, target_key, target, ENTRY_TRIES)
            if result == FAILED:
                failed.append({'k': 'temp', 'v': target})
            elif result == APPLIED:
                sent = True
                applied[:] = [item for item in applied if item['k'] != 'temp'] + [{'k': 'temp', 'v': target}]
                if target_key == 'heat':
                    self._keep_heat(unit)

        lines = []
        if applied:
            lines.append({**line, 'c': list(applied)})
        if failed:
            lines.append({**line, 'c': failed, 'res': 'noconf'})
        if not lines:
            no_target = target_key is None and mode is None and any(entry['target'] is not None for entry in entries)
            lines.append({**line, 'c': asked, 'res': 'notarget' if no_target else 'already'})
        applied.clear()
        self._finish(unit, last, lines)
        return True

    def _finish(self, unit, last, lines):
        """The entries up to the time `last` are finished: writes their lines, and stores the time."""
        for line in lines:
            log.info('%s: schedule %s: %s', unit.name, ' + '.join(line.get('at', [])), line.get('res') or line['c'])
            self._history(unit, line)
        self._rebase(unit, ('mode', 'temp'))
        data = self.store.unit(unit.addr, self.clock())
        data['handled'] = max(data['handled'], last)
        self._unsaved = True
        self._flush_soon()
        self._changed(unit, 'sched')

    # ----- changes of the schedule made on the page. Each is on the disk before the page gets its answer.

    def _edit(self, addr, edit):
        unit = self._unit(addr)
        now = self.clock()
        try:
            self.store.change(lambda _data: edit(self.store.unit(addr, now), now))
        except schedule.EntryError as error:
            raise self._refusal(error) from None
        except StoreError as error:
            log.error('a change of the schedule was not written: %s', error)
            raise Refused('storage', 507) from None
        self._unsaved = False       # the change wrote the whole file
        self._changed(unit, 'sched')
        self._wake(unit)

    @staticmethod
    def _refusal(error):
        return Refused(error.args[0], 400 if error.args[0] == 'invalid' else 409)

    def _checked(self, fields):
        try:
            return schedule.checked(fields)
        except schedule.EntryError as error:
            raise self._refusal(error) from None

    @staticmethod
    def _entry(data, entry_id):
        for entry in data['entries']:
            if entry['id'] == entry_id:
                return entry
        raise Refused('unknown_entry', 404)

    def entry_add(self, addr, fields):
        entry = self._checked(fields)

        def edit(data, now):
            if any(old['on'] and all(old[key] == entry[key] for key in entry) for old in data['entries']):
                return      # the page sends a new entry again when the answer to its first request was lost: 1 entry
            if len(data['entries']) >= schedule.ENTRIES_MAX:
                raise schedule.EntryError('full')
            if schedule.clashes(data['entries'], entry):
                raise schedule.EntryError('clash')
            data['entries'].append({**entry, 'id': self.store.next_id(), 'on': True, 'since': now})
        self._edit(addr, edit)

    def entry_update(self, addr, entry_id, fields):
        entry = self._checked(fields)

        def edit(data, now):
            old = self._entry(data, entry_id)
            if schedule.clashes(data['entries'], entry, but=entry_id):
                raise schedule.EntryError('clash')
            old.update(entry, since=now)
        self._edit(addr, edit)

    def entry_switch(self, addr, entry_id, on):
        def edit(data, now):
            entry = self._entry(data, entry_id)
            if on and not entry['on']:
                entry['since'] = now
            entry['on'] = on
        self._edit(addr, edit)

    def entry_delete(self, addr, entry_id):
        def edit(data, now):
            data['entries'].remove(self._entry(data, entry_id))
        self._edit(addr, edit)

    def schedule_switch(self, addr, on):
        def edit(data, now):
            if on and not data['sched_on']:
                data['sched_since'] = now
            data['sched_on'] = on
        self._edit(addr, edit)

    # ------------------------------------------------------------------ what the pages show

    def _unit(self, addr):
        unit = self.units.get(addr)
        if unit is None:
            raise Refused('unknown_unit', 404)
        return unit

    def _changed(self, unit, kind):
        if kind == 'unit':
            unit.rev += 1
        elif kind == 'sched':
            unit.sched_rev += 1
        self._notify(kind, unit.addr)

    def _notify(self, kind, addr):
        for listener in self.listeners:
            listener(kind, addr)

    def _local(self, t):
        moment = datetime.datetime.fromtimestamp(t, self.config.tz)
        return {'t': t, 'date': moment.strftime('%Y-%m-%d'), 'hm': moment.strftime('%H:%M'), 'dow': moment.weekday()}

    def order(self):
        return [unit.addr for unit in sorted(self.units.values(), key=lambda u: (u.name.lower(), u.addr))]

    def hub_state(self):
        return {'link': 'ok' if self.ready else 'down', 'order': self.order(), 'now': self._local(self.clock())}

    def unit_state(self, addr):
        unit = self._unit(addr)
        values, shown = unit.values, model.view(unit.values)
        kept = self.store.unit(addr, self.clock())['kept_heat']
        return {
            'addr': unit.addr, 'name': unit.name, 'rev': unit.rev,
            'mode': values.get('mode'), 'frost': None if values.get('frost') is None else model.frost_on(values),
            'heat': values.get('heat'), 'cool': values.get('cool'), 'local': values.get('local'), 'kept': kept,
            'fan': shown['fan'], 'flap': shown['flap'],
            'lqi': unit.lqi, 'last': unit.last, 'marked': unit.marked, 'asking': unit.asking,
            'sending': [[setting, value] for setting, value in unit.sending.items()], 'present': unit.present,
        }

    def sched_state(self, addr):
        unit = self._unit(addr)
        now = self.clock()
        data = self.store.unit(addr, now)
        entries = sorted(data['entries'], key=lambda e: (e['time'], e['id']))
        following = schedule.following(data, self.config.tz, now)
        due = schedule.occurrences(data, self.config.tz, data['handled'], now)
        waiting = None
        if due and now - due[0][0] > 2 * self.t.tick:
            waiting = {'at': [entry['time'] for _t, entry in due], 'c': schedule.wanted([entry for _t, entry in due])}
        return {
            'addr': addr, 'rev': unit.sched_rev, 'on': data['sched_on'],
            'entries': [{k: e[k] for k in ('id', 'time', 'days', 'mode', 'target', 'on')} for e in entries],
            'next': None if following is None else {**self._local(following[0]), 'time': following[1]['time'], 'c': schedule.wanted([following[1]])},
            'waiting': waiting,
        }

    def hist_state(self, addr):
        self._unit(addr)
        history = self.store.unit(addr, self.clock())['history']
        return {'addr': addr, 'items': [{**line, **self._local(line['t'])} for line in history]}

    def snapshot(self):
        """Everything that a page shows."""
        order = self.order()
        return {'hub': self.hub_state(), 'units': [self.unit_state(a) for a in order],
                'scheds': [self.sched_state(a) for a in order], 'hists': [self.hist_state(a) for a in order]}
