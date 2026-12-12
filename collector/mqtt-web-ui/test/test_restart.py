"""Tests around 2 restarts. run.sh runs the 3 classes in this order, and restarts a container between them:

  Before            leaves a schedule entry and a heating target in the service
  (Mosquitto restarts, and forgets what it kept: Zigbee2MQTT publishes it again when it connects)
  AfterMosquitto    the service found Mosquitto again by itself
  (the service is stopped, which must take a few seconds and end with status 0, then started)
  AfterService      the service kept its data file: the entry, the switch of the schedule, the history
"""
import unittest

import live
from live import LIVING, STAIRS

ENTRY = {'time': '06:30', 'days': [0, 1, 2, 3, 4], 'mode': 'heat', 'target': 21.0}


class Kept(live.Case):
    """The 3 classes share the entry of Before: the tests after it must find it, so it is not erased when they start."""

    async def clear(self):
        pass

    async def entries(self, addr):
        return [{k: entry[k] for k in ('time', 'days', 'mode', 'target', 'on')} for entry in (await self.sched(addr))['entries']]

    async def press_works(self):
        self.assertEqual((await self.call('POST', f'/api/units/{LIVING}/set', {'setting': 'fan', 'value': 'high'}))[0], 202)
        await live.until(lambda: self.living.fan == 'high', what='the fan speed of the unit')


class Before(Kept):

    async def clear(self):
        await self.api.clear_schedules()

    async def test_an_entry_and_a_target(self):
        self.assertEqual((await self.call('POST', f'/api/units/{STAIRS}/entries', ENTRY))[0], 201)
        self.assertEqual((await self.call('PUT', f'/api/units/{STAIRS}/schedule', {'on': False}))[0], 200)
        self.assertEqual((await self.call('POST', f'/api/units/{LIVING}/set', {'setting': 'target', 'value': 23.5}))[0], 202)
        await live.until(lambda: self.living.heat == 23.5, what='the target of the unit')
        await live.until(self.kept_is(23.5), what='the target kept by the service')

    def kept_is(self, value):
        async def check():
            return (await self.api.unit(LIVING))['kept'] == value
        return check


class AfterMosquitto(Kept):

    async def test_the_service_found_mosquitto_again(self):
        self.assertEqual(await self.entries(STAIRS), [{**ENTRY, 'on': True}])
        await self.press_works()


class AfterService(Kept):

    async def test_the_service_kept_its_data(self):
        self.assertEqual(await self.entries(STAIRS), [{**ENTRY, 'on': True}])
        self.assertFalse((await self.sched(STAIRS))['on'])
        self.assertEqual((await self.sched(LIVING))['entries'], [])
        history = await self.api.history(LIVING, 30)
        self.assertEqual(history[0], {'src': 'service', 'ev': 'started'})
        self.assertIn({'src': 'page', 'c': [{'k': 'temp', 'v': 23.5}]}, history[1:])       # what was done before is still told
        await self.press_works()


if __name__ == '__main__':
    unittest.main()
