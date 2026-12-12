"""The values of a unit, and the messages that the service exchanges with Zigbee2MQTT for them.

MESSAGES.md describes these messages. Nothing here keeps a state: the functions translate.

The service names each value of a unit with a short key:
  mode    system_mode                 off, heat, cool, dry, fan_only, auto
  local   local_temperature           the temperature that the unit measures
  heat    occupied_heating_setpoint   the heating target
  cool    occupied_cooling_setpoint   the cooling target, also used by the mode dry
  fan     fan_mode                    auto, low, medium, high
  frost   attribute 17019             frost protection: 1 on, 0 off
  swing   attribute 17012             1 on, 0 off
  louver  attribute 17011             the position of the louver, 1 (high) to 4 (low)
  quiet   attribute 4096              the quiet fan speed: 1 on, 0 off
The first 5 are properties that Zigbee2MQTT knows. The last 4 are attributes that the service reads by their number.
"""
import math
import re

MODEL = 'GW003-AS-IN-TE-FC'         # the Zigbee module of the heat pumps: a device of this model is a unit
ADDRESS = re.compile(r'0x[0-9a-f]{16}')     # a Zigbee address, as Zigbee2MQTT writes it
MAKER = 4699                        # the code of the maker of the module, 0x125b

MODES = ('off', 'heat', 'cool', 'dry', 'fan_only')      # the modes that the page offers
MODES_SEEN = MODES + ('auto',)                          # auto is shown, never offered
FAN_MODES = ('auto', 'low', 'medium', 'high')
FAN_SPEEDS = ('auto', 'quiet', 'low', 'medium', 'high')     # on the page, quiet is a fan speed
FLAPS = ('swing', '1', '2', '3', '4')                       # on the page: the air direction
LOUVERS = {1: 'quarter_open', 2: 'half_open', 3: 'three_quarters_open', 4: 'fully_open'}
FROST_TARGET = 10.0                 # what the page shows as the target while frost protection is on
TARGET_MAX = 30.0
TARGET_MIN = {'heat': 16.0, 'cool': 18.0}

PROPERTY = {'mode': 'system_mode', 'local': 'local_temperature', 'heat': 'occupied_heating_setpoint',
            'cool': 'occupied_cooling_setpoint', 'fan': 'fan_mode'}
# key: (cluster, number of the attribute, property under which Zigbee2MQTT publishes the answer of the attribute read)
ATTRIBUTE = {'frost': ('hvacThermostat', 17019, 'web_ui_frost'), 'swing': ('hvacThermostat', 17012, 'web_ui_swing'),
             'louver': ('hvacThermostat', 17011, 'web_ui_louver'), 'quiet': ('hvacFanCtrl', 4096, 'web_ui_quiet')}
FROST_TYPE = 48                     # the data type of attribute 17019: enum8
KEYS = tuple(PROPERTY) + tuple(ATTRIBUTE)
READ_BACK = tuple(ATTRIBUTE)        # a command for one of these is confirmed by an attribute read, not by Zigbee2MQTT


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:       # a whole number of more than 308 digits
        return None
    return value if math.isfinite(value) else None


def _attribute_value(value):
    """The answer of an attribute read is an object with 1 member, such as {"17019": 1}."""
    if isinstance(value, dict) and len(value) == 1:
        value = next(iter(value.values()))
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def parse(payload):
    """The values that a publication holds, by key. A value that is missing or not understood is left out."""
    found = {}
    if not isinstance(payload, dict):
        return found
    mode = payload.get(PROPERTY['mode'])
    if isinstance(mode, str) and mode in MODES_SEEN:
        found['mode'] = mode
    fan = payload.get(PROPERTY['fan'])
    if isinstance(fan, str) and fan.lower() in FAN_MODES:
        found['fan'] = fan.lower()
    for key in ('local', 'heat', 'cool'):
        number = _number(payload.get(PROPERTY[key]))
        if number is not None and -50 <= number <= 100:
            found[key] = number
    for key, (_cluster, _number_of, name) in ATTRIBUTE.items():
        number = _attribute_value(payload.get(name))
        if number is not None and (1 <= number <= 4 if key == 'louver' else number in (0, 1)):
            found[key] = number
    return found


def link_quality(payload):
    value = payload.get('linkquality') if isinstance(payload, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255 else None


def request(key):
    """The request that asks a unit for 1 value: ('get' or 'set', the message)."""
    if key in PROPERTY:
        return 'get', {PROPERTY[key]: ''}
    cluster, number, name = ATTRIBUTE[key]
    return 'set', {'read': {'cluster': cluster, 'attributes': [number], 'options': {'manufacturerCode': MAKER}, 'state_property': name}}


def command(key, value):
    """The message, published to <name>/set, that gives 1 value to a unit."""
    if key in PROPERTY:
        return {PROPERTY[key]: value}
    if key == 'frost':
        cluster, number, _name = ATTRIBUTE[key]
        return {'write': {'cluster': cluster, 'payload': {str(number): {'value': value, 'type': FROST_TYPE}}, 'options': {'manufacturerCode': MAKER}}}
    if key == 'swing':
        return {'swing_mode': 'on' if value else 'off'}
    if key == 'louver':
        return {'ac_louver_position': LOUVERS[value]}
    if key == 'quiet':
        return {'quiet_fan': bool(value)}
    raise KeyError(key)


def same(a, b):
    """Whether 2 values of 1 key are the same. Targets are numbers with halves: 20 and 20.0 are the same."""
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < 0.01
    return a == b


def round_keys(mode):
    """The values asked in a round after the mode, in order. The target is the one of the present mode."""
    target = {'heat': ['heat'], 'cool': ['cool'], 'dry': ['cool']}.get(mode, [])
    return ['local', 'fan'] + target + ['frost', 'swing', 'louver', 'quiet']


def target_key(mode):
    """The key of the target that the unit uses in this mode, or None when the mode has no target to change."""
    return {'heat': 'heat', 'cool': 'cool', 'dry': 'cool'}.get(mode)


def frost_on(values):
    """Frost protection is on when the unit says so and heats: it is a function of the mode heat."""
    return values.get('frost') == 1 and values.get('mode') == 'heat'


def clamp_target(key, value):
    return min(TARGET_MAX, max(TARGET_MIN[key], value))


def view(values):
    """The 4 settings of a unit as the page shows them, from its values. None: the service did not get it.

    mode  the mode, or 'frost' while frost protection is on
    temp  the target of the present mode; 10 in frost protection; None in the modes that have no target to change
    fan   quiet when the quiet speed is on, else the fan speed
    flap  swing when the swing is on, else the position of the louver, '1' to '4'
    """
    mode = values.get('mode')
    if frost_on(values):
        shown, temp = 'frost', FROST_TARGET
    else:
        shown, temp = mode, values.get(target_key(mode)) if target_key(mode) else None
    quiet, swing, louver = values.get('quiet'), values.get('swing'), values.get('louver')
    fan = 'quiet' if quiet == 1 else values.get('fan')
    flap = 'swing' if swing == 1 else (str(louver) if louver is not None else None)
    return {'mode': shown, 'temp': temp, 'fan': fan, 'flap': flap}


def units_of(devices, allowed=None):
    """The units of the list that Zigbee2MQTT publishes to bridge/devices: {Zigbee address: name}."""
    units = {}
    if not isinstance(devices, list):
        return units
    for device in devices:
        if not isinstance(device, dict) or device.get('disabled'):
            continue
        definition = device.get('definition')
        addr, name = device.get('ieee_address'), device.get('friendly_name')
        if not isinstance(definition, dict) or definition.get('model') != MODEL:
            continue
        if not isinstance(addr, str) or not isinstance(name, str) or not name or any(c in name for c in '+#\0'):
            continue        # '+' and '#' in a topic mean "any": such a name is not followed
        addr = addr.lower()
        try:
            name.encode('utf-8')
        except UnicodeEncodeError:
            continue        # a name that no topic and no file can carry
        if not ADDRESS.fullmatch(addr):
            continue
        if allowed is None or addr in allowed:
            units[addr] = name
    return units
