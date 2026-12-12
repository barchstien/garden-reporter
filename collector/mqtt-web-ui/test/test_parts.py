"""Tests of the parts of the service that compute or store, without a clock: model.py, schedule.py, store.py, config.py."""
import copy
import datetime
import json
import os
import pathlib
import tempfile
import unittest
import zoneinfo
from unittest import mock

from service import config, model, schedule, store

PARIS = zoneinfo.ZoneInfo('Europe/Paris')
UTC = datetime.timezone.utc


class Messages(unittest.TestCase):
    """The messages are the ones of MESSAGES.md."""

    def test_requests(self):
        self.assertEqual(model.request('mode'), ('get', {'system_mode': ''}))
        self.assertEqual(model.request('heat'), ('get', {'occupied_heating_setpoint': ''}))
        self.assertEqual(model.request('frost'), ('set', {'read': {'cluster': 'hvacThermostat', 'attributes': [17019],
                                                                   'options': {'manufacturerCode': 4699}, 'state_property': 'web_ui_frost'}}))
        self.assertEqual(model.request('quiet')[1]['read'], {'cluster': 'hvacFanCtrl', 'attributes': [4096],
                                                             'options': {'manufacturerCode': 4699}, 'state_property': 'web_ui_quiet'})
        self.assertEqual(model.round_keys('heat'), ['local', 'fan', 'heat', 'frost', 'swing', 'louver', 'quiet'])
        self.assertEqual(model.round_keys('dry'), ['local', 'fan', 'cool', 'frost', 'swing', 'louver', 'quiet'])
        self.assertEqual(model.round_keys('auto'), ['local', 'fan', 'frost', 'swing', 'louver', 'quiet'])

    def test_commands(self):
        self.assertEqual(model.command('mode', 'fan_only'), {'system_mode': 'fan_only'})
        self.assertEqual(model.command('cool', 24.5), {'occupied_cooling_setpoint': 24.5})
        self.assertEqual(model.command('fan', 'low'), {'fan_mode': 'low'})
        self.assertEqual(model.command('quiet', 1), {'quiet_fan': True})
        self.assertEqual(model.command('swing', 0), {'swing_mode': 'off'})
        self.assertEqual(model.command('louver', 4), {'ac_louver_position': 'fully_open'})
        self.assertEqual(model.command('frost', 1), {'write': {'cluster': 'hvacThermostat', 'payload': {'17019': {'value': 1, 'type': 48}},
                                                               'options': {'manufacturerCode': 4699}}})

    def test_a_publication(self):
        payload = {'system_mode': 'heat', 'local_temperature': 20.5, 'occupied_heating_setpoint': 21, 'fan_mode': 'AUTO', 'linkquality': 180,
                   'web_ui_frost': {'17019': 1}, 'web_ui_swing': {'17012': False}, 'web_ui_louver': {'someName': 3}, 'web_ui_quiet': 0,
                   'swing_mode': 'on', 'quiet_fan': True}
        self.assertEqual(model.parse(payload), {'mode': 'heat', 'local': 20.5, 'heat': 21.0, 'fan': 'auto',
                                                'frost': 1, 'swing': 0, 'louver': 3, 'quiet': 0})
        self.assertEqual(model.link_quality(payload), 180)
        # what the service does not understand is left out
        odd = {'system_mode': 'emergency_heating', 'local_temperature': 'warm', 'occupied_heating_setpoint': None, 'occupied_cooling_setpoint': True,
               'fan_mode': 'smart', 'web_ui_frost': {'17019': 7}, 'web_ui_louver': 5, 'web_ui_swing': {}, 'web_ui_quiet': {'a': 1, 'b': 0},
               'linkquality': 'good'}
        self.assertEqual(model.parse(odd), {})
        self.assertIsNone(model.link_quality(odd))
        self.assertEqual(model.parse('online'), {})
        # a whole number of 400 digits is JSON, and no temperature
        self.assertEqual(model.parse({'local_temperature': 10 ** 400, 'occupied_heating_setpoint': 21, 'linkquality': 10 ** 400}), {'heat': 21.0})

    def test_what_the_page_shows(self):
        values = {'mode': 'heat', 'heat': 20.0, 'cool': 25.0, 'fan': 'low', 'frost': 0, 'swing': 0, 'louver': 2, 'quiet': 0}
        self.assertEqual(model.view(values), {'mode': 'heat', 'temp': 20.0, 'fan': 'low', 'flap': '2'})
        self.assertEqual(model.view(dict(values, mode='dry')), {'mode': 'dry', 'temp': 25.0, 'fan': 'low', 'flap': '2'})
        self.assertEqual(model.view(dict(values, mode='off', swing=1, quiet=1)), {'mode': 'off', 'temp': None, 'fan': 'quiet', 'flap': 'swing'})
        self.assertEqual(model.view(dict(values, frost=1, heat=16.0)), {'mode': 'frost', 'temp': 10.0, 'fan': 'low', 'flap': '2'})
        self.assertEqual(model.view(dict(values, frost=1, mode='cool'))['mode'], 'cool')       # frost protection is a function of the mode heat
        self.assertEqual(model.view({}), {'mode': None, 'temp': None, 'fan': None, 'flap': None})

    def test_which_devices_are_units(self):
        unit = {'ieee_address': '0x54F283FFFE01F3E3', 'friendly_name': 'Living Room Heat Pump', 'definition': {'model': 'GW003-AS-IN-TE-FC'}}
        other = '0x00000000000000{:02x}'.format
        devices = [
            unit,
            {'ieee_address': other(1), 'friendly_name': 'Coordinator', 'type': 'Coordinator'},
            {'ieee_address': other(2), 'friendly_name': 'A lamp', 'definition': {'model': 'LED1545G12'}},
            dict(unit, ieee_address=other(3), friendly_name='Disabled', disabled=True),
            dict(unit, ieee_address=other(4), friendly_name='rooms/+/pump'),       # "+" in a topic means "any"
            dict(unit, ieee_address=other(5), friendly_name=''),
            dict(unit, ieee_address=other(6), definition=None),
            dict(unit, ieee_address=other(7), friendly_name='half of a character \ud83d'),     # no topic and no file can carry it
            dict(unit, ieee_address='0x8', friendly_name='Not a Zigbee address'),
            dict(unit, ieee_address=None),
            'not a device',
        ]
        self.assertEqual(model.units_of(devices), {'0x54f283fffe01f3e3': 'Living Room Heat Pump'})
        self.assertEqual(model.units_of(devices, frozenset({'0x0000000000000000'})), {})
        self.assertEqual(model.units_of({'not': 'a list'}), {})


class Times(unittest.TestCase):

    @staticmethod
    def unit(*entries, since=0.0, on=True):
        return {'sched_on': on, 'sched_since': since, 'handled': 0.0,
                'entries': [dict(entry, id=number, since=entry.get('since', 0.0)) for number, entry in enumerate(entries, 1)]}

    @staticmethod
    def at(*numbers):
        return datetime.datetime(*numbers, tzinfo=PARIS).timestamp()

    def test_the_night_when_the_clock_jumps_forward(self):
        """On 2026-03-29 the clock of the house jumps from 02:00 to 03:00: an entry of 02:30 falls at 03:00."""
        day = datetime.date(2026, 3, 29)
        self.assertEqual(schedule.moment(day, '02:30', PARIS), datetime.datetime(2026, 3, 29, 1, 0, tzinfo=UTC).timestamp())
        self.assertEqual(schedule.moment(day, '01:59', PARIS), datetime.datetime(2026, 3, 29, 0, 59, tzinfo=UTC).timestamp())
        self.assertEqual(schedule.moment(day, '03:00', PARIS), datetime.datetime(2026, 3, 29, 1, 0, tzinfo=UTC).timestamp())

    def test_the_night_when_an_hour_comes_twice(self):
        """On 2026-10-25 the hour from 02:00 to 03:00 comes twice: an entry of 02:30 falls once, the first time."""
        day = datetime.date(2026, 10, 25)
        self.assertEqual(schedule.moment(day, '02:30', PARIS), datetime.datetime(2026, 10, 25, 0, 30, tzinfo=UTC).timestamp())
        unit = self.unit({'time': '02:30', 'days': [6], 'mode': 'heat', 'target': None, 'on': True})
        found = schedule.occurrences(unit, PARIS, self.at(2026, 10, 24, 12), self.at(2026, 10, 25, 12))
        self.assertEqual(len(found), 1)

    def test_2_entries_that_fall_together_keep_the_order_of_their_times(self):
        """On 2027-03-28 the entries of 02:10 and of 03:00 both fall at 03:00. The one of 03:00 stays the last one,
        also when it was made first: the unit ends with what it asks."""
        at_3 = {'time': '03:00', 'days': [6], 'mode': 'heat', 'target': 21.0, 'on': True}
        at_2 = {'time': '02:10', 'days': [6], 'mode': 'cool', 'target': 25.0, 'on': True}
        unit = self.unit(at_3, at_2)            # the entry of 03:00 has the id 1
        found = schedule.occurrences(unit, PARIS, self.at(2027, 3, 27, 12), self.at(2027, 3, 28, 12))
        self.assertEqual([(t, e['time']) for t, e in found], [(self.at(2027, 3, 28, 3), '02:10'), (self.at(2027, 3, 28, 3), '03:00')])
        self.assertEqual(schedule.folded([e for _t, e in found], 'off'), ('heat', 'heat', 21.0))
        self.assertEqual(schedule.following(unit, PARIS, self.at(2027, 3, 27, 12))[1]['time'], '02:10')

    def test_occurrences(self):
        monday_6, monday_7 = {'time': '06:00', 'days': [0], 'mode': 'heat', 'target': None, 'on': True}, {'time': '07:00', 'days': [0, 1], 'mode': None, 'target': 18.0, 'on': True}
        off = {'time': '06:30', 'days': [0], 'mode': 'cool', 'target': None, 'on': False}
        unit = self.unit(monday_6, monday_7, off)
        found = schedule.occurrences(unit, PARIS, self.at(2026, 11, 30, 5), self.at(2026, 12, 1, 8))
        self.assertEqual([(datetime.datetime.fromtimestamp(t, PARIS).strftime('%a %H:%M'), e['id']) for t, e in found],
                         [('Mon 06:00', 1), ('Mon 07:00', 2), ('Tue 07:00', 2)])
        self.assertEqual(schedule.occurrences(unit, PARIS, self.at(2026, 11, 30, 6), self.at(2026, 11, 30, 6, 59)), [])     # after 06:00, up to 06:59
        self.assertEqual(len(schedule.occurrences(unit, PARIS, self.at(2026, 11, 30, 5, 59), self.at(2026, 11, 30, 6))), 1)
        self.assertEqual(schedule.occurrences(self.unit(monday_6, on=False), PARIS, 0, self.at(2026, 12, 1)), [])
        late = self.unit(dict(monday_6, since=self.at(2026, 11, 30, 6, 0, 1)))                # saved 1 second after its time
        self.assertEqual(schedule.occurrences(late, PARIS, self.at(2026, 11, 30, 5), self.at(2026, 11, 30, 12)), [])
        self.assertEqual(schedule.following(late, PARIS, self.at(2026, 11, 30, 12))[0], self.at(2026, 12, 7, 6))
        self.assertIsNone(schedule.following(self.unit(off), PARIS, self.at(2026, 11, 30, 12)))
        # a service that was stopped for years looks 400 days back, not more
        years = schedule.occurrences(unit, PARIS, self.at(2020, 1, 1), self.at(2026, 11, 30, 5))
        self.assertLess(len(years), 400)

    def test_several_entries_as_one(self):
        def e(mode, target):
            return {'mode': mode, 'target': target}
        self.assertEqual(schedule.folded([e('heat', 21.0), e(None, 18.0)], 'off'), ('heat', 'heat', 18.0))
        self.assertEqual(schedule.folded([e(None, 17.0)], 'cool'), (None, 'cool', 18.0))
        self.assertEqual(schedule.folded([e(None, 17.0)], 'off'), (None, None, None))
        self.assertEqual(schedule.folded([e('heat', 21.0), e('off', None)], 'cool'), ('off', None, None))
        self.assertEqual(schedule.folded([e('heat', 21.0), e('cool', None)], 'off'), ('cool', None, None))        # the target was for heating
        self.assertEqual(schedule.folded([e('cool', 24.0), e('dry', None)], 'off'), ('dry', 'cool', 24.0))        # a unit that dries uses its cooling target
        self.assertEqual(schedule.wanted([e('heat', 21.0), e(None, 18.0)]), [{'k': 'mode', 'v': 'heat'}, {'k': 'temp', 'v': 18.0}])
        self.assertEqual(schedule.wanted([e(None, 18.0), e('off', None)]), [{'k': 'mode', 'v': 'off'}])


class DataFile(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = pathlib.Path(folder.name) / 'mqtt-web-ui.json'

    def test_save_and_load(self):
        data = store.Store(self.path)
        self.assertEqual(data.load(), 'new')
        data.unit('0x1', 100.0)['name'] = 'one'
        data.save()
        self.assertFalse(os.path.exists(f'{self.path}.bak'))
        data.unit('0x1', 100.0)['name'] = 'two'
        data.save()
        self.assertEqual(json.loads(pathlib.Path(f'{self.path}.bak').read_text())['units']['0x1']['name'], 'one')
        self.assertFalse(os.path.exists(f'{self.path}.tmp'))
        again = store.Store(self.path)
        self.assertEqual(again.load(), 'file')
        self.assertEqual(again.unit('0x1', 0)['name'], 'two')

    def test_a_damaged_file(self):
        data = store.Store(self.path)
        data.unit('0x1', 100.0)['name'] = 'one'
        data.save()
        data.unit('0x1', 100.0)['name'] = 'two'
        data.save()
        self.path.write_text('{"units": {"0x1": ', encoding='utf-8')          # cut in the middle
        again = store.Store(self.path)
        self.assertEqual(again.load(), 'bak')
        self.assertEqual(again.unit('0x1', 0)['name'], 'one')
        self.assertEqual(len(list(self.path.parent.glob('mqtt-web-ui.json.damaged-*'))), 1)        # kept for a person to read
        self.path.write_text('[]', encoding='utf-8')
        pathlib.Path(f'{self.path}.bak').write_text('{"units": {}}', encoding='utf-8')            # not a data file either
        self.assertEqual(store.Store(self.path).load(), 'new')

    GOOD = {'version': 1, 'next_id': 3, 'units': {'0x1': {
        'name': 'one', 'sched_on': True, 'sched_since': 0, 'handled': 0, 'kept_heat': 20.5,
        'entries': [{'id': 1, 'time': '06:30', 'days': [0, 6], 'mode': 'heat', 'target': None, 'on': True, 'since': 0}],
        'history': [{'t': 5, 'src': 'page', 'c': [{'k': 'mode', 'v': 'heat'}]}, {'t': 1, 'src': 'service', 'ev': 'started'}]}}}

    def changed_by_hand(self, change):
        """Writes the file GOOD with 1 change, as a person who edits it would, and loads it."""
        content = copy.deepcopy(self.GOOD)
        change(content, content['units']['0x1'])
        self.path.write_text(json.dumps(content), encoding='utf-8')
        data = store.Store(self.path)
        return data.load(), data

    def test_a_file_changed_by_hand(self):
        self.assertEqual(self.changed_by_hand(lambda content, unit: None)[0], 'file')
        # every temperature that the service takes from a unit is one that it reads back from its file
        self.assertEqual(self.changed_by_hand(lambda content, unit: unit.update(kept_heat=10))[0], 'file')
        # an entry added with an id of its own: the next entry of the page gets another id
        loaded, data = self.changed_by_hand(lambda content, unit: unit['entries'].append(
            {'id': 7, 'time': '07:00', 'days': [1], 'mode': None, 'target': 17, 'on': False, 'since': 0}))
        self.assertEqual((loaded, data.next_id(), data.unit('0x1', 0)['entries'][1]['target']), ('file', 8, 17.0))
        # each of these mistakes would stop the service later, in the middle of its work: the file is set aside at the start
        mistakes = {
            'a unit that is a list': lambda content, unit: content['units'].update({'0x1': []}),
            'an entry without "since"': lambda content, unit: unit['entries'][0].pop('since'),
            'an entry without "id"': lambda content, unit: unit['entries'][0].pop('id'),
            'a time of day "6:30"': lambda content, unit: unit['entries'][0].update(time='6:30'),
            'days as a word': lambda content, unit: unit['entries'][0].update(days='monday'),
            'a target for the mode off': lambda content, unit: unit['entries'][0].update(mode='off', target=20),
            'an entry that is a word': lambda content, unit: unit['entries'].append('06:30 heat'),
            'a history line without its time': lambda content, unit: unit['history'][0].pop('t'),
            'a history line whose changes are a word': lambda content, unit: unit['history'][0].update(c='mode'),
            'a time that is not a number': lambda content, unit: unit.update(handled=float('nan')),
            'a time after the year 5000': lambda content, unit: unit.update(sched_since=1e300),
            'a kept target that is a word': lambda content, unit: unit.update(kept_heat='warm'),
            'no "next_id"': lambda content, unit: content.pop('next_id'),
        }
        for name, mistake in mistakes.items():
            with self.subTest(name), self.assertLogs('store', 'ERROR'):
                self.assertEqual(self.changed_by_hand(mistake)[0], 'new')
        self.assertTrue(list(self.path.parent.glob('mqtt-web-ui.json.damaged-*')))                # each one was kept under that name
        self.path.write_text(100000 * '[', encoding='utf-8')
        with self.assertLogs('store', 'ERROR'):
            self.assertEqual(store.Store(self.path).load(), 'new')

    def test_a_file_that_the_system_refuses_to_give(self):
        """For example a file that a person put back with the permissions of another user. The service stops,
        and leaves the file where it is: its content may be good."""
        data = store.Store(self.path)
        data.unit('0x1', 100.0)['name'] = 'one'
        data.save()
        with mock.patch('builtins.open', side_effect=PermissionError(13, 'Permission denied')):
            with self.assertRaises(store.StoreError) as error:
                store.Store(self.path).load()
        self.assertEqual(str(error.exception), f'the service may not read {self.path}: Permission denied')
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ['mqtt-web-ui.json'])

    def test_a_file_that_another_user_put_there(self):
        """Linux links a file only for its owner. The save replaces the file all the same, without a .bak:
        the new file belongs to the service, and the next save makes a .bak again."""
        data = store.Store(self.path)
        data.unit('0x1', 100.0)['name'] = 'one'
        data.save()
        data.unit('0x1', 100.0)['name'] = 'two'
        with mock.patch('os.link', side_effect=PermissionError(1, 'Operation not permitted')), self.assertLogs('store', 'WARNING'):
            data.save()
        self.assertEqual(json.loads(self.path.read_text())['units']['0x1']['name'], 'two')
        self.assertFalse(os.path.exists(f'{self.path}.bak'))
        data.unit('0x1', 100.0)['name'] = 'three'
        data.save()
        self.assertEqual(json.loads(pathlib.Path(f'{self.path}.bak').read_text())['units']['0x1']['name'], 'two')

    def test_a_change_that_is_not_written_is_undone(self):
        data = store.Store(self.path)
        data.unit('0x1', 100.0)
        data.save()
        data.path = str(self.path.parent / 'missing' / 'file.json')

        def edit(_data):
            data.unit('0x1', 0)['sched_on'] = False
            data.next_id()
        with self.assertRaises(store.StoreError):
            data.change(edit)
        self.assertTrue(data.unit('0x1', 0)['sched_on'])
        self.assertEqual(data.next_id(), 1)
        self.assertFalse(data.save_quietly())

    def test_the_history_keeps_50_lines(self):
        data = store.Store(self.path)
        for number in range(60):
            data.add_history('0x1', {'n': number}, 0)
        history = data.unit('0x1', 0)['history']
        self.assertEqual((len(history), history[0]['n'], history[-1]['n']), (50, 59, 10))


class Environment(unittest.TestCase):

    def test_defaults(self):
        made = config.from_env({'TZ': 'Europe/Paris'})
        self.assertEqual((made.tz.key, made.mqtt_host, made.mqtt_port, made.units, made.late, made.frost_pauses, made.port, str(made.data_dir)),
                         ('Europe/Paris', 'mosquitto', 1883, None, 7200.0, True, 8090, '/data'))
        self.assertEqual((made.timings.answer, made.timings.round_open, made.timings.round_idle, made.timings.tick), (15.0, 60.0, 300.0, 10.0))

    def test_values(self):
        made = config.from_env({'TZ': 'Europe/Oslo', 'MQTT_URL': 'mqtt://broker:1884', 'UNITS': '0x54F283FFFE01F3E3, 0xe40a75fffe7243a6',
                                'SCHEDULE_LATE_MINUTES': '-1', 'SCHEDULE_PAUSED_BY_FROST': 'No', 'PAGE_HOSTS': 'Heat.Example.org', 'TIME_SCALE': '0.1'})
        self.assertEqual((made.mqtt_host, made.mqtt_port, made.late, made.frost_pauses), ('broker', 1884, None, False))
        self.assertEqual(made.units, frozenset({'0x54f283fffe01f3e3', '0xe40a75fffe7243a6'}))
        self.assertEqual(made.page_hosts, frozenset({'heat.example.org'}))
        self.assertAlmostEqual(made.timings.answer, 1.5)
        self.assertEqual(config.from_env({'TZ': 'UTC', 'SCHEDULE_LATE_MINUTES': '0'}).late, 0.0)

    def test_what_stops_the_service_at_its_start(self):
        for env in ({}, {'TZ': ''}, {'TZ': 'Europe/Parris'}, {'TZ': 'UTC', 'MQTT_URL': 'mosquitto:1883'}, {'TZ': 'UTC', 'UNITS': 'living room'},
                    {'TZ': 'UTC', 'SCHEDULE_LATE_MINUTES': 'two hours'}, {'TZ': 'UTC', 'SCHEDULE_PAUSED_BY_FROST': 'maybe'},
                    {'TZ': 'UTC', 'TIME_SCALE': '0'}, {'TZ': 'UTC', 'TIME_SCALE': 'fast'},
                    {'TZ': 'UTC', 'SCHEDULE_LATE_MINUTES': 'nan'}, {'TZ': 'UTC', 'SCHEDULE_LATE_MINUTES': 'inf'},
                    {'TZ': 'UTC', 'MQTT_URL': 'mqtt://mosquitto:abc'}, {'TZ': 'UTC', 'MQTT_URL': 'mqtt://mosquitto:70000'},
                    {'TZ': 'UTC', 'MQTT_URL': 'mqtt://[mosquitto'}, {'TZ': 'UTC', 'MQTT_URL': 'mqtt://:1883'}):
            with self.assertRaises(config.ConfigError, msg=env):
                config.from_env(env)

    def test_the_error_names_the_variable(self):
        for name, value in (('TZ', 'Europe/Parris'), ('MQTT_URL', 'mosquitto:1883'), ('MQTT_URL', 'mqtt://mosquitto:abc'), ('UNITS', 'living room'),
                            ('SCHEDULE_LATE_MINUTES', 'two hours'), ('SCHEDULE_PAUSED_BY_FROST', 'maybe'), ('TIME_SCALE', 'fast')):
            with self.assertRaises(config.ConfigError) as caught:
                config.from_env({'TZ': 'UTC', name: value})
            self.assertIn(name, str(caught.exception))


if __name__ == '__main__':
    unittest.main()
