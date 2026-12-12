"""What the tests of the logic share: a clock that jumps, and the Hub of the service wired to the fake Zigbee2MQTT.

These tests run the real hub.py, model.py, schedule.py and store.py. They use neither MQTT nor HTTP: Rig stands
in the place of mqtt.py and of Mosquitto, and gives the Hub what fake.Bridge publishes.
"""
import asyncio
import datetime
import functools
import pathlib
import tempfile
import time
import zoneinfo

import fake
from service import config as configuration
from service import hub as hubs
from service import store as stores

PARIS = zoneinfo.ZoneInfo('Europe/Paris')
MONDAY = datetime.datetime(2026, 11, 30, 6, 0, tzinfo=PARIS)        # when a Rig starts, unless a test says otherwise
LIVING, STAIRS = '0x54f283fffe01f3e3', '0xe40a75fffe7243a6'
BASE = 'zigbee2mqtt/'


class VirtualLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock jumps to the next timer when nothing else is left to run: an hour of waiting takes no time."""

    def __init__(self):
        super().__init__()
        self._virtual = 0.0
        self._real_start = time.monotonic()

    def time(self):
        return self._virtual

    def _run_once(self):
        if time.monotonic() - self._real_start > 60:
            raise RuntimeError('the test runs for more than 60 real seconds')
        if not self._ready:
            times = [handle.when() for handle in self._scheduled if not handle.cancelled()]
            if not times:
                raise RuntimeError('nothing is left to run: the test waits for something that never comes')
            self._virtual = max(self._virtual, min(times))
        super()._run_once()


def brief(line):
    """A line of the history in a few words, for the comparisons: "schedule 06:30 mode=heat temp=21.0 late"."""
    if 'ev' in line:
        return f"{line['src']} {line['ev']}"
    words = [line['src']]
    if 'at' in line:
        words.append('+'.join(line['at']))
    if 'n' in line:
        words.append(f"n={line['n']}")
    words += [f"{item['k']}={item['v']}" for item in line.get('c', [])]
    if line.get('late'):
        words.append('late')
    if line.get('res'):
        words.append('!' + line['res'])
    return ' '.join(words)


class Rig:
    """The Hub, its data file in `folder`, 2 fake units, and a fake Mosquitto that keeps the retained messages."""

    made = []       # the rigs of the test that runs

    def __init__(self, folder, at=MONDAY, late=120, frost_pauses=True, only=None):
        Rig.made.append(self)
        self.loop = asyncio.get_running_loop()
        self._epoch = at.timestamp() - self.loop.time()
        self.config = configuration.Config(
            tz=PARIS, mqtt_host='nowhere', mqtt_port=1883, units=only, late=None if late < 0 else late * 60.0,
            frost_pauses=frost_pauses, page_hosts=frozenset(), data_dir=pathlib.Path(folder), port=0, timings=configuration.Timings())
        self.store = stores.Store(pathlib.Path(folder) / 'mqtt-web-ui.json')
        self.loaded = self.store.load()
        self.bridge = fake.Bridge(self._published, self.loop.call_later)
        self.living = self.bridge.add(fake.FakeUnit(LIVING, 'Living Room Heat Pump'))
        self.stairs = self.bridge.add(fake.FakeUnit(STAIRS, 'Up The Stairs Heat Pump', mode='off', local=18.5, heat=19.0, fan='low', swing=0, louver=2))
        self.up = False             # whether the service is connected to Mosquitto
        self.retained = {}          # what Mosquitto keeps: topic -> payload
        self.sent = []              # (name of the unit, 'get' or 'set', message) of each message that the Hub published
        self.changes = []           # (kind, address) of each change that the Hub announced to the pages
        self.hub = hubs.Hub(self.config, self.store, self, self.clock)
        self.hub.listeners.append(lambda kind, addr: self.changes.append((kind, addr)))
        self.task = asyncio.create_task(self.hub.run())

    # ----- the clock

    def clock(self):
        return self._epoch + self.loop.time()

    def local(self):
        return datetime.datetime.fromtimestamp(self.clock(), PARIS)

    async def until(self, hm):
        """Waits until this time of the day, "06:31" or "06:31:20.5", today or else tomorrow."""
        parts = hm.split(':')
        now = self.local()
        then = now.replace(hour=int(parts[0]), minute=int(parts[1]), second=0, microsecond=0)
        then += datetime.timedelta(seconds=float(parts[2]) if len(parts) > 2 else 0)
        if then <= now:
            then += datetime.timedelta(days=1)
        await asyncio.sleep(then.timestamp() - now.timestamp())

    # ----- the place of mqtt.py and of Mosquitto

    async def publish(self, topic, message):
        if not self.up:
            raise hubs.LinkDown
        name, _, kind = topic[len(BASE):].rpartition('/')
        self.sent.append((name, kind, message))
        self.bridge.message(topic, message)

    def _published(self, topic, payload, retain):
        if retain:
            self.retained[topic] = payload
        if self.up:
            self._deliver(topic, payload, False)

    def _deliver(self, topic, payload, retained):
        if topic == BASE + 'bridge/state':
            self.hub.bridge_state(payload.get('state'), retained)
        elif topic == BASE + 'bridge/devices':
            self.hub.devices(payload)
        else:
            unit = self.hub.names().get(topic[len(BASE):])
            if unit is not None:
                self.hub.publication(unit, payload)

    def connect(self):
        """The service connects to Mosquitto, and gets what Mosquitto kept."""
        self.up = True
        self.hub.link_up()
        for topic, payload in list(self.retained.items()):
            self._deliver(topic, payload, True)

    def disconnect(self):
        self.up = False
        self.hub.link_down()

    async def start(self):
        """Zigbee2MQTT runs, the service connects, and each unit that has power answers its first round."""
        self.bridge.start()
        self.connect()
        await asyncio.sleep(5)
        self.sent.clear()

    # ----- what the tests look at

    def asked(self, unit):
        """The messages that the Hub published for a unit, each in a few words: "get system_mode", "read 17019", "set fan_mode=low"."""
        words = []
        for name, kind, message in self.sent:
            if name != unit.name:
                continue
            (key, value), = message.items()
            if kind == 'get':
                words.append(f'get {key}')
            elif key == 'read':
                words.append(f"read {value['attributes'][0]}")
            elif key == 'write':
                (number, written), = value['payload'].items()
                words.append(f"write {number}={written['value']}")
            else:
                words.append(f'set {key}={value}')
        return words

    def state(self, unit):
        return self.hub.unit_state(unit.addr)

    def schedule(self, unit):
        return self.hub.sched_state(unit.addr)

    def history(self, unit):
        """The history of a unit, the oldest line first."""
        return [brief(line) for line in reversed(self.hub.hist_state(unit.addr)['items'])]

    def stop(self):
        self.task.cancel()


ROUND_HEAT = ['get system_mode', 'get local_temperature', 'get fan_mode', 'get occupied_heating_setpoint',
              'read 17019', 'read 17012', 'read 17011', 'read 4096']
ROUND_COOL = [word.replace('heating', 'cooling') for word in ROUND_HEAT]
ROUND_OFF = [word for word in ROUND_HEAT if 'setpoint' not in word]


def virtual(test=None, **options):
    """Runs an async test with a Rig, on a loop whose clock jumps. The options are those of Rig."""
    def decorate(test):
        @functools.wraps(test)
        def run(self):
            loop = VirtualLoop()
            asyncio.set_event_loop(loop)

            async def main(folder):
                Rig.made = []
                try:
                    await test(self, Rig(folder, **options))
                    await asyncio.sleep(0)
                    for rig in Rig.made:
                        if rig.task.done() and not rig.task.cancelled():
                            rig.task.result()       # a worker that failed fails the test
                finally:
                    for rig in Rig.made:
                        rig.stop()

            try:
                with tempfile.TemporaryDirectory() as folder:
                    loop.run_until_complete(main(folder))
            finally:
                tasks = asyncio.all_tasks(loop)
                for task in tasks:
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
                asyncio.set_event_loop(None)
                loop.close()
        return run
    return decorate(test) if test is not None else decorate
