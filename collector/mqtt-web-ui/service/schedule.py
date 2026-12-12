"""The schedule: when an entry falls, which entries are due, and what several entries that waited come to.

Nothing here keeps a state or reads a clock: the functions compute from what they are given.
An entry is a dict: id, time "HH:MM", days (0 is Monday), mode (or None), target (or None), on, since.
Times are seconds since 1970 (UTC); the time of day of an entry is read in the time zone of the house.
"""
import datetime
import re

from . import model

ENTRIES_MAX = 50            # per unit
SCAN_DAYS_MAX = 400         # how far back the service looks for entries that it missed

_TIME = re.compile(r'([01]\d|2[0-3]):([0-5]\d)')
_UTC = datetime.timezone.utc


class EntryError(ValueError):
    """An entry that the service refuses. Its first argument is a code that the page translates."""


def checked(raw):
    """The fields of an entry as the page sends them, checked: time, days, mode, target. Raises EntryError."""
    if not isinstance(raw, dict):
        raise EntryError('invalid')
    time, days, mode, target = raw.get('time'), raw.get('days'), raw.get('mode'), raw.get('target')
    if not isinstance(time, str) or not _TIME.fullmatch(time):
        raise EntryError('invalid')
    if not isinstance(days, list) or not days or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in days):
        raise EntryError('invalid')
    if mode is not None and mode not in model.MODES:
        raise EntryError('invalid')
    if target is not None:
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not 16 <= target <= 30 or (target * 2) % 1:
            raise EntryError('invalid')
        if mode in ('off', 'fan_only'):
            raise EntryError('no_target')       # these 2 modes have no target
        if mode in ('cool', 'dry'):
            target = model.clamp_target('cool', target)
        target = float(target)
    if mode is None and target is None:
        raise EntryError('empty')
    return {'time': time, 'days': sorted(set(days)), 'mode': mode, 'target': target}


def clashes(entries, candidate, but=None):
    """Whether an entry other than the one of id `but` has the same time and a day in common with the candidate."""
    return any(e['id'] != but and e['time'] == candidate['time'] and set(e['days']) & set(candidate['days']) for e in entries)


def _is_gap(naive, tz):
    """Whether this time of day does not exist on that date: the clock jumped over it."""
    aware = naive.replace(tzinfo=tz)
    return aware.astimezone(_UTC).astimezone(tz).replace(tzinfo=None) != naive


def moment(date, time, tz):
    """When an entry of that time of day falls on that date.

    On the night when the clock jumps forward, an entry set in the hour that does not exist falls at the first minute
    that exists after it. On the night when 1 hour comes twice, an entry of that hour falls the first time only.
    """
    hour, minute = int(time[:2]), int(time[3:])
    naive = datetime.datetime(date.year, date.month, date.day, hour, minute)
    for _ in range(24 * 60):
        if not _is_gap(naive, tz):
            break
        naive += datetime.timedelta(minutes=1)
    return naive.replace(tzinfo=tz, fold=0).timestamp()


def _local_date(t, tz):
    return datetime.datetime.fromtimestamp(t, tz).date()


def occurrences(unit, tz, after, upto):
    """The times of the entries of a unit that fall in ]after, upto], in order: a list of (time, entry).

    An entry counts only while its switch and the switch of the schedule are on, and only at its times that come
    after it was last saved or switched on.
    """
    if not unit['sched_on'] or upto <= after:
        return []
    after = max(after, upto - SCAN_DAYS_MAX * 86400)
    found = []
    day = _local_date(after, tz) - datetime.timedelta(days=1)
    last = _local_date(upto, tz) + datetime.timedelta(days=1)
    while day <= last:
        for entry in unit['entries']:
            if not entry['on'] or day.weekday() not in entry['days']:
                continue
            t = moment(day, entry['time'], tz)
            if after < t <= upto and t > entry['since'] and t > unit['sched_since']:
                found.append((t, entry))
        day += datetime.timedelta(days=1)
    # 2 entries fall at the same moment on the night when the clock jumps forward: 02:10 and 03:00 both fall at 03:00.
    # They keep the order of their times of day
    found.sort(key=lambda pair: (pair[0], pair[1]['time'], pair[1]['id']))
    return found


def following(unit, tz, now):
    """The next time an entry of the unit falls after now: (time, entry), or None."""
    if not unit['sched_on']:
        return None
    best = None
    day = _local_date(now, tz)
    for _ in range(9):
        for entry in unit['entries']:
            if not entry['on'] or day.weekday() not in entry['days']:
                continue
            t = moment(day, entry['time'], tz)
            if t > now and (best is None or (t, entry['time'], entry['id']) < (best[0], best[1]['time'], best[1]['id'])):
                best = (t, entry)
        if best is not None:
            break
        day += datetime.timedelta(days=1)
    return best


def folded(entries, mode_now):
    """What a unit would hold if these entries had been sent in their order: (mode, target key, target).

    mode        the mode to give to the unit, or None when no entry sets one
    target key  'heat' or 'cool': which target the last entry with a target sets, in the mode the unit then has; or None
    target      that target, or None
    An entry with a target and no mode keeps the mode of the unit, mode_now.
    """
    mode, set_mode, targets = mode_now, None, {}
    for entry in entries:
        if entry['mode'] is not None:
            mode = set_mode = entry['mode']
        if entry['target'] is not None:
            key = model.target_key(mode)
            if key is not None:
                targets[key] = model.clamp_target(key, entry['target'])
    key = model.target_key(mode)
    return set_mode, (key if key in targets else None), targets.get(key)


def wanted(entries):
    """The settings that these entries ask for, as the page shows them: a list of {k, v} for the history and the page."""
    mode, target = None, None
    for entry in entries:
        if entry['mode'] is not None:
            mode, target = entry['mode'], None
        if entry['target'] is not None:
            target = entry['target']
    items = []
    if mode is not None:
        items.append({'k': 'mode', 'v': mode})
    if target is not None and mode not in ('off', 'fan_only'):
        items.append({'k': 'temp', 'v': target})
    return items
