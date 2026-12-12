"""The data of the service: 1 JSON file, mqtt-web-ui.json, and its previous version, mqtt-web-ui.json.bak.

The file holds, for each unit, under its Zigbee address:
  name          the name of the unit when the service last saw it
  sched_on      the switch of its whole schedule
  sched_since   when that switch was last switched on
  handled       the time up to which every schedule entry is finished
  kept_heat     the heating target to give back to the unit after frost protection, or null
  entries       the schedule entries: id, time "HH:MM", days (0 is Monday), mode, target, on, since
  history       the last 50 events, the newest first
Times are seconds since 1970 (UTC).

save() replaces the file in a way that a power cut does not break: it writes a new file, makes the disk store it,
links the old file as .bak, then renames the new file over the old one.

load() tells 2 cases apart. A file whose content is not a data file (cut by a power cut, or changed by hand with
a mistake) is renamed .damaged-<time>, and the service takes the .bak. A file that the system refuses to give
(the permissions of another user, a disk error) stops the service: the file may be good.
"""
import copy
import json
import logging
import os
import time

from . import schedule

HISTORY_MAX = 50
VERSION = 1

log = logging.getLogger('store')


class StoreError(Exception):
    """The data file could not be written, or the system refused to give it."""


def _moment(value):
    """Whether a value of the file is a time: seconds since 1970, before the year 5000."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e11


def _whole(value):
    """Whether a value of the file is an id: a whole number from 1."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2 ** 53


def _new_unit(now):
    return {'name': '', 'sched_on': True, 'sched_since': now, 'handled': now, 'kept_heat': None, 'entries': [], 'history': []}


class Store:
    def __init__(self, path):
        self.path = str(path)
        self.data = {'version': VERSION, 'next_id': 1, 'units': {}}
        self._refused = False       # the disk refused the last save_quietly(): the log says it once

    # ----- reading

    def load(self):
        """Reads the file, or the .bak when the file is damaged or missing. Returns what it read: 'file', 'bak' or 'new'.
        Raises StoreError when the system refuses to give a file that is there."""
        for source, path in (('file', self.path), ('bak', self.path + '.bak')):
            try:
                with open(path, encoding='utf-8') as f:
                    data = json.load(f)
                self.data = self._checked(data)
                if source == 'bak':
                    log.warning('%s is damaged or missing: read %s.bak in its place', self.path, self.path)
                return source
            except FileNotFoundError:
                continue
            except OSError as error:
                raise StoreError(f'the service may not read {path}: {error.strerror or error}') from None
            except (ValueError, RecursionError) as error:
                log.error('%s is not a data file of the service: %s', path, error)
                self._set_aside(path)
        return 'new'

    def _set_aside(self, path):
        """Keeps a damaged file under another name, so that the next save does not erase what a person could still read in it."""
        try:
            os.replace(path, f'{path}.damaged-{int(time.time())}')
        except OSError:
            pass

    @staticmethod
    def _checked(data):
        """The content of a file, checked: everything that the service reads later without looking. Raises ValueError."""
        if not isinstance(data, dict) or not isinstance(data.get('units'), dict) or not _whole(data.get('next_id')):
            raise ValueError('it lacks "units" or "next_id"')
        ids = [data['next_id'] - 1]
        for addr, unit in data['units'].items():
            if not isinstance(unit, dict):
                raise ValueError(f'the unit {addr} is not an object')
            for key, kind in (('entries', list), ('history', list), ('sched_on', bool), ('name', str)):
                if not isinstance(unit.get(key), kind):
                    raise ValueError(f'the unit {addr} lacks "{key}"')
            for key in ('sched_since', 'handled'):
                if not _moment(unit.get(key)):
                    raise ValueError(f'the unit {addr} lacks "{key}"')
            kept = unit.setdefault('kept_heat', None)
            if kept is not None and not (isinstance(kept, (int, float)) and not isinstance(kept, bool) and -50 <= kept <= 100):
                raise ValueError(f'"kept_heat" of the unit {addr} is not a temperature')      # the range of model.parse
            for entry in unit['entries']:
                if not isinstance(entry, dict) or not _whole(entry.get('id')) or not isinstance(entry.get('on'), bool) or not _moment(entry.get('since')):
                    raise ValueError(f'an entry of the unit {addr} lacks "id", "on" or "since"')
                try:
                    entry.update(schedule.checked(entry))
                except schedule.EntryError:
                    raise ValueError(f'the entry {entry["id"]} of the unit {addr} is not one that the page can make') from None
                ids.append(entry['id'])
            for line in unit['history']:
                items = line.get('c', []) if isinstance(line, dict) else None
                if not isinstance(items, list) or not _moment(line.get('t')) or not all(isinstance(i, dict) and isinstance(i.get('k'), str) for i in items):
                    raise ValueError(f'a line of the history of the unit {addr} lacks "t", or its "c" is not a list of changes')
        data['next_id'] = max(ids) + 1          # an entry added by hand keeps its id for itself
        data['version'] = VERSION
        return data

    # ----- writing

    def save(self):
        """Writes the file. Raises StoreError when the disk refuses."""
        tmp, bak = self.path + '.tmp', self.path + '.bak'
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, separators=(',', ':'))
                f.flush()
                os.fsync(f.fileno())
            if os.path.exists(self.path):
                try:
                    if os.path.exists(bak):
                        os.unlink(bak)
                    os.link(self.path, bak)
                except OSError as error:
                    # Linux links a file only for its owner: a file that another user put there is replaced without a .bak
                    log.warning('%s is not kept as .bak: %s', self.path, error.strerror or error)
            os.replace(tmp, self.path)
            self._sync_folder()
        except OSError as error:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise StoreError(str(error)) from None

    def _sync_folder(self):
        fd = os.open(os.path.dirname(self.path) or '.', os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def save_quietly(self):
        """For what the service writes by itself (history, handled time): a disk that refuses is logged, and the service
        goes on. The caller tries again later; the log holds 1 line when the disk starts to refuse, and 1 when it accepts again."""
        try:
            self.save()
        except StoreError as error:
            if not self._refused:
                log.error('the data file is not written, and the service tries again every few seconds: %s', error)
            self._refused = True
            return False
        if self._refused:
            log.info('the data file is written again')
        self._refused = False
        return True

    def change(self, edit):
        """Applies edit(data) and saves. When the save fails, the data stays as it was, and StoreError is raised:
        a change of the schedule is accepted only once it is on the disk."""
        before = copy.deepcopy(self.data)
        try:
            result = edit(self.data)
            self.save()
            return result
        except BaseException:
            self.data = before
            raise

    # ----- the units

    def unit(self, addr, now):
        """The data of a unit, created when the service sees the unit for the first time."""
        units = self.data['units']
        if addr not in units:
            units[addr] = _new_unit(now)
        return units[addr]

    def known(self):
        return self.data['units']

    def next_id(self):
        value = self.data['next_id']
        self.data['next_id'] = value + 1
        return value

    def add_history(self, addr, item, now):
        history = self.unit(addr, now)['history']
        history.insert(0, item)
        del history[HISTORY_MAX:]
