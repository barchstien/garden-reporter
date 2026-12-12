"""Tests of the schedule: what the service does at the time of an entry, and with an entry that could not be sent at its time.

As in test_logic.py, the real Hub runs against the fake Zigbee2MQTT on a clock that jumps. A Rig starts on Monday
2026-11-30 at 06:00, time of the house. The Living Room unit heats at 20 °C, and the Up The Stairs unit is off.
"""
import asyncio
import json
import pathlib
import unittest

from rig import LIVING, MONDAY, ROUND_HEAT, ROUND_OFF, STAIRS, Rig, virtual
from service.hub import Refused

WEEK = [0, 1, 2, 3, 4, 5, 6]


def entry(time, mode=None, target=None, days=WEEK):
    return {'time': time, 'days': days, 'mode': mode, 'target': target}


class AtTheTimeOfAnEntry(unittest.TestCase):

    @virtual
    async def test_a_round_then_the_mode_then_the_target(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21, days=[0, 1, 2, 3, 4]))
        following = rig.schedule(rig.stairs)['next']
        self.assertEqual((following['date'], following['hm'], following['dow']), ('2026-11-30', '06:32', 0))
        self.assertEqual(following['c'], [{'k': 'mode', 'v': 'heat'}, {'k': 'temp', 'v': 21.0}])
        await rig.until('06:31:59')
        rig.sent.clear()
        await rig.until('06:32:20')
        self.assertEqual(rig.asked(rig.stairs), ROUND_OFF + ['set system_mode=heat'] + ROUND_HEAT + ['set occupied_heating_setpoint=21.0'])
        self.assertEqual((rig.stairs.mode, rig.stairs.heat), ('heat', 21.0))
        self.assertEqual(rig.history(rig.stairs), ['schedule 06:32 mode=heat temp=21.0'])
        following = rig.schedule(rig.stairs)['next']
        self.assertEqual((following['date'], following['dow']), ('2026-12-01', 1))
        self.assertIsNone(rig.schedule(rig.stairs)['waiting'])
        self.assertEqual(rig.state(rig.stairs)['kept'], 21.0)

    @virtual
    async def test_nothing_is_sent_when_the_unit_already_holds_the_values(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'heat', 20))
        await rig.until('06:31:59')
        rig.sent.clear()
        await rig.until('06:32:20')
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=heat temp=20.0 !already'])

    @virtual
    async def test_a_target_without_a_mode(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', target=21))       # the unit is off: it has no target
        rig.hub.entry_add(LIVING, entry('06:32', target=17))       # the unit heats
        rig.hub.entry_add(LIVING, entry('06:42', target=17))       # the unit then cools: 18 is its lowest target
        await rig.until('06:33')
        self.assertEqual(rig.history(rig.stairs), ['schedule 06:32 temp=21.0 !notarget'])
        self.assertEqual(rig.living.heat, 17.0)
        rig.hub.press(LIVING, 'mode', 'cool')
        await rig.until('06:43')
        self.assertEqual(rig.living.cool, 18.0)
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 temp=17.0', 'page mode=cool', 'schedule 06:42 temp=18.0'])

    @virtual
    async def test_frost_protection_pauses_the_schedule(self, rig):
        rig.living.frost, rig.living.heat = 1, 16.0
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'heat', 21))
        rig.hub.entry_add(LIVING, entry('06:42', 'heat', 22))
        await rig.until('06:31:59')
        rig.sent.clear()
        await rig.until('06:33')
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)        # the round of the entry, and no command
        self.assertEqual((rig.living.frost, rig.living.heat), (1, 16.0))
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=heat temp=21.0 !frost'])
        rig.bridge.remote(rig.living, frost=0, heat=19.0)          # a person ends frost protection with the remote control
        await rig.until('06:43')
        self.assertEqual(rig.living.heat, 22.0)
        self.assertEqual(rig.history(rig.living)[-1], 'schedule 06:42 temp=22.0')        # the mode was heat already

    @virtual(frost_pauses=False)
    async def test_an_entry_ends_frost_protection_when_the_setting_says_so(self, rig):
        rig.living.frost, rig.living.heat = 1, 16.0
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'heat', 21))
        await rig.until('06:31:59')
        rig.sent.clear()
        await rig.until('06:33')
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT + ['write 17019=0', 'read 17019'] + ROUND_HEAT + ['set occupied_heating_setpoint=21.0'])
        self.assertEqual((rig.living.frost, rig.living.heat), (0, 21.0))
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=heat temp=21.0'])

    @virtual
    async def test_a_command_that_is_not_confirmed_is_sent_3_times(self, rig):
        await rig.start()
        rig.stairs.deaf = {'system_mode'}
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21))
        await rig.until('06:31:59')
        rig.sent.clear()
        await rig.until('06:34')
        self.assertEqual(rig.asked(rig.stairs), (ROUND_OFF + ['set system_mode=heat']) * 3 + ROUND_OFF)
        self.assertEqual(rig.history(rig.stairs), ['schedule 06:32 mode=heat !noconf'])
        self.assertFalse(rig.state(rig.stairs)['marked'])
        self.assertIsNone(rig.schedule(rig.stairs)['waiting'])      # the entry is finished: it does not come back

    @virtual
    async def test_the_radio_loses_a_command_once(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat'))
        await rig.until('06:32:03')             # the round of the entry is done
        rig.stairs.lose = 1
        await rig.until('06:33')
        self.assertEqual(rig.stairs.mode, 'heat')
        self.assertEqual(rig.history(rig.stairs), ['schedule 06:32 mode=heat'])

    @virtual
    async def test_an_entry_acts_only_after_it_was_saved_or_switched_on(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('05:00', 'heat'))          # its time of today is past
        rig.hub.entry_add(STAIRS, entry('06:32', 'cool'))
        rig.hub.entry_add(STAIRS, entry('06:42', 'dry'))
        first, second, third = rig.schedule(rig.stairs)['entries']
        self.assertEqual((first['time'], first['on'], second['time']), ('05:00', True, '06:32'))
        rig.hub.entry_switch(STAIRS, second['id'], False)
        rig.hub.schedule_switch(STAIRS, False)
        self.assertIsNone(rig.schedule(rig.stairs)['next'])
        await rig.until('06:45')
        rig.hub.schedule_switch(STAIRS, True)   # after the time of the third entry: it waits for tomorrow
        rig.hub.entry_switch(STAIRS, second['id'], True)
        await rig.until('07:30')
        self.assertEqual(rig.history(rig.stairs), [])
        self.assertEqual(rig.stairs.mode, 'off')
        following = rig.schedule(rig.stairs)['next']
        self.assertEqual((following['date'], following['hm']), ('2026-12-01', '05:00'))
        await rig.until('06:45')                # the next day
        self.assertEqual(rig.history(rig.stairs), ['schedule 05:00 mode=heat', 'schedule 06:32 mode=cool', 'schedule 06:42 mode=dry'])


class AnEntryThatCouldNotBeSent(unittest.TestCase):

    @virtual
    async def test_it_waits_for_a_unit_that_does_not_answer(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21))
        rig.stairs.powered = False
        await rig.until('06:33')
        self.assertEqual(rig.history(rig.stairs), ['unit lost'])
        waiting = rig.schedule(rig.stairs)['waiting']
        self.assertEqual((waiting['at'], waiting['c']), (['06:32'], [{'k': 'mode', 'v': 'heat'}, {'k': 'temp', 'v': 21.0}]))
        rig.stairs.powered = True
        await rig.until('06:41')                # the next round is answered, and the entry is sent
        self.assertEqual((rig.stairs.mode, rig.stairs.heat), ('heat', 21.0))
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'unit back', 'schedule 06:32 mode=heat temp=21.0 late'])
        self.assertIsNone(rig.schedule(rig.stairs)['waiting'])

    @virtual
    async def test_it_waits_for_a_unit_that_does_not_say_whether_frost_protection_is_on(self, rig):
        """The entry "off" would switch off a unit that protects the house from frost."""
        rig.living.frost, rig.living.heat = 1, 16.0
        rig.living.refused = {17019}
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'off'))
        await rig.until('06:40')
        self.assertEqual(rig.living.mode, 'heat')
        self.assertEqual(rig.schedule(rig.living)['waiting']['at'], ['06:32'])
        self.assertEqual(rig.history(rig.living), [])
        rig.living.refused = set()              # the round of 06:42 gets the value: frost protection is on, and pauses the schedule
        await rig.until('06:45')
        self.assertEqual((rig.living.mode, rig.living.frost), ('heat', 1))
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=off late !frost'])

    @virtual
    async def test_it_is_sent_once_the_unit_says_that_frost_protection_is_off(self, rig):
        rig.living.refused = {17019}
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', None, 22))
        await rig.until('06:40')
        self.assertEqual(rig.living.heat, 20.0)
        rig.living.refused = set()
        await rig.until('06:45')
        self.assertEqual(rig.living.heat, 22.0)
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 temp=22.0 late'])

    @virtual
    async def test_it_is_dropped_after_2_hours(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21))
        rig.stairs.powered = False
        await rig.until('08:31:55')
        self.assertEqual(rig.history(rig.stairs), ['unit lost'])
        await rig.until('08:32:15')
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'schedule 06:32 mode=heat temp=21.0 !late'])
        self.assertEqual(rig.hub.hist_state(STAIRS)['items'][0]['lim'], 120)
        self.assertIsNone(rig.schedule(rig.stairs)['waiting'])
        rig.stairs.powered = True
        await rig.until('09:00')
        self.assertEqual(rig.stairs.mode, 'off')
        self.assertEqual(rig.history(rig.stairs)[-1], 'unit back')

    @virtual
    async def test_several_entries_that_waited_are_sent_as_one(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21))
        rig.hub.entry_add(STAIRS, entry('07:02', target=18))
        rig.stairs.powered = False
        await rig.until('07:05')
        self.assertEqual(rig.schedule(rig.stairs)['waiting']['at'], ['06:32', '07:02'])
        rig.stairs.powered = True
        rig.sent.clear()
        await rig.until('07:11')
        self.assertEqual((rig.stairs.mode, rig.stairs.heat), ('heat', 18.0))
        self.assertEqual(rig.asked(rig.stairs).count('set occupied_heating_setpoint=18.0'), 1)
        self.assertNotIn('set occupied_heating_setpoint=21.0', rig.asked(rig.stairs))
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'unit back', 'schedule 06:32+07:02 mode=heat temp=18.0 late'])

    @virtual
    async def test_it_waits_while_zigbee2mqtt_is_stopped(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'cool'))
        rig.bridge.stop()
        await rig.until('07:00')
        self.assertEqual(rig.sent, [])
        self.assertEqual(rig.schedule(rig.living)['waiting']['at'], ['06:32'])
        rig.bridge.start()
        await rig.until('07:01')
        self.assertEqual(rig.living.mode, 'cool')
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=cool late'])

    @virtual
    async def test_the_unit_goes_silent_between_the_2_commands_of_an_entry(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat', 21))
        await rig.until('06:32:03.6')           # the mode is confirmed, and the round that follows it runs
        self.assertEqual(rig.stairs.mode, 'heat')
        rig.stairs.powered = False
        await rig.until('06:34')
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'schedule 06:32 mode=heat'])
        self.assertEqual(rig.schedule(rig.stairs)['waiting']['at'], ['06:32'])      # the target still waits
        rig.stairs.powered = True
        await rig.until('06:45')
        self.assertEqual(rig.stairs.heat, 21.0)
        self.assertEqual(rig.history(rig.stairs)[2:], ['unit back', 'schedule 06:32 temp=21.0 late'])

    @virtual(late=0)
    async def test_never_late(self, rig):
        """With SCHEDULE_LATE_MINUTES=0 an entry still gets 1 minute: the time of 2 rounds and 2 commands."""
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat'))
        rig.hub.entry_add(LIVING, entry('06:32', 'cool'))
        rig.stairs.powered = False
        await rig.until('06:33:15')
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'schedule 06:32 mode=heat !late'])
        self.assertEqual(rig.history(rig.living), ['schedule 06:32 mode=cool'])

    @virtual(late=-1)
    async def test_late_without_limit(self, rig):
        await rig.start()
        rig.hub.entry_add(STAIRS, entry('06:32', 'heat'))
        rig.stairs.powered = False
        await rig.until('23:00')
        rig.stairs.powered = True
        await rig.until('23:10')
        self.assertEqual(rig.history(rig.stairs), ['unit lost', 'unit back', 'schedule 06:32 mode=heat late'])


class AfterARestartOfTheService(unittest.TestCase):

    async def restarted(self, rig, hour, minute):
        """Stops the service of the rig, and starts another one on the same data file at that time of the same day."""
        rig.stop()
        await asyncio.sleep(0)
        again = Rig(rig.config.data_dir, at=MONDAY.replace(hour=hour, minute=minute))
        again.living.mode, again.stairs.mode = rig.living.mode, rig.stairs.mode
        return again

    @virtual
    async def test_the_entries_missed_by_less_than_2_hours_are_sent(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'cool', 25))
        await rig.until('06:10')
        before = rig.state(rig.living)['rev'], rig.schedule(rig.living)['rev']
        again = await self.restarted(rig, 7, 15)
        # a page that stayed open through the restart drops what is older than what it shows: the counts of the new service start higher
        self.assertGreater(again.state(again.living)['rev'], before[0])
        self.assertGreater(again.schedule(again.living)['rev'], before[1])
        self.assertEqual(again.loaded, 'file')
        self.assertEqual(again.history(again.living), ['service started'])
        await again.start()
        self.assertEqual((again.living.mode, again.living.cool), ('cool', 25.0))
        self.assertEqual(again.history(again.living), ['service started', 'schedule 06:32 mode=cool temp=25.0 late'])
        self.assertEqual(again.history(again.stairs), ['service started'])
        third = await self.restarted(again, 7, 30)                 # a second restart: 1 line, and the entry is not sent again
        await third.start()
        self.assertEqual(third.history(third.living), ['service started', 'schedule 06:32 mode=cool temp=25.0 late', 'service started'])
        fourth = await self.restarted(third, 7, 40)
        self.assertEqual(fourth.history(fourth.living)[-2:], ['schedule 06:32 mode=cool temp=25.0 late', 'service started'])

    @virtual
    async def test_what_the_disk_refused_is_written_10_seconds_later(self, rig):
        """Without it, the new service would not know that the entry was sent, and would send it again."""
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', None, 21))
        path, rig.store.path = rig.store.path, str(rig.config.data_dir / 'missing' / 'mqtt-web-ui.json')      # the disk refuses
        with self.assertLogs('store', 'INFO') as logs:
            await rig.until('06:33')
            self.assertEqual(rig.history(rig.living), ['schedule 06:32 temp=21.0'])
            self.assertEqual(json.loads(pathlib.Path(path).read_text())['units'][LIVING]['history'], [])
            rig.store.path = path                                                                              # and accepts again
            await asyncio.sleep(21)
        self.assertEqual([record.levelname for record in logs.records], ['ERROR', 'INFO'])                    # 2 lines for 1 minute of refusals
        self.assertEqual(len(json.loads(pathlib.Path(path).read_text())['units'][LIVING]['history']), 1)
        again = await self.restarted(rig, 6, 40)
        again.living.heat = 21.0
        await again.start()
        self.assertEqual(again.history(again.living), ['schedule 06:32 temp=21.0', 'service started'])

    @virtual
    async def test_frost_protection_that_the_new_service_has_not_read_yet(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'frost', True)
        await asyncio.sleep(10)
        again = await self.restarted(rig, 6, 30)
        again.living.frost, again.living.heat = 1, 16.0        # the unit is as the first service left it
        again.living.refused = {17019}                          # and it does not answer the request about frost protection
        await again.start()
        await asyncio.sleep(10)
        state = again.state(again.living)
        self.assertEqual((state['mode'], state['heat'], state['frost'], state['kept']), ('heat', 16.0, None, 20.0))
        again.living.refused = set()
        await asyncio.sleep(300)
        state = again.state(again.living)
        self.assertEqual((state['frost'], state['kept']), (True, 20.0))
        self.assertEqual(again.history(again.living), ['page frost=True', 'service started'])      # and no line "elsewhere"
        again.hub.press(LIVING, 'frost', False)
        await asyncio.sleep(10)
        self.assertEqual((again.living.frost, again.living.heat), (0, 20.0))

    @virtual
    async def test_the_log_names_each_unit_at_each_start(self, rig):
        """Also a unit that the data file holds: the log of a start tells which units the service follows."""
        await rig.start()
        with self.assertLogs('hub', 'INFO') as logs:
            again = await self.restarted(rig, 6, 30)
            self.assertEqual(again.loaded, 'file')
            await again.start()
        self.assertEqual([record.getMessage() for record in logs.records if record.getMessage().startswith('unit ')],
                         [f'unit {LIVING}: Living Room Heat Pump', f'unit {STAIRS}: Up The Stairs Heat Pump'])

    @virtual
    async def test_the_entries_missed_by_more_are_dropped(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:32', 'cool', 25))
        for minute in (10, 20, 30, 40, 50):
            rig.hub.entry_add(STAIRS, entry(f'06:{minute}', 'heat'))
        await rig.until('06:05')
        again = await self.restarted(rig, 10, 0)
        await again.start()
        self.assertEqual(again.living.mode, 'heat')
        self.assertEqual(again.history(again.living), ['service started', 'schedule 06:32 mode=cool temp=25.0 !late'])
        self.assertEqual(again.history(again.stairs), ['service started', 'schedule n=5 !late'])     # more than 4: 1 line for all


class Editing(unittest.TestCase):

    def refused(self, code, status, call, *args):
        with self.assertRaises(Refused) as refusal:
            call(*args)
        self.assertEqual((refusal.exception.code, refusal.exception.status), (code, status), args)

    @virtual
    async def test_what_the_service_refuses(self, rig):
        await rig.start()
        add, hub = rig.hub.entry_add, rig.hub
        add(LIVING, entry('06:30', 'heat', days=[1, 0, 1]))
        first, = rig.schedule(rig.living)['entries']
        self.assertEqual(first, {'id': first['id'], 'time': '06:30', 'days': [0, 1], 'mode': 'heat', 'target': None, 'on': True})
        add(LIVING, entry('06:30', 'heat', days=[0, 1]))            # the same entry again, as a page sends it when its first request got no answer
        self.assertEqual(rig.schedule(rig.living)['entries'], [first])
        hub.entry_switch(LIVING, first['id'], False)
        self.refused('clash', 409, add, LIVING, entry('06:30', 'heat', days=[0, 1]))       # the same as an entry that is switched off
        hub.entry_switch(LIVING, first['id'], True)
        self.refused('clash', 409, add, LIVING, entry('06:30', 'cool', days=[1, 2]))
        add(LIVING, entry('06:30', 'cool', days=[2]))
        add(STAIRS, entry('06:30', 'cool', days=[0]))               # another unit: no clash
        second = rig.schedule(rig.living)['entries'][1]
        self.refused('clash', 409, hub.entry_update, LIVING, second['id'], entry('06:30', 'cool', days=[0]))
        hub.entry_update(LIVING, second['id'], entry('06:45', 'cool', 17, days=[0]))
        self.assertEqual(rig.schedule(rig.living)['entries'][1]['target'], 18.0)        # the lowest target of a unit that cools
        for bad in (entry('6:30', 'heat'), entry('24:00', 'heat'), entry('06:30', 'heat', days=[]), entry('06:30', 'heat', days=[7]),
                    entry('06:30', 'heat', days=[True]), entry('06:30', 'auto'), entry('06:30', 'heat', 15.5), entry('06:30', 'heat', 20.25),
                    entry('06:30', 'heat', '20'), {'time': '06:30'}, 'x'):
            self.refused('invalid', 400, add, LIVING, bad)
        self.refused('empty', 409, add, LIVING, entry('07:00'))
        self.refused('no_target', 409, add, LIVING, entry('07:00', 'off', 20))
        self.refused('no_target', 409, add, LIVING, entry('07:00', 'fan_only', 20))
        self.refused('unknown_entry', 404, hub.entry_switch, LIVING, 999, True)
        self.refused('unknown_entry', 404, hub.entry_delete, STAIRS, first['id'])          # the entry of another unit
        self.refused('unknown_unit', 404, add, '0x0000000000000000', entry('07:00', 'heat'))
        hub.entry_delete(LIVING, first['id'])
        self.assertEqual([e['time'] for e in rig.schedule(rig.living)['entries']], ['06:45'])
        for minute in range(49):
            add(LIVING, entry(f'10:{minute:02}', 'heat'))
        self.refused('full', 409, add, LIVING, entry('11:00', 'heat'))

    @virtual
    async def test_a_change_that_cannot_be_written_is_refused(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, entry('06:30', 'heat'))
        path, rig.store.path = rig.store.path, str(rig.config.data_dir / 'missing' / 'mqtt-web-ui.json')
        self.refused('storage', 507, rig.hub.entry_add, LIVING, entry('07:00', 'heat'))
        self.refused('storage', 507, rig.hub.schedule_switch, LIVING, False)
        state = rig.schedule(rig.living)
        self.assertEqual(([e['time'] for e in state['entries']], state['on']), (['06:30'], True))
        rig.store.path = path
        rig.hub.entry_add(LIVING, entry('07:00', 'heat'))
        self.assertEqual(len(rig.schedule(rig.living)['entries']), 2)


if __name__ == '__main__':
    unittest.main()
