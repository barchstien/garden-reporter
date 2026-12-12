"""What the service reads from its environment, and the delays of the design.

The variables are set in collector/compose.yaml:
  TZ          the time zone of the schedule, for example Europe/Paris. Required: the service stops without it.
  MQTT_URL    the address of Mosquitto. Default: mqtt://mosquitto:1883
  UNITS       the Zigbee addresses of the units that the service may follow and command, separated by commas or spaces.
              Not set or empty: every unit.
  SCHEDULE_LATE_MINUTES     how long a schedule entry that could not be sent waits, in minutes. Default 120.
                            Under 1: 1 minute. A negative number: no limit.
  SCHEDULE_PAUSED_BY_FROST  "yes" (default): the schedule of a unit is paused while its frost protection is on. "no": an entry ends it.
  PAGE_HOSTS  more host names under which browsers may open the page, separated by commas or spaces. An IP address
              and a name without a dot are always accepted.
For the tests only:
  TIME_SCALE  multiplies every delay below, and the wait of a late schedule entry. Default: 1
The service writes its data file in /data and serves the page on port 8090: compose.yaml chooses the volume and the published port.
"""
import dataclasses
import math
import os
import pathlib
import re
import urllib.parse
import zoneinfo


class ConfigError(Exception):
    """The environment of the service is not usable."""


@dataclasses.dataclass(frozen=True)
class Timings:
    """The delays of the design, in seconds. RULES.md, MESSAGES.md and FAILURES.md say what each one is for."""
    answer: float = 15.0        # wait for the answer to the first request of a round, and for the confirmation of a command
    value: float = 5.0          # wait for the answer to each other request of a round
    readback: float = 2.0       # between a command that Zigbee2MQTT does not confirm and the attribute read that confirms it
    reread: float = 7.0         # second attribute read, counted from the command, when the first one did not show the new value
    round_open: float = 60.0    # between 2 rounds of a unit while a page is open
    round_idle: float = 300.0   # between 2 rounds of a unit while no page is open
    round_min: float = 10.0     # a page that opens starts no round of a unit whose last round started less than this ago
    settle: float = 15.0        # after Zigbee2MQTT says "online": its saved values pass, and are ignored
    tick: float = 10.0          # the schedule is compared with the clock, and a line is written to each open page
    reconnect: float = 5.0      # between 2 attempts to connect to Mosquitto
    late_label: float = 60.0    # an entry handled later than this after its time is written "late" in the history
    target_merge: float = 60.0  # 2 changes of the target made from the page within this time are 1 line of the history

    def scaled(self, factor):
        return Timings(**{f.name: getattr(self, f.name) * factor for f in dataclasses.fields(self)})


@dataclasses.dataclass(frozen=True)
class Config:
    tz: zoneinfo.ZoneInfo
    mqtt_host: str
    mqtt_port: int
    units: frozenset | None             # None: every unit
    late: float | None                  # seconds a schedule entry waits; None: no limit
    frost_pauses: bool
    page_hosts: frozenset
    data_dir: pathlib.Path
    port: int
    timings: Timings
    base_topic: str = 'zigbee2mqtt'


def _words(text):
    return [w for w in re.split(r'[\s,]+', text or '') if w]


def _number(env, name, default):
    text = env.get(name) or default
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ConfigError(f'{name} must be a number, not "{text}"')
    return value


def from_env(env=None):
    env = os.environ if env is None else env
    name = env.get('TZ', '')
    if not name:
        raise ConfigError('the variable TZ is not set: the schedule needs a time zone, for example Europe/Paris')
    try:
        tz = zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f'the time zone "{name}" of the variable TZ is not known') from None

    try:
        url = urllib.parse.urlsplit(env.get('MQTT_URL') or 'mqtt://mosquitto:1883')
        scheme, host, port = url.scheme, url.hostname, url.port or 1883
    except ValueError:      # a port that is not a number from 0 to 65535, or an address that urlsplit does not take
        scheme = host = port = None
    if scheme != 'mqtt' or not host:
        raise ConfigError('MQTT_URL must look like mqtt://mosquitto:1883')

    units = frozenset(w.lower() for w in _words(env.get('UNITS'))) or None
    for addr in units or ():
        if not re.fullmatch(r'0x[0-9a-f]{16}', addr):
            raise ConfigError(f'UNITS holds "{addr}", which is not a Zigbee address such as 0x54f283fffe01f3e3')

    minutes = _number(env, 'SCHEDULE_LATE_MINUTES', '120')
    scale = _number(env, 'TIME_SCALE', '1')
    if scale <= 0:
        raise ConfigError('TIME_SCALE must be more than 0')
    pause = (env.get('SCHEDULE_PAUSED_BY_FROST') or 'yes').strip().lower()
    if pause not in ('yes', 'no'):
        raise ConfigError('SCHEDULE_PAUSED_BY_FROST must be yes or no')

    return Config(
        tz=tz,
        mqtt_host=host,
        mqtt_port=port,
        units=units,
        late=None if minutes < 0 else minutes * 60 * scale,
        frost_pauses=pause == 'yes',
        page_hosts=frozenset(w.lower() for w in _words(env.get('PAGE_HOSTS'))),
        data_dir=pathlib.Path('/data'),
        port=8090,
        timings=Timings().scaled(scale),
    )
