"""Tests of the service as it runs in its container: with a real Mosquitto, and over HTTP.

run.sh starts the containers. The service under test runs with TIME_SCALE=0.1: its delays are 10 times shorter,
so a unit is marked after 3 seconds. Each test starts with the 2 fake units in their first state.
"""
import asyncio
import time
import unittest

import live
from live import LIVING, SERVICE, STAIRS

COOKIE = '; Max-Age=34560000; Path=/; SameSite=Lax'
JSON = {'Content-Type': 'application/json'}


class Files(live.Case):

    async def test_the_page_and_its_2_scripts(self):
        status, text, headers = await self.api.call('GET', '/')
        build = (await self.api.state())['build']
        self.assertEqual((status, headers['Content-Type'], headers['Cache-Control'], headers['ETag']),
                         (200, 'text/html; charset=utf-8', 'no-cache', f'"{build}"'))
        self.assertIn(f'<meta name="build" content="{build}">', text)
        self.assertNotIn('@@', text)
        self.assertEqual(headers['Content-Security-Policy'],
                         "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.assertEqual((headers['X-Content-Type-Options'], headers['X-Frame-Options']), ('nosniff', 'DENY'))
        self.assertNotIn('Set-Cookie', headers)
        status, text, _headers = await self.api.call('GET', '/', headers={'If-None-Match': f'"{build}"'})
        self.assertEqual((status, text), (304, ''))
        for path, start in (('/core.js', '/* The page of mqtt-web-ui'), ('/themes.js', '/* What the themes draw')):
            status, text, headers = await self.api.call('GET', path)
            self.assertEqual((status, headers['Content-Type'], text[:len(start)]), (200, 'text/javascript; charset=utf-8', start))
        for path in ('/shell.html', '/page/core.js', '/built/index.html', '/index.html', '/service/web.py', '/api', '/api/units'):
            self.assertEqual((await self.call('GET', path))[0], 404, path)
        self.assertEqual((await self.api.call('GET', '/api/state'))[2]['Cache-Control'], 'no-store')

    async def test_the_2_cookies(self):
        status, text, headers = await self.api.call('POST', '/prefs?theme=paper')
        self.assertEqual((status, text, headers.getall('Set-Cookie')), (204, '', ['heatpump_theme=paper' + COOKIE]))
        _status, _text, headers = await self.api.call('POST', '/prefs?lang=fr&theme=owls')
        self.assertEqual(sorted(headers.getall('Set-Cookie')), ['heatpump_lang=fr' + COOKIE, 'heatpump_theme=owls' + COOKIE])
        for bad in ('/prefs', '/prefs?theme=', '/prefs?theme=%3Cb%3E', '/prefs?color=red', '/prefs?theme=paper&x=1', '/prefs?theme=' + 33 * 'a',
                    '/prefs?theme=Paper', '/prefs?theme=a%0d%0aSet-Cookie:x=1', '/prefs?lang=fr;Domain=example.org'):
            status, content, headers = await self.api.call('POST', bad)
            self.assertEqual((status, content, 'Set-Cookie' in headers), (400, {'error': 'invalid'}, False), bad)
        # a visit renews the 2 cookies that the browser sends, for 400 more days, and no other one
        _status, _text, headers = await self.api.call('GET', '/', headers={'Cookie': 'heatpump_theme=remote; other=1; heatpump_lang=no'})
        self.assertEqual(sorted(headers.getall('Set-Cookie')), ['heatpump_lang=no' + COOKIE, 'heatpump_theme=remote' + COOKIE])
        _status, _text, headers = await self.api.call('GET', '/', headers={'Cookie': 'heatpump_theme=Not_A_Word!'})
        self.assertNotIn('Set-Cookie', headers)

    async def test_who_may_ask(self):
        press = {'setting': 'fan', 'value': 'low'}
        path = f'/api/units/{LIVING}/set'
        # the address that the browser used must be an address of this server
        for host, expected in (('heatpump.attacker.example', 403), ('attacker.example:8090', 403), ('192.168.1.66:8090', 200), ('potager:8090', 200),
                               ('[fd00::1]:8090', 200), ('potager', 200), ('', 403)):
            self.assertEqual((await self.call('GET', '/api/state', headers={'Host': host}))[0], expected, host)
        self.assertEqual((await self.call('GET', '/', headers={'Host': 'attacker.example'}))[0], 403)
        # a request that changes something must come from the page itself, and be JSON
        self.assertEqual(await self.call('POST', path, press, headers={'Origin': 'http://attacker.example'}), (403, {'error': 'origin'}))
        self.assertEqual(await self.call('POST', path, press, headers={'Sec-Fetch-Site': 'cross-site'}), (403, {'error': 'origin'}))
        self.assertEqual(await self.call('POST', '/prefs?theme=paper', headers={'Origin': 'http://attacker.example'}), (403, {'error': 'origin'}))
        self.assertEqual(await self.call('POST', path, press, headers={'Origin': 'http://['}), (403, {'error': 'origin'}))        # not an address
        self.assertEqual(await self.call('POST', path, raw='{"setting": "fan", "value": "low"}', headers={'Content-Type': 'text/plain'}), (415, {'error': 'invalid'}))
        self.assertEqual(await self.call('POST', path, raw='{"setting": ', headers=JSON), (400, {'error': 'invalid'}))
        self.assertEqual(await self.call('POST', path, raw='["fan", "low"]', headers=JSON), (400, {'error': 'invalid'}))
        self.assertEqual((await self.call('POST', path, raw='{"setting": "' + 5000 * 'x' + '"}', headers=JSON))[0], 413)
        self.assertEqual(await self.call('POST', path, {'setting': 'fan', 'value': 'fast'}), (400, {'error': 'invalid'}))
        self.assertEqual(await self.call('POST', '/api/units/0x0000000000000000/set', press), (404, {'error': 'unknown_unit'}))
        self.assertEqual((await self.call('PUT', path, press))[0], 405)
        self.assertEqual((await self.call('DELETE', f'/api/units/{LIVING}/entries/' + 5000 * '9'))[0], 404)       # no entry has such an id
        await asyncio.sleep(0.5)
        self.assertEqual(self.z2m.asked(self.living), [])
        self.assertEqual((await self.call('POST', path, press, headers={'Origin': SERVICE}))[0], 202)
        await live.until(lambda: self.living.fan == 'low', what='the fan speed of the unit')


class Presses(live.Case):

    async def test_a_press_goes_to_the_unit_and_every_page_sees_it(self):
        async with self.api.events() as events:
            self.assertEqual(events.headers['Content-Type'], 'text/event-stream; charset=utf-8')
            hello = await events.next('hello')
            self.assertEqual((hello['build'], round(hello['tick'], 3)), ((await self.api.state())['build'], 1.0))
            tick = await events.next('tick')
            self.assertEqual(sorted(tick), ['date', 'dow', 'hm', 't'])
            self.assertLess(abs(tick['t'] - time.time()), 5)
            self.assertEqual(await events.next('hub'), {'link': 'ok', 'order': [LIVING, STAIRS]})
            for name in ('unit', 'sched', 'hist', 'unit', 'sched', 'hist'):
                self.assertEqual((await events.next())[0], name)
            status, unit = await self.call('POST', f'/api/units/{LIVING}/set', {'setting': 'mode', 'value': 'cool'})
            self.assertEqual((status, unit['mode'], unit['sending']), (202, 'heat', [['mode', 'cool']]))
            done = await events.next('unit', lambda u: u['addr'] == LIVING and u['mode'] == 'cool' and u['sending'] == [])
            self.assertGreater(done['rev'], unit['rev'])
            line = (await events.next('hist', lambda h: h['addr'] == LIVING))['items'][0]
            self.assertEqual((line['src'], line['c']), ('page', [{'k': 'mode', 'v': 'cool'}]))
            await events.next('unit', lambda u: u['addr'] == LIVING and u['cool'] == 24.0)        # the round that follows
            started = time.monotonic()
            await events.next('tick')
            await events.next('tick')
            self.assertLess(time.monotonic() - started, 2.5)       # a line at least every second, here
        self.assertEqual(self.living.mode, 'cool')
        await live.until(self.pages_are(0), seconds=2, what='the service to see that the page closed')

    async def test_the_rounds_are_closer_while_a_page_is_open(self):
        await asyncio.sleep(1.2)
        self.z2m.bridge.got.clear()
        async with self.api.events():
            await asyncio.sleep(13)             # 130 seconds for the service: a round at once, then 1 per minute
            self.assertEqual((await self.api.state())['pages'], 1)
        rounds = self.z2m.asked(self.living).count('system_mode')
        self.assertIn(rounds, (3, 4))
        self.z2m.bridge.got.clear()
        await asyncio.sleep(13)                 # no page: 1 round per 5 minutes
        self.assertLessEqual(self.z2m.asked(self.living).count('system_mode'), 1)


class Schedule(live.Case):

    async def test_the_entries(self):
        base = f'/api/units/{STAIRS}'
        status, sched = await self.call('POST', base + '/entries', {'time': '06:30', 'days': [1, 0], 'mode': 'heat', 'target': 20.5})
        first = sched['entries'][0]
        self.assertEqual((status, sched['on'], first), (201, True, {'id': first['id'], 'time': '06:30', 'days': [0, 1], 'mode': 'heat', 'target': 20.5, 'on': True}))
        self.assertEqual(sched['next']['c'], [{'k': 'mode', 'v': 'heat'}, {'k': 'temp', 'v': 20.5}])
        status, sched = await self.call('POST', base + '/entries', {'time': '06:30', 'days': [0, 1], 'mode': 'heat', 'target': 20.5})
        self.assertEqual((status, sched['entries']), (201, [first]))        # the same entry sent twice is 1 entry
        self.assertEqual(await self.call('POST', base + '/entries', {'time': '06:30', 'days': [1], 'mode': 'cool', 'target': None}), (409, {'error': 'clash'}))
        self.assertEqual(await self.call('POST', base + '/entries', {'time': '06:30', 'days': [1], 'mode': 'off', 'target': 20}), (409, {'error': 'no_target'}))
        self.assertEqual(await self.call('POST', base + '/entries', {'time': '25:00', 'days': [1], 'mode': 'off'}), (400, {'error': 'invalid'}))
        entry = f"{base}/entries/{first['id']}"
        status, sched = await self.call('PUT', entry, {'on': False})
        self.assertEqual((status, sched['entries'][0]['on'], sched['next']), (200, False, None))
        status, sched = await self.call('PUT', entry, {'time': '07:00', 'days': [5, 6], 'mode': None, 'target': 19})
        self.assertEqual((status, sched['entries'][0]), (200, {'id': first['id'], 'time': '07:00', 'days': [5, 6], 'mode': None, 'target': 19.0, 'on': False}))
        self.assertEqual(await self.call('PUT', entry, {'on': 'yes'}), (400, {'error': 'invalid'}))
        status, sched = await self.call('PUT', base + '/schedule', {'on': False})
        self.assertEqual((status, sched['on']), (200, False))
        self.assertEqual(await self.call('PUT', base + '/schedule', {}), (400, {'error': 'invalid'}))
        status, sched = await self.call('DELETE', entry)
        self.assertEqual((status, sched['entries']), (200, []))
        self.assertEqual(await self.call('DELETE', entry), (404, {'error': 'unknown_entry'}))
        self.assertEqual((await self.call('PUT', base + '/entries/first', {'on': True}))[0], 404)
        self.assertEqual(await self.call('POST', '/api/units/0x0000000000000000/entries', {'time': '06:30', 'days': [1], 'mode': 'heat'}), (404, {'error': 'unknown_unit'}))

    async def test_an_entry_at_its_time(self):
        """The entry is set to the next minute of the clock of the service: the test waits for it, up to 70 seconds."""
        now = (await self.api.state())['hub']['now']
        at = now['t'] - now['t'] % 60 + (60 if now['t'] % 60 < 50 else 120)
        hm = time.strftime('%H:%M', time.gmtime(at + (int(now['hm'][:2]) * 60 + int(now['hm'][3:]) - (now['t'] % 86400) // 60) * 60))
        status, sched = await self.call('POST', f'/api/units/{STAIRS}/entries', {'time': hm, 'days': [now['dow']], 'mode': 'heat', 'target': 21})
        self.assertEqual((status, sched['next']['t'], sched['next']['hm']), (201, at, hm))
        await live.until(lambda: self.stairs.heat == 21.0, seconds=at - time.time() + 10, what='the target of the entry')
        self.assertEqual(self.stairs.mode, 'heat')
        self.assertLess(abs(time.time() - at), 5)
        await asyncio.sleep(0.3)
        self.assertEqual(await self.api.history(STAIRS), [{'src': 'schedule', 'at': [hm], 'c': [{'k': 'mode', 'v': 'heat'}, {'k': 'temp', 'v': 21.0}]}])


class Failures(live.Case):

    async def test_a_unit_without_power(self):
        self.stairs.powered = False
        self.assertEqual((await self.call('POST', f'/api/units/{STAIRS}/set', {'setting': 'mode', 'value': 'heat'}))[0], 202)
        await asyncio.sleep(2.5)
        self.assertFalse((await self.api.unit(STAIRS))['marked'])
        await live.until(lambda: self.marked(STAIRS), seconds=3, what='the mark of the unit')
        self.assertEqual(await self.api.history(STAIRS, 2), [{'src': 'page', 'c': [{'k': 'mode', 'v': 'heat'}], 'res': 'noconf'}, {'src': 'unit', 'ev': 'lost'}])
        self.assertFalse((await self.api.unit(LIVING))['marked'])
        self.assertEqual(await self.call('POST', f'/api/units/{STAIRS}/set', {'setting': 'mode', 'value': 'heat'}), (409, {'error': 'no_answer'}))
        self.stairs.powered = True
        status, unit = await self.call('POST', f'/api/units/{STAIRS}/ask')
        self.assertEqual((status, unit['asking']), (202, True))
        await live.until(lambda: self.marked(STAIRS, False), seconds=3, what='the answer of the unit')
        self.assertEqual(await self.api.history(STAIRS), [{'src': 'unit', 'ev': 'back'}])

    async def marked(self, addr, expected=True):
        return (await self.api.unit(addr))['marked'] is expected

    async def test_messages_that_zigbee2mqtt_does_not_publish(self):
        """Another program connected to Mosquitto publishes them to the topics that the service reads. The service
        leaves them out and goes on: each of the first 2 would stop a program that trusts what it parses."""
        topic = f'zigbee2mqtt/{self.living.name}'
        for text in ('{"local_temperature": 1' + 400 * '0' + '}', 100000 * '[', '{"system_mode": ', 'online', '{"local_temperature": {"a": [1]}}'):
            self.z2m.raw(topic, text)
        self.z2m.raw('zigbee2mqtt/bridge/devices', 100000 * '[')
        self.z2m.bridge.remote(self.living, local=22.5)                # then the unit sends a value by itself
        await live.until(lambda: self.local(LIVING, 22.5), what='the value that the unit sent after these messages')
        self.assertEqual((await self.api.state())['hub']['order'], [LIVING, STAIRS])

    async def test_zigbee2mqtt_stops_and_starts(self):
        self.z2m.bridge.stop()
        await live.until(self.link_is('down'), what='the service to see that Zigbee2MQTT stopped')
        self.assertEqual(await self.call('POST', f'/api/units/{LIVING}/set', {'setting': 'mode', 'value': 'cool'}), (409, {'error': 'unreachable'}))
        self.assertEqual(await self.call('POST', f'/api/units/{LIVING}/ask'), (409, {'error': 'unreachable'}))
        status, sched = await self.call('PUT', f'/api/units/{LIVING}/schedule', {'on': False})        # the schedule can still be edited
        self.assertEqual((status, sched['on']), (200, False))
        self.z2m.bridge.got.clear()
        self.living.local = 23.5
        started = time.monotonic()
        self.z2m.bridge.start()
        await live.until(self.link_is('ok'), what='the service to use Zigbee2MQTT again')
        self.assertGreater(time.monotonic() - started, 1.4)            # what Zigbee2MQTT saved passes first: 15 seconds for the service
        await live.until(lambda: self.local(LIVING, 23.5), what='a round')
        self.assertFalse((await self.api.unit(LIVING))['marked'])

    def link_is(self, expected):
        async def check():
            return (await self.api.state())['hub']['link'] == expected
        return check

    async def local(self, addr, expected):
        return (await self.api.unit(addr))['local'] == expected

    async def test_a_unit_is_removed_and_added(self):
        del self.z2m.bridge.units[self.stairs.name]
        self.z2m.bridge.announce()
        await live.until(lambda: self.order([LIVING]), what='the list without the unit')
        self.z2m.bridge.add(self.stairs)
        self.z2m.bridge.announce()
        await live.until(lambda: self.order([LIVING, STAIRS]), what='the list with the unit')
        await live.until(lambda: self.local(STAIRS, 18.5), what='the first round of the new unit')

    async def order(self, expected):
        return (await self.api.state())['hub']['order'] == expected


if __name__ == '__main__':
    unittest.main()
