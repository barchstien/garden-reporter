"""Tests of the rules of the service: the rounds, the unit that does not answer, the button presses, the history.

Each test runs the real Hub against the fake Zigbee2MQTT of fake.py, on a clock that jumps (rig.py): the 15 seconds
of a silent unit and the 2 hours of a late schedule entry take no time. test_schedule.py holds the tests of the schedule.
"""
import asyncio
import unittest

import fake
from rig import LIVING, ROUND_COOL, ROUND_HEAT, ROUND_OFF, STAIRS, virtual
from service.hub import Refused


class Rounds(unittest.TestCase):

    @virtual
    async def test_first_round_reads_every_value(self, rig):
        rig.bridge.start()
        rig.connect()
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)
        self.assertEqual(rig.asked(rig.stairs), ROUND_OFF)         # a unit that is off is asked for no target
        living = rig.state(rig.living)
        self.assertEqual({k: living[k] for k in ('mode', 'frost', 'heat', 'cool', 'local', 'fan', 'flap', 'lqi', 'marked', 'sending')},
                         {'mode': 'heat', 'frost': False, 'heat': 20.0, 'cool': None, 'local': 20.5, 'fan': 'auto', 'flap': 'swing',
                          'lqi': 200, 'marked': False, 'sending': []})
        stairs = rig.state(rig.stairs)
        self.assertEqual((stairs['mode'], stairs['heat'], stairs['fan'], stairs['flap']), ('off', None, 'low', '2'))
        self.assertEqual(rig.hub.hub_state()['link'], 'ok')
        self.assertEqual(rig.hub.order(), [LIVING, STAIRS])          # in the order of the names
        self.assertEqual(rig.history(rig.living), [])

    @virtual
    async def test_what_zigbee2mqtt_remembers_is_not_a_reading(self, rig):
        """A publication holds everything that Zigbee2MQTT remembers. The service takes from it only the value that it asked for."""
        rig.living.remember_all()
        rig.living.cache['occupied_cooling_setpoint'] = 29.0        # old, and the unit would refuse to give it in heat mode
        rig.living.refused = {'occupied_heating_setpoint', 17011}
        await rig.start()
        await asyncio.sleep(10)                 # each of the 2 refused requests takes its 5 seconds
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['local'], state['fan']), ('heat', 20.5, 'auto'))
        self.assertIsNone(state['heat'])        # refused: the page shows "–"
        self.assertIsNone(state['cool'])        # never asked
        self.assertEqual(state['flap'], 'swing')
        rig.living.swing = 0
        await asyncio.sleep(300)
        self.assertIsNone(rig.state(rig.living)['flap'])        # the swing is off, and the unit refuses to give the position
        self.assertFalse(rig.state(rig.living)['marked'])

    @virtual
    async def test_a_value_that_the_unit_sends_by_itself_during_a_round(self, rig):
        """Nothing tells which request a publication answers. One that the unit makes by itself during a round is taken
        for the answer in wait, and each answer then comes 1 request late. The round still gets every value: also
        the cooling target, which the service never asked before, and whose answer comes while the next request waits."""
        await rig.start()
        self.assertIsNone(rig.state(rig.living)['cool'])
        rig.bridge.remote(rig.living, mode='cool')      # the remote control: the unit sends its new mode, and a round starts
        await asyncio.sleep(0.1)
        rig.bridge.remote(rig.living, local=21.0)       # the unit sends its temperature while the first request waits
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ROUND_COOL)
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['cool'], state['local']), ('cool', 24.0, 21.0))
        self.assertEqual(rig.history(rig.living), ['elsewhere mode=cool temp=24.0'])

    @virtual
    async def test_a_round_every_5_minutes_and_every_minute_while_a_page_is_open(self, rig):
        await rig.start()
        await asyncio.sleep(290)
        self.assertEqual(rig.asked(rig.living), [])
        await asyncio.sleep(15)
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)
        rig.hub.set_pages(1)                    # a page opens: a round at once
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT * 2)
        await asyncio.sleep(180)
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT * 5)
        rig.hub.set_pages(2)                    # a second page, less than 10 seconds after a round: no round for it
        rig.sent.clear()
        await asyncio.sleep(0)
        rig.hub.set_pages(0)
        await asyncio.sleep(290)
        self.assertLessEqual(len(rig.asked(rig.living)), len(ROUND_HEAT))

    @virtual(only=frozenset({LIVING}))
    async def test_only_the_units_that_are_allowed(self, rig):
        await rig.start()
        self.assertEqual(rig.hub.order(), [LIVING])
        self.assertEqual(rig.asked(rig.stairs), [])
        with self.assertRaises(Refused) as refusal:
            rig.hub.press(STAIRS, 'mode', 'heat')
        self.assertEqual((refusal.exception.code, refusal.exception.status), ('unknown_unit', 404))

    @virtual
    async def test_a_unit_is_renamed_added_removed(self, rig):
        await rig.start()
        rig.hub.entry_add(LIVING, {'time': '07:00', 'days': [0], 'mode': 'heat', 'target': None})
        del rig.bridge.units['Living Room Heat Pump']
        rig.living.name = 'Salon'
        rig.bridge.add(rig.living)
        rig.bridge.announce()
        await asyncio.sleep(5)
        self.assertEqual(rig.state(rig.living)['name'], 'Salon')
        self.assertEqual(len(rig.schedule(rig.living)['entries']), 1)      # the schedule belongs to the address
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)                 # asked under its new name
        del rig.bridge.units['Up The Stairs Heat Pump']
        rig.bridge.announce()
        await asyncio.sleep(1)
        self.assertEqual(rig.hub.order(), [LIVING])
        rig.bridge.add(rig.stairs)
        rig.bridge.announce()
        await asyncio.sleep(5)
        self.assertEqual(rig.hub.order(), [LIVING, STAIRS])
        self.assertEqual(rig.state(rig.stairs)['mode'], 'off')


class Silence(unittest.TestCase):

    @virtual
    async def test_a_unit_without_power_is_marked_after_2_silent_rounds(self, rig):
        rig.living.powered = False
        rig.bridge.start()
        rig.connect()
        await asyncio.sleep(29)
        self.assertFalse(rig.state(rig.living)['marked'])
        await asyncio.sleep(2)
        self.assertTrue(rig.state(rig.living)['marked'])
        self.assertEqual(rig.asked(rig.living), ['get system_mode'] * 2)       # 1 request per silent round, not 8
        self.assertEqual(rig.history(rig.living), ['unit lost'])
        self.assertFalse(rig.state(rig.stairs)['marked'])
        with self.assertRaises(Refused) as refusal:
            rig.hub.press(LIVING, 'mode', 'cool')
        self.assertEqual(refusal.exception.code, 'no_answer')
        # a marked unit is asked at the times of the rounds, without the second round
        await asyncio.sleep(600)
        self.assertEqual(rig.asked(rig.living), ['get system_mode'] * 4)
        self.assertEqual(rig.history(rig.living), ['unit lost'])
        # the power comes back: the next round is answered
        rig.living.powered = True
        await asyncio.sleep(300)
        state = rig.state(rig.living)
        self.assertEqual((state['marked'], state['mode'], state['heat'], state['flap']), (False, 'heat', 20.0, 'swing'))
        self.assertEqual(rig.history(rig.living), ['unit lost', 'unit back'])

    @virtual
    async def test_a_marked_unit_that_sends_a_value_by_itself_is_asked_at_once(self, rig):
        await rig.start()
        rig.living.powered = False
        await asyncio.sleep(400)
        self.assertTrue(rig.state(rig.living)['marked'])
        rig.sent.clear()
        rig.living.powered = True
        rig.bridge.remote(rig.living, local=19.0)
        await asyncio.sleep(5)
        self.assertFalse(rig.state(rig.living)['marked'])
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)
        self.assertEqual(rig.state(rig.living)['local'], 19.0)
        self.assertEqual(rig.history(rig.living), ['unit lost', 'unit back'])

    @virtual
    async def test_a_unit_that_sends_values_and_answers_no_request_keeps_its_mark(self, rig):
        """For example a radio link that works in 1 direction. The mark does not leave and come back at each value
        that the unit sends: the history keeps its other lines."""
        await rig.start()
        rig.living.refused = set(fake.PROPERTIES) | set(fake.ATTRIBUTES)
        await asyncio.sleep(400)
        self.assertEqual(rig.history(rig.living), ['unit lost'])
        for count in range(30):
            rig.sent.clear()
            rig.bridge.remote(rig.living, local=19.0 + count % 2)       # the unit sends the temperature that it measures
            await asyncio.sleep(180)
            self.assertEqual(rig.asked(rig.living), ['get system_mode'])       # each value starts 1 round
            self.assertTrue(rig.state(rig.living)['marked'])
        self.assertEqual(rig.state(rig.living)['local'], 20.0)         # the value that it sent is shown
        self.assertEqual(rig.history(rig.living), ['unit lost'])
        rig.living.refused = set()
        rig.bridge.remote(rig.living, local=21.0)
        await asyncio.sleep(5)
        self.assertFalse(rig.state(rig.living)['marked'])
        self.assertEqual(rig.history(rig.living), ['unit lost', 'unit back'])

    @virtual
    async def test_ask_now_pressed_while_a_round_waits_for_its_answer(self, rig):
        await rig.start()
        rig.living.powered = False
        await asyncio.sleep(400)
        rig.sent.clear()
        while not rig.asked(rig.living):        # the next round of the marked unit sends its request
            await asyncio.sleep(1)
        rig.living.powered = True               # the power comes back after that request left
        rig.hub.ask(LIVING)
        await asyncio.sleep(13)
        state = rig.state(rig.living)
        self.assertEqual((state['asking'], state['marked'], rig.asked(rig.living)), (True, True, ['get system_mode']))
        await asyncio.sleep(7)                  # the round of the press follows the one that was waiting
        state = rig.state(rig.living)
        self.assertEqual((state['asking'], state['marked']), (False, False))
        self.assertEqual(rig.asked(rig.living), ['get system_mode'] + ROUND_HEAT)

    @virtual
    async def test_ask_now(self, rig):
        await rig.start()
        rig.living.powered = False
        await asyncio.sleep(400)
        rig.living.powered = True
        rig.sent.clear()
        rig.hub.ask(LIVING)
        self.assertTrue(rig.state(rig.living)['asking'])
        await asyncio.sleep(5)
        state = rig.state(rig.living)
        self.assertEqual((state['asking'], state['marked']), (False, False))
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)

    @virtual
    async def test_one_lost_request_does_not_mark(self, rig):
        await rig.start()
        rig.living.lose = 1
        await asyncio.sleep(320)                # the next round loses its first request; the round that follows at once is answered
        self.assertFalse(rig.state(rig.living)['marked'])
        self.assertEqual(rig.asked(rig.living), ['get system_mode'] + ROUND_HEAT)
        self.assertEqual(rig.history(rig.living), [])

    @virtual
    async def test_zigbee2mqtt_stops_and_starts(self, rig):
        await rig.start()
        rig.living.remember_all()
        rig.bridge.stop()
        self.assertEqual(rig.hub.hub_state()['link'], 'down')
        with self.assertRaises(Refused) as refusal:
            rig.hub.press(LIVING, 'mode', 'cool')
        self.assertEqual(refusal.exception.code, 'unreachable')
        await asyncio.sleep(1000)
        self.assertEqual(rig.sent, [])                                  # nothing is sent, and no unit is marked
        self.assertFalse(rig.state(rig.living)['marked'])
        rig.living.powered = False                                      # this unit lost its power meanwhile
        rig.living.cache['local_temperature'] = 12.0                    # what Zigbee2MQTT remembers of it is old
        rig.bridge.start()
        await asyncio.sleep(14)
        self.assertEqual(rig.hub.hub_state()['link'], 'down')          # the values that Zigbee2MQTT saved pass first
        self.assertEqual(rig.sent, [])
        self.assertEqual(rig.state(rig.living)['local'], 20.5)
        await asyncio.sleep(2)
        self.assertEqual(rig.hub.hub_state()['link'], 'ok')
        await asyncio.sleep(30)
        self.assertTrue(rig.state(rig.living)['marked'])
        self.assertFalse(rig.state(rig.stairs)['marked'])
        self.assertEqual(rig.asked(rig.stairs), ROUND_OFF)

    @virtual
    async def test_mosquitto_stops_and_starts(self, rig):
        await rig.start()
        with self.assertLogs('hub', 'WARNING') as logs:
            rig.disconnect()
        self.assertIn('the connection to Mosquitto is lost', logs.output[0])
        rig.retained.clear()                    # Mosquitto keeps nothing through a restart
        self.assertEqual(rig.hub.hub_state()['link'], 'down')
        await asyncio.sleep(400)
        rig.connect()
        await asyncio.sleep(60)
        self.assertEqual(rig.hub.hub_state()['link'], 'down')          # connected, and Zigbee2MQTT has not said "online" yet
        self.assertEqual(rig.sent, [])
        rig.bridge.start(cached=False)          # Zigbee2MQTT connects again, and publishes its state and its devices again
        await asyncio.sleep(20)
        self.assertEqual(rig.hub.hub_state()['link'], 'ok')
        self.assertEqual(rig.asked(rig.living), ROUND_HEAT)
        self.assertEqual(rig.history(rig.living), [])
        with self.assertNoLogs('hub', 'WARNING'):
            rig.hub.link_down(stopping=True)    # the service stops: the end of its connection is not a failure


class Presses(unittest.TestCase):

    @virtual
    async def test_mode(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'mode', 'cool')
        self.assertEqual(rig.state(rig.living)['sending'], [['mode', 'cool']])
        self.assertEqual(rig.state(rig.living)['mode'], 'heat')
        await asyncio.sleep(0.5)
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['sending']), ('cool', []))
        await asyncio.sleep(5)
        # the command, then a round that reads the target of the new mode
        self.assertEqual(rig.asked(rig.living), ['set system_mode=cool'] + ROUND_COOL)
        self.assertEqual(rig.state(rig.living)['cool'], 24.0)
        self.assertEqual(rig.living.mode, 'cool')
        self.assertEqual(rig.history(rig.living), ['page mode=cool'])
        rig.hub.press(LIVING, 'mode', 'cool')           # already so: no command
        await asyncio.sleep(5)
        self.assertEqual(rig.history(rig.living), ['page mode=cool'])
        self.assertNotIn('set system_mode=cool', rig.asked(rig.living)[1:])

    @virtual
    async def test_target(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'target', 21)
        await asyncio.sleep(1)
        self.assertEqual(rig.asked(rig.living), ['set occupied_heating_setpoint=21.0'])
        self.assertEqual(rig.state(rig.living)['heat'], 21.0)
        self.assertEqual(rig.history(rig.living), ['page temp=21.0'])
        await asyncio.sleep(20)
        rig.hub.press(LIVING, 'target', 21.5)           # within a minute: the same line of the history
        await asyncio.sleep(1)
        self.assertEqual(rig.history(rig.living), ['page temp=21.5'])
        await asyncio.sleep(90)
        rig.hub.press(LIVING, 'target', 22)
        await asyncio.sleep(1)
        self.assertEqual(rig.history(rig.living), ['page temp=21.5', 'page temp=22.0'])
        self.assertEqual(rig.state(rig.living)['kept'], 22.0)
        for value in (15.5, 30.5, 20.3, '20', True, None):
            with self.assertRaises(Refused) as refusal:
                rig.hub.press(LIVING, 'target', value)
            self.assertEqual((refusal.exception.code, refusal.exception.status), ('invalid', 400), value)
        with self.assertRaises(Refused) as refusal:
            rig.hub.press(STAIRS, 'target', 20)         # a unit that is off has no target
        self.assertEqual(refusal.exception.code, 'no_target')
        rig.hub.press(STAIRS, 'mode', 'cool')
        rig.hub.press(STAIRS, 'target', 17)             # accepted after the mode press, and 18 is the lowest target of a unit that cools
        await asyncio.sleep(10)
        self.assertEqual((rig.stairs.mode, rig.stairs.cool), ('cool', 18.0))
        self.assertEqual(rig.history(rig.stairs), ['page mode=cool', 'page temp=18.0'])

    @virtual
    async def test_fan_speed_and_quiet(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'fan', 'quiet')
        await asyncio.sleep(1)
        self.assertEqual(rig.state(rig.living)['sending'], [['fan', 'quiet']])     # no confirmation before the attribute read
        await asyncio.sleep(2)
        self.assertEqual(rig.asked(rig.living), ['set quiet_fan=True', 'read 4096'])
        state = rig.state(rig.living)
        self.assertEqual((state['fan'], state['sending']), ('quiet', []))
        rig.sent.clear()
        rig.hub.press(LIVING, 'fan', 'high')            # the quiet speed off, then the speed
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ['set quiet_fan=False', 'read 4096', 'set fan_mode=high'])
        self.assertEqual((rig.living.quiet, rig.living.fan), (0, 'high'))
        self.assertEqual(rig.state(rig.living)['fan'], 'high')
        self.assertEqual(rig.history(rig.living), ['page fan=quiet', 'page fan=high'])

    @virtual
    async def test_the_speed_is_sent_after_the_quiet_speed_even_when_the_service_holds_it(self, rig):
        """A unit that leaves the quiet speed is on a speed that it chooses: the speed of before is not a reading any more."""
        rig.living.quiet = 1
        await rig.start()
        self.assertEqual(rig.state(rig.living)['fan'], 'quiet')
        rig.hub.press(LIVING, 'fan', 'auto')            # auto is the speed that the service read before
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ['set quiet_fan=False', 'read 4096', 'set fan_mode=auto'])
        self.assertEqual((rig.living.quiet, rig.living.fan), (0, 'auto'))
        self.assertEqual(rig.state(rig.living)['fan'], 'auto')
        self.assertEqual(rig.history(rig.living), ['page fan=auto'])

    @virtual
    async def test_air_direction(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'flap', '3')              # the swing off, then the position
        await asyncio.sleep(8)
        self.assertEqual(rig.asked(rig.living), ['set swing_mode=off', 'read 17012', 'set ac_louver_position=three_quarters_open', 'read 17011'])
        self.assertEqual((rig.living.swing, rig.living.louver), (0, 3))
        self.assertEqual(rig.state(rig.living)['flap'], '3')
        rig.sent.clear()
        rig.hub.press(LIVING, 'flap', 'swing')
        await asyncio.sleep(4)
        self.assertEqual(rig.asked(rig.living), ['set swing_mode=on', 'read 17012'])
        self.assertEqual(rig.state(rig.living)['flap'], 'swing')
        self.assertEqual(rig.history(rig.living), ['page flap=3', 'page flap=swing'])

    @virtual
    async def test_frost_protection_on_and_off(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'mode', 'cool')
        await asyncio.sleep(10)
        rig.sent.clear()
        rig.hub.press(LIVING, 'frost', True)            # the mode heat, the 2 values to keep the target, the attribute, then a round
        await asyncio.sleep(10)
        self.assertEqual(rig.asked(rig.living), ['set system_mode=heat', 'read 17019', 'get occupied_heating_setpoint',
                                                 'write 17019=1', 'read 17019'] + ROUND_HEAT)
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['frost'], state['heat'], state['kept']), ('heat', True, 16.0, 20.0))
        self.assertEqual(rig.history(rig.living), ['page mode=cool', 'page frost=True'])
        with self.assertRaises(Refused) as refusal:
            rig.hub.press(LIVING, 'target', 21)         # no target to change in frost protection
        self.assertEqual(refusal.exception.code, 'no_target')
        await asyncio.sleep(600)
        self.assertEqual(rig.state(rig.living)['kept'], 20.0)       # the 16 of frost protection is not kept
        rig.sent.clear()
        rig.hub.press(LIVING, 'frost', False)           # the attribute, then the heating target that the service kept
        await asyncio.sleep(10)
        self.assertEqual(rig.asked(rig.living), ['write 17019=0', 'read 17019', 'set occupied_heating_setpoint=20.0'] + ROUND_HEAT)
        self.assertEqual((rig.living.frost, rig.living.heat), (0, 20.0))
        self.assertEqual(rig.history(rig.living)[2:], ['page mode=heat temp=20.0'])

    @virtual
    async def test_frost_protection_on_a_unit_that_was_off(self, rig):
        await rig.start()
        self.assertIsNone(rig.state(rig.stairs)['kept'])        # the service never saw this unit heat: it does not have its heating target
        rig.hub.press(STAIRS, 'frost', True)
        await asyncio.sleep(10)
        self.assertEqual(rig.asked(rig.stairs)[:5], ['set system_mode=heat', 'read 17019', 'get occupied_heating_setpoint', 'write 17019=1', 'read 17019'])
        state = rig.state(rig.stairs)
        self.assertEqual((state['frost'], state['heat'], state['kept']), (True, 16.0, 19.0))
        rig.hub.press(STAIRS, 'frost', False)
        await asyncio.sleep(10)
        self.assertEqual((rig.stairs.frost, rig.stairs.heat), (0, 19.0))
        self.assertEqual(rig.history(rig.stairs), ['page frost=True', 'page mode=heat temp=19.0'])

    @virtual
    async def test_the_16_of_frost_protection_is_not_kept_while_the_unit_does_not_say_that_it_is_on(self, rig):
        await rig.start()
        self.assertEqual(rig.state(rig.living)['kept'], 20.0)
        rig.bridge.remote(rig.living, frost=1, heat=16.0)      # switched on with the remote control: the unit sends nothing by itself
        rig.living.refused = {17019}                            # and it does not answer the request about frost protection
        await asyncio.sleep(320)                                # a round reads the target, 16
        state = rig.state(rig.living)
        self.assertEqual((state['heat'], state['frost'], state['kept']), (16.0, False, 20.0))
        rig.living.refused = set()
        await asyncio.sleep(300)
        state = rig.state(rig.living)
        self.assertEqual((state['frost'], state['kept']), (True, 20.0))
        self.assertEqual(rig.history(rig.living), ['elsewhere temp=16.0', 'elsewhere frost=True'])
        rig.hub.press(LIVING, 'frost', False)
        await asyncio.sleep(10)
        self.assertEqual((rig.living.frost, rig.living.heat), (0, 20.0))

    @virtual
    async def test_a_mode_press_ends_frost_protection(self, rig):
        await rig.start()
        rig.hub.press(LIVING, 'frost', True)
        await asyncio.sleep(10)
        rig.sent.clear()
        rig.hub.press(LIVING, 'mode', 'dry')
        await asyncio.sleep(10)
        self.assertEqual(rig.asked(rig.living)[:4], ['write 17019=0', 'read 17019', 'set occupied_heating_setpoint=20.0', 'set system_mode=dry'])
        self.assertEqual((rig.living.frost, rig.living.heat, rig.living.mode), (0, 20.0, 'dry'))
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['frost'], state['cool']), ('dry', False, 24.0))
        self.assertEqual(rig.history(rig.living), ['page frost=True', 'page mode=dry'])

    @virtual
    async def test_a_target_pressed_while_a_mode_is_being_sent(self, rig):
        """The page unlocks − and + as soon as a mode is pressed. A press on + that comes before the unit confirmed
        the mode is taken, and sent after the mode."""
        await rig.start()
        rig.hub.press(LIVING, 'frost', True)
        await asyncio.sleep(10)
        rig.hub.press(LIVING, 'mode', 'heat')           # ends frost protection, which the unit confirms 2 seconds later
        await asyncio.sleep(1)
        self.assertTrue(rig.state(rig.living)['frost'])
        rig.hub.press(LIVING, 'target', 21.5)
        self.assertEqual(rig.state(rig.living)['sending'], [['mode', 'heat'], ['target', 21.5]])
        await asyncio.sleep(20)
        self.assertEqual((rig.living.frost, rig.living.mode, rig.living.heat), (0, 'heat', 21.5))
        self.assertEqual(rig.history(rig.living), ['page frost=True', 'page mode=heat temp=20.0', 'page temp=21.5'])
        rig.hub.press(STAIRS, 'mode', 'heat')           # this unit is off, and has no target to change
        await asyncio.sleep(0.1)
        self.assertEqual(rig.state(rig.stairs)['mode'], 'off')
        rig.hub.press(STAIRS, 'target', 21)
        await asyncio.sleep(20)
        self.assertEqual((rig.stairs.mode, rig.stairs.heat), ('heat', 21.0))
        self.assertEqual(rig.history(rig.stairs), ['page mode=heat', 'page temp=21.0'])

    @virtual
    async def test_a_lost_command_is_not_applied_and_the_unit_is_not_marked(self, rig):
        await rig.start()
        rig.living.lose = 1
        rig.hub.press(LIVING, 'mode', 'cool')
        await asyncio.sleep(14)
        self.assertEqual(rig.state(rig.living)['sending'], [['mode', 'cool']])
        await asyncio.sleep(2)
        self.assertEqual(rig.state(rig.living)['sending'], [])      # 15 seconds: the page shows the previous value again
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ['set system_mode=cool'] + ROUND_HEAT)
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['marked']), ('heat', False))
        self.assertEqual(rig.history(rig.living), ['page mode=cool !noconf'])

    @virtual
    async def test_a_command_that_is_applied_without_its_confirmation(self, rig):
        """The round that follows a command without confirmation reads the new value: the command was applied."""
        await rig.start()
        rig.living.deaf = {'quiet_fan'}
        rig.hub.press(LIVING, 'fan', 'quiet')
        await asyncio.sleep(7.5)                # the 2 attribute reads, 2 and 7 seconds after the command, showed the previous value
        self.assertEqual(rig.state(rig.living)['sending'], [])
        rig.living.quiet = 1                    # the unit takes it now
        await asyncio.sleep(10)
        self.assertEqual(rig.state(rig.living)['fan'], 'quiet')
        self.assertEqual(rig.history(rig.living), ['page fan=quiet'])

    @virtual
    async def test_a_unit_that_goes_silent_is_marked_30_seconds_after_a_press(self, rig):
        await rig.start()
        rig.living.powered = False
        rig.hub.press(LIVING, 'target', 22)
        await asyncio.sleep(29)
        self.assertFalse(rig.state(rig.living)['marked'])
        await asyncio.sleep(2)
        state = rig.state(rig.living)
        self.assertEqual((state['marked'], state['heat'], state['sending']), (True, 20.0, []))
        self.assertEqual(rig.asked(rig.living), ['set occupied_heating_setpoint=22.0', 'get system_mode'])
        self.assertEqual(rig.history(rig.living), ['unit lost', 'page temp=22.0 !noconf'])

    @virtual
    async def test_the_last_press_wins_and_a_press_interrupts_a_round(self, rig):
        await rig.start()
        await asyncio.sleep(294.9)              # the next round starts 5 minutes after the first one
        rig.sent.clear()
        await asyncio.sleep(0.6)
        self.assertEqual(rig.asked(rig.living), ['get system_mode', 'get local_temperature', 'get fan_mode'])
        rig.hub.press(LIVING, 'target', 21)
        rig.hub.press(LIVING, 'target', 22)             # replaces the press that is not sent yet
        rig.hub.press(LIVING, 'fan', 'low')
        self.assertEqual(rig.state(rig.living)['sending'], [['target', 22.0], ['fan', 'low']])
        await asyncio.sleep(10)
        self.assertEqual(rig.asked(rig.living)[3:], ['set occupied_heating_setpoint=22.0', 'set fan_mode=low'] + ROUND_HEAT)
        self.assertEqual(rig.history(rig.living), ['page temp=22.0', 'page fan=low'])

    @virtual
    async def test_refused_presses(self, rig):
        await rig.start()
        for setting, value in (('mode', 'auto'), ('mode', None), ('fan', 'turbo'), ('flap', 3), ('flap', '5'), ('frost', 1), ('power', True), (None, None)):
            with self.assertRaises(Refused) as refusal:
                rig.hub.press(LIVING, setting, value)
            self.assertEqual((refusal.exception.code, refusal.exception.status), ('invalid', 400), (setting, value))
        with self.assertRaises(Refused) as refusal:
            rig.hub.press('0x0000000000000000', 'mode', 'heat')
        self.assertEqual(refusal.exception.status, 404)
        await asyncio.sleep(5)
        self.assertEqual(rig.sent, [])
        rig.bridge.stop()                               # a press that means nothing is refused as such, also for a unit out of reach
        for value, expected in (('auto', ('invalid', 400)), ('cool', ('unreachable', 409))):
            with self.assertRaises(Refused) as refusal:
                rig.hub.press(LIVING, 'mode', value)
            self.assertEqual((refusal.exception.code, refusal.exception.status), expected)
        for setting, value in (({'mode': 1}, 'heat'), (['mode'], 'heat'), ('mode', ['heat']), ('target', float('nan'))):
            with self.assertRaises(Refused) as refusal:
                rig.hub.press(LIVING, setting, value)
            self.assertEqual(refusal.exception.code, 'invalid', (setting, value))


class Elsewhere(unittest.TestCase):

    @virtual
    async def test_the_remote_control_changes_the_mode(self, rig):
        """The unit sends its mode by itself: the service runs a round at once, and the history says "elsewhere"."""
        await rig.start()
        rig.bridge.remote(rig.living, mode='cool', fan='high')
        await asyncio.sleep(5)
        self.assertEqual(rig.asked(rig.living), ROUND_COOL)
        state = rig.state(rig.living)
        self.assertEqual((state['mode'], state['cool'], state['fan']), ('cool', 24.0, 'high'))
        self.assertEqual(rig.history(rig.living), ['elsewhere mode=cool temp=24.0 fan=high'])

    @virtual
    async def test_the_remote_control_changes_what_the_unit_does_not_send(self, rig):
        """The heating target, the fan speed and the air direction are found by the next round."""
        await rig.start()
        rig.bridge.remote(rig.living, heat=23.0, swing=0, louver=4)
        await asyncio.sleep(5)
        self.assertEqual(rig.sent, [])
        self.assertEqual(rig.state(rig.living)['heat'], 20.0)
        await asyncio.sleep(300)
        state = rig.state(rig.living)
        self.assertEqual((state['heat'], state['flap']), (23.0, '4'))
        self.assertEqual(rig.history(rig.living), ['elsewhere temp=23.0 flap=4'])
        self.assertEqual(state['kept'], 23.0)

    @virtual
    async def test_a_unit_that_confirms_a_command_and_does_not_keep_it(self, rig):
        await rig.start()
        rig.living.forgets = {'fan_mode'}
        rig.hub.press(LIVING, 'fan', 'high')
        await asyncio.sleep(5)
        self.assertEqual(rig.state(rig.living)['fan'], 'high')         # Zigbee2MQTT confirmed
        await asyncio.sleep(300)
        self.assertEqual(rig.state(rig.living)['fan'], 'auto')         # the round read the unit
        self.assertEqual(rig.history(rig.living), ['page fan=high', 'elsewhere fan=auto'])

    @virtual
    async def test_the_measured_temperature_is_not_a_change_of_a_setting(self, rig):
        await rig.start()
        rig.bridge.remote(rig.living, local=21.5)
        await asyncio.sleep(5)
        self.assertEqual(rig.state(rig.living)['local'], 21.5)
        self.assertEqual(rig.sent, [])
        self.assertEqual(rig.history(rig.living), [])


if __name__ == '__main__':
    unittest.main()
