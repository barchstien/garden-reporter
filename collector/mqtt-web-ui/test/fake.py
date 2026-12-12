"""Plays Zigbee2MQTT and the heat pumps, for the tests. No test uses the real ones.

Bridge answers the messages that the service publishes, as Zigbee2MQTT 2.14.4 does with the module GW003-AS-IN-TE-FC
(MESSAGES.md gives the sources):

- A publication of a unit is everything that Zigbee2MQTT remembers of it (`cache`), not only what changed.
  Zigbee2MQTT remembers a value from the moment the unit gave it, not from the moment the service asked for it.
- A request (<name>/get, or an attribute read with `state_property`) brings 1 publication when the unit answers,
  and nothing when it refuses or has no power.
- A command of a property that Zigbee2MQTT knows (system_mode, a target, fan_mode, quiet_fan, swing_mode,
  ac_louver_position) brings 1 publication with the value that was sent, once the unit acknowledged it.
- An attribute write brings no publication.
- A unit sends 3 values by itself when they change: the mode, the cooling target and the measured temperature.

FakeUnit is a heat pump: what it holds, and how it misbehaves on demand.

Bridge knows neither MQTT nor the service. It gets each message through message(), and gives what Zigbee2MQTT
would publish to the function `publish(topic, payload, retain)` after a delay, through `later(seconds, function)`.
"""
import copy

MODEL = 'GW003-AS-IN-TE-FC'
LOUVERS = {'quarter_open': 1, 'half_open': 2, 'three_quarters_open': 3, 'fully_open': 4}
# attribute number -> (the field of FakeUnit, the cluster)
ATTRIBUTES = {17019: ('frost', 'hvacThermostat'), 17012: ('swing', 'hvacThermostat'), 17011: ('louver', 'hvacThermostat'),
              4096: ('quiet', 'hvacFanCtrl')}
# property of Zigbee2MQTT -> the field of FakeUnit
PROPERTIES = {'system_mode': 'mode', 'local_temperature': 'local', 'occupied_heating_setpoint': 'heat',
              'occupied_cooling_setpoint': 'cool', 'fan_mode': 'fan'}
REPORTED = ('system_mode', 'occupied_cooling_setpoint', 'local_temperature')    # what a unit sends by itself


class FakeUnit:
    def __init__(self, addr, name, **held):
        self.addr, self.name = addr, name
        # what the unit holds
        self.mode, self.local, self.heat, self.cool, self.fan = 'heat', 20.5, 20.0, 24.0, 'auto'
        self.frost, self.swing, self.louver, self.quiet = 0, 1, 1, 0
        for key, value in held.items():
            if not hasattr(self, key):
                raise AttributeError(key)
            setattr(self, key, value)
        # how it misbehaves
        self.powered = True         # False: no power, it answers nothing
        self.refused = set()        # the properties and the attribute numbers that it refuses to give
        self.deaf = set()           # the properties (or 'frost') whose commands it does not take: no acknowledgement
        self.forgets = set()        # the properties (or 'frost') whose commands it acknowledges and does not keep
        self.lose = 0               # the radio loses this many of the next messages sent to it
        self.lqi = 200
        self.cache = {}             # what Zigbee2MQTT remembers of the unit

    def remember_all(self):
        """Zigbee2MQTT ran for a while with this unit: it remembers the properties that it knows."""
        for prop, field in PROPERTIES.items():
            self.cache[prop] = getattr(self, field)


class Bridge:
    DELAY = 0.2         # seconds between a message of the service and the publication that answers it

    def __init__(self, publish, later, base='zigbee2mqtt'):
        self._publish, self._later, self.base = publish, later, base
        self.units = {}             # name -> FakeUnit
        self.others = [             # 2 devices that are not units: the service must leave them out
            {'ieee_address': '0x00124b0000000000', 'friendly_name': 'Coordinator', 'type': 'Coordinator'},
            {'ieee_address': '0x00158d0000000001', 'friendly_name': 'A lamp', 'type': 'Router',
             'definition': {'model': 'LED1545G12', 'vendor': 'IKEA'}},
        ]
        self.running = False
        self.got = []               # (topic, payload) of each message received, for the tests

    def add(self, unit):
        self.units[unit.name] = unit
        return unit

    # ----- what Zigbee2MQTT publishes by itself

    def devices(self):
        return self.others + [
            {'ieee_address': unit.addr, 'friendly_name': unit.name, 'type': 'Router', 'disabled': False,
             'definition': {'model': MODEL, 'vendor': 'Atlantic Group'}} for unit in self.units.values()]

    def start(self, cached=True):
        """Zigbee2MQTT starts: it says so, gives the list of the devices, then what it remembers of each unit."""
        self.running = True
        self._publish(f'{self.base}/bridge/state', {'state': 'online'}, True)
        self._publish(f'{self.base}/bridge/devices', self.devices(), True)
        if cached:
            for unit in self.units.values():
                if unit.cache:
                    self.publication(unit)

    def stop(self):
        self.running = False
        self._publish(f'{self.base}/bridge/state', {'state': 'offline'}, True)

    def announce(self):
        """The list of the devices changed: a unit was added, renamed or removed."""
        self._publish(f'{self.base}/bridge/devices', self.devices(), True)

    def publication(self, unit):
        self._publish(f'{self.base}/{unit.name}', dict(copy.deepcopy(unit.cache), linkquality=unit.lqi), False)

    def remote(self, unit, **held):
        """A person uses the remote control of the unit. The unit sends by itself only 3 of its values."""
        told = False
        for field, value in held.items():
            setattr(unit, field, value)
            prop = {v: k for k, v in PROPERTIES.items()}.get(field)
            if prop in REPORTED:
                unit.cache[prop] = value
                told = True
        if told and unit.powered and self.running:
            self.publication(unit)

    # ----- what the service publishes

    def message(self, topic, payload):
        """A message published to a topic of Zigbee2MQTT."""
        self.got.append((topic, copy.deepcopy(payload)))
        if not self.running or not topic.startswith(self.base + '/') or not isinstance(payload, dict):
            return
        name, _, kind = topic[len(self.base) + 1:].rpartition('/')
        unit = self.units.get(name)
        if unit is None or kind not in ('get', 'set'):
            return
        if unit.lose > 0:
            unit.lose -= 1
            return
        if not unit.powered:
            return
        for key, value in payload.items():          # Zigbee2MQTT handles the keys of 1 message one after the other
            before = (unit.mode, unit.cool)
            learned = self._get(unit, key) if kind == 'get' else self._set(unit, key, value)
            if learned is not None:
                self._later(self.DELAY, lambda learned=learned: self._answer(unit, learned))
                if (unit.mode, unit.cool) != before:
                    self._later(2 * self.DELAY, lambda: self._answer(unit, {}))     # the unit also sends the new value by itself

    def _answer(self, unit, learned):
        """The answer of the unit comes: Zigbee2MQTT remembers what it holds, and publishes the unit."""
        if self.running and unit.powered:
            unit.cache.update(learned)
            self.publication(unit)

    def _get(self, unit, key):
        """What the answer of the unit will hold, or None when the unit gives no answer."""
        if key not in PROPERTIES or key in unit.refused:
            return None
        return {key: getattr(unit, PROPERTIES[key])}

    def _set(self, unit, key, value):
        """What Zigbee2MQTT will remember and publish once the unit answered, or None when it then publishes nothing."""
        if key == 'read':
            number = value['attributes'][0]
            field, cluster = ATTRIBUTES.get(number, (None, None))
            if field is None or value['cluster'] != cluster or number in unit.refused or value['options'] != {'manufacturerCode': 4699}:
                return None
            if 'state_property' not in value:
                return None         # the answer then goes to the log of Zigbee2MQTT only
            return {value['state_property']: {str(number): getattr(unit, field)}}
        if key == 'write':
            (number, written), = value['payload'].items()
            if int(number) != 17019 or value['cluster'] != 'hvacThermostat' or written['type'] != 48 or value['options'] != {'manufacturerCode': 4699}:
                return None
            if not {'frost'} & (unit.deaf | unit.forgets) and unit.mode == 'heat':
                self._frost(unit, written['value'])
            return None             # an attribute write brings no publication
        if key in unit.deaf:
            return None
        kept = key not in unit.forgets
        if key in ('system_mode', 'occupied_heating_setpoint', 'occupied_cooling_setpoint', 'fan_mode'):
            if kept:
                setattr(unit, PROPERTIES[key], value)
                if key == 'system_mode' and value != 'heat':
                    unit.frost = 0
        elif key == 'quiet_fan':
            if kept and unit.quiet != int(value):
                unit.quiet = int(value)
                if not value:
                    unit.fan = 'low'            # after the quiet speed, the unit is on a speed that it chooses
        elif key == 'swing_mode':
            if kept:
                unit.swing = 1 if value == 'on' else 0
        elif key == 'ac_louver_position':
            if kept:
                unit.louver = LOUVERS[value]
        else:
            return None
        return {key: value}

    @staticmethod
    def _frost(unit, value):
        """Frost protection, as the Living Room unit does it: switched on through Zigbee, it makes
        the heating target read 16, and the target stays at 16 when it is switched off."""
        if value and not unit.frost:
            unit.heat = 16.0
        unit.frost = 1 if value else 0
