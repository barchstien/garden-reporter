"""Tests of the page, in a headless browser, with the service as it runs in its container.

run.sh starts the containers. The browser reaches the service through a relay (live.Relay), which the tests cut and
freeze. Each test opens the page on the screen of a phone, in a browser profile of its own. Most tests end with
the console of the browser: a script error, or a file that the page is not allowed to load, fails the test.

The service under test runs with TIME_SCALE=0.1: it writes a line to the page every second, not every 10 seconds,
so the page says "No connection to the server" after 2.5 seconds of silence, not 25.
"""
import asyncio
import time
import unittest

import live
from live import LIVING, STAIRS

LIVING_NAME, STAIRS_NAME = 'Living Room Heat Pump', 'Up The Stairs Heat Pump'
MEASURED = '.readout .big'                  # the measured temperature, in the 2 themes that share their markup
TARGET = '.stepper-lg.main .value b'        # the target temperature
MODES = '.tiles button'                     # the 5 modes and frost protection
SET = f'/api/units/{LIVING}/set'


class Shown(live.PageCase):

    async def test_the_first_unit(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        self.assertEqual(await page.texts('.tab'), [LIVING_NAME, STAIRS_NAME])
        self.assertEqual(await page.texts('.tab.is-active'), [LIVING_NAME])
        self.assertEqual(await page.text(TARGET), '20.0 °C')
        self.assertEqual(await page.texts('.tiles .is-active'), ['Heat'])
        self.assertEqual(await page.text('details.more .sum'), 'Auto · Swing')
        self.assertEqual(await page.text('.statusline'), 'Signal 200/255 · Updated just now')
        self.assertEqual(await page.text('[data-text="next"]'), 'nothing planned')
        self.assertTrue(await page.js('document.getElementById("schedon").checked'))
        self.assertEqual(sorted(await page.classes()), ['lang-en', 'mode-heat', 'view-main'])
        for hidden in ('.banner', '.unit-alert', '.sending span', '.editor-lg', '[data-show="clock-apart"]', '.note', '.sched-item'):
            self.assertFalse(await page.shown(hidden), hidden)
        self.assertEqual(await page.js('[document.title, document.documentElement.lang, document.documentElement.dataset.theme]'),
                         ['heat-pump-control', 'en', 'owls'])
        # the page loads its 3 files and opens its connection: nothing else, and nothing from another server
        self.assertEqual(sorted(page.loaded()), ['/', '/core.js', '/events', '/themes.js'])
        self.assertEqual(page.sent(), [])
        self.assertEqual((await self.api.state())['pages'], 1)
        await page.shot('owls')
        self.no_error()

    async def test_the_other_unit(self):
        page = await self.open()
        await page.click(f'[data-action="unit:{STAIRS}"]')
        await page.wait_text(MEASURED, '18.5°C')
        self.assertEqual(await page.texts('.tab.is-active'), [STAIRS_NAME])
        self.assertEqual(await page.texts('.tiles .is-active'), ['Off'])
        self.assertEqual(await page.text(TARGET), '– °C')               # a unit that is off has no target
        self.assertTrue(await self.locked('.stepper-lg.main button'))
        self.assertIn('sp-off', await page.classes())
        self.assertEqual(await page.text('details.more .sum'), 'Low · rather high')
        await page.reload()                 # in the same tab of the browser, the page comes back on the unit that it showed
        await page.wait_text('.tab.is-active', STAIRS_NAME)
        await page.wait_text(MEASURED, '18.5°C')
        self.no_error()

    async def test_the_time_of_the_server_when_the_phone_has_another_time(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        self.assertFalse(await page.shown('[data-show="clock-apart"]'))
        before = (await self.api.state())['hub']['now']['hm']
        await page.zone('America/New_York')         # the phone travels: the page draws again at the next line of the service
        await page.wait('document.querySelector("[data-show=\\"clock-apart\\"]").getClientRects().length > 0')
        text = await page.text('[data-show="clock-apart"]')
        after = (await self.api.state())['hub']['now']['hm']
        self.assertIn(text, ('Time of the server: ' + before, 'Time of the server: ' + after))
        self.no_error()

    async def test_the_lists_stay_in_place_when_the_page_is_drawn_again(self):
        """A finger that is down on a tab or on a line keeps its press: the page replaces a list only when it changed."""
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        count = await page.js('(function () { var all = document.querySelectorAll(".tab, .hist-row, #prefs button");'
                              ' [].forEach.call(all, function (el) { el.setAttribute("data-kept", "1"); }); return all.length; })()')
        self.assertGreaterEqual(count, 2 + 1 + 3)
        self.z2m.bridge.remote(self.living, local=21.0)
        await page.wait_text(MEASURED, '21.0°C')
        await asyncio.sleep(2.5)            # 2 lines of the service: each one draws the page again
        self.assertEqual(await page.js('document.querySelectorAll("[data-kept]").length'), count)
        self.no_error()


class Pressed(live.PageCase):

    async def test_a_mode(self):
        self.z2m.bridge.DELAY = 0.4         # the unit takes its time: the page shows "sending…" meanwhile
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await page.click('[data-action="mode:cool"]')
        self.assertEqual(await page.texts('.tiles .is-active'), ['Cool'])          # at once
        self.assertEqual(await page.text('.sending span'), 'sending…')
        await live.until(lambda: self.living.mode == 'cool', what='the mode of the unit')
        await self.settled()
        self.assertFalse(await page.shown('.sending span'))
        await page.wait_text(TARGET, '24.0 °C')         # the cooling target, which the service reads after the change of mode
        self.assertEqual(await page.texts('.tiles .is-active'), ['Cool'])
        self.assertIn('mode-cool', await page.classes())
        self.assertEqual(await self.history(), [['Cool', 'this page']])
        self.assertEqual(page.sent(), [('POST', SET)])
        self.no_error()

    async def test_plus_3_times_is_1_command(self):
        page = await self.open()
        await page.wait_text(TARGET, '20.0 °C')
        for _ in range(3):
            await page.click('[data-action="temp:+"]')
        self.assertEqual(await page.text(TARGET), '21.5 °C')            # at once
        await live.until(lambda: self.living.heat == 21.5, what='the target of the unit')
        await self.settled()
        self.assertEqual(await page.text(TARGET), '21.5 °C')
        self.assertEqual(page.sent(), [('POST', SET)])                  # sent when 0.6 second passed without a press
        self.assertEqual(self.commands(self.living), [{'occupied_heating_setpoint': 21.5}])
        self.assertEqual(await self.history(), [['21.5 °C', 'this page']])
        self.no_error()

    async def test_plus_then_a_mode_reach_the_unit_in_that_order(self):
        """+ waits 0.6 second for another press. A mode pressed in that time does not overtake it: the new target
        is for the mode that the unit had when + was pressed."""
        page = await self.open()
        await page.wait_text(TARGET, '20.0 °C')
        await page.click('[data-action="temp:+"]')
        await page.click('[data-action="mode:cool"]')
        await live.until(lambda: self.living.mode == 'cool', what='the mode of the unit')
        await self.settled()
        self.assertEqual((self.living.heat, self.living.cool), (20.5, 24.0))
        await page.wait_text(TARGET, '24.0 °C')
        self.assertEqual(self.commands(self.living), [{'occupied_heating_setpoint': 20.5}, {'system_mode': 'cool'}])
        self.assertEqual(await self.history(2), [['Cool', 'this page'], ['20.5 °C', 'this page']])
        self.assertEqual(page.sent(), [('POST', SET), ('POST', SET)])
        self.no_error()

    async def test_the_target_stops_at_its_limits(self):
        self.living.heat = 29.5
        page = await self.open()
        await page.wait_text(TARGET, '20.0 °C')
        await page.wait_text(TARGET, '29.5 °C')         # the round that the page starts when it opens
        for _ in range(3):
            await page.click('[data-action="temp:+"]')
        self.assertEqual(await page.text(TARGET), '30.0 °C')
        await live.until(lambda: self.living.heat == 30.0, what='the target of the unit')
        await self.settled()
        self.assertEqual(self.commands(self.living), [{'occupied_heating_setpoint': 30.0}])
        self.no_error()

    async def test_fan_speed_and_air_direction(self):
        page = await self.open()
        await page.wait_text('details.more .sum', 'Auto · Swing')
        await page.click('details.more > summary')
        await page.click('[data-action="fan:quiet"]')
        await live.until(lambda: self.living.quiet == 1, what='the quiet speed of the unit')
        await self.settled()
        self.assertEqual(await page.texts('.more .choices:not(.flaps) .is-active'), ['Quiet'])
        await page.click('[data-action="flap:3"]')
        await live.until(lambda: (self.living.swing, self.living.louver) == (0, 3), what='the louver of the unit')
        await self.settled()
        self.assertEqual(await page.text('details.more .sum'), 'Quiet · rather low')
        self.assertEqual(await self.history(2), [['Air direction rather low', 'this page'], ['Fan speed quiet', 'this page']])
        self.no_error()

    async def test_frost_protection(self):
        page = await self.open()
        await page.wait_text(TARGET, '20.0 °C')
        await page.click('[data-action="frost"]')
        self.assertEqual(await page.text(TARGET), '10.0 °C')            # at once
        await live.until(lambda: self.living.frost == 1, what='frost protection of the unit')
        await self.settled()
        self.assertEqual(await page.texts('.tiles .is-active'), ['Frost protection 10 °C'])
        self.assertLessEqual({'mode-frost', 'is-frost', 'sp-off'}, set(await page.classes()))
        self.assertTrue(await self.locked('.stepper-lg.main button'))    # no target to change
        await page.click('[data-action="mode:heat"]')                    # ends frost protection: the target of before comes back
        self.assertEqual(await page.text(TARGET), '20.0 °C')            # at once, as the service kept it
        await live.until(lambda: (self.living.frost, self.living.heat) == (0, 20.0), what='the unit out of frost protection')
        await self.settled()
        self.assertEqual(await page.text(TARGET), '20.0 °C')
        self.assertEqual(await page.texts('.tiles .is-active'), ['Heat'])
        self.assertEqual(await self.history(2), [['Heat · 20.0 °C', 'this page'], ['Frost protection 10\u00a0°C', 'this page']])
        self.no_error()

    async def test_what_is_changed_elsewhere_shows_up(self):
        page = await self.open()
        await page.wait_text(TARGET, '20.0 °C')
        self.z2m.bridge.remote(self.living, mode='dry')         # with the remote control of the unit
        await page.wait('document.body.classList.contains("mode-dry")')
        await page.wait_text(TARGET, '24.0 °C')
        await live.until(lambda: self.history_is([['Dry · 24.0 °C', 'elsewhere']]), what='the line of the history')
        self.no_error()

    async def history_is(self, expected):
        return await self.history(len(expected)) == expected


class Remembered(live.PageCase):

    async def test_the_language(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await page.click('.lang-menu > summary')
        await page.click('[data-action="lang:fr"]')
        self.assertEqual(await page.text('.readout .cap'), 'Température mesurée')
        self.assertEqual(await page.text(MEASURED), '20,5°C')
        self.assertEqual(await page.js('document.documentElement.lang'), 'fr')
        self.assertFalse(await page.js('document.querySelector(".lang-menu").open'))       # the menu folds after the choice
        cookie = await live.until(lambda: page.cookie('heatpump_lang'), what='the cookie of the language')
        self.assertEqual((cookie['value'], cookie['path'], cookie.get('sameSite'), cookie['httpOnly']), ('fr', '/', 'Lax', False))
        self.assertAlmostEqual(cookie['expires'] - time.time(), 400 * 86400, delta=300)
        self.assertEqual(page.sent(), [('POST', '/prefs?lang=fr')])
        await page.reload()
        await page.wait_text('.readout .cap', 'Température mesurée')
        await page.go(self.relay.address + '/?lang=no')         # the address wins over the cookie, and does not change it
        await page.wait_text('.readout .cap', 'Målt temperatur')
        self.assertEqual((await page.cookie('heatpump_lang'))['value'], 'fr')
        await page.click('.lang-menu > summary')        # a language chosen on such a page goes into its address too
        await page.click('[data-action="lang:en"]')
        self.assertEqual(await page.text('.readout .cap'), 'Measured temperature')
        self.assertEqual(await page.js('location.search'), '?lang=en')
        await page.reload()
        await page.wait_text('.readout .cap', 'Measured temperature')
        self.no_error()

    async def test_a_touch_outside_the_language_menu_folds_it(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await page.click('.lang-menu > summary')
        self.assertTrue(await page.js('document.querySelector(".lang-menu").open'))
        # a touch on what is not a control: Safari on an iPhone sends "pointerdown" for it, and no "click"
        await page.js('document.querySelector(".readout").dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }))')
        self.assertFalse(await page.js('document.querySelector(".lang-menu").open'))
        self.no_error()

    async def test_the_theme(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await page.click('#prefs > summary')
        self.assertEqual(await page.texts('#prefs button'), ['Night owls', 'Paper', 'Remote control'])
        self.assertEqual(await page.texts('#prefs button.is-active'), ['Night owls'])
        await page.click('[data-action="theme:paper"]')
        self.assertEqual(await self.theme(), ['paper', {'owls paper': 'all', 'owls': 'not all', 'paper': 'all', 'remote': 'not all'}])
        self.assertEqual(await page.text(MEASURED), '20.5°C')           # the same values, in the other look
        self.assertTrue(await page.js('document.getElementById("prefs").open'))            # the chooser stays open under the finger
        self.assertEqual(await page.texts('#prefs button.is-active'), ['Paper'])
        cookie = await live.until(lambda: page.cookie('heatpump_theme'), what='the cookie of the theme')
        self.assertEqual(cookie['value'], 'paper')
        await page.shot('paper')

        await page.click('[data-action="theme:remote"]')
        self.assertEqual(await self.theme(), ['remote', {'owls paper': 'not all', 'owls': 'not all', 'paper': 'not all', 'remote': 'all'}])
        self.assertEqual(await page.texts('.slide button.is-active'), [LIVING_NAME])
        # this theme draws its numbers by code, as digits of 7 segments: 20.0 lights 5 + 6 + 6 segments, 20.5 lights 5 + 6 + 5
        self.assertEqual(await page.js('[document.querySelectorAll("#segbig polygon.on").length, document.querySelectorAll("#segsmall polygon.on").length]'), [17, 16])
        await page.shot('remote')
        await page.click('[data-action="fan:next"]')                    # 1 key steps through the speeds: after auto comes quiet
        await live.until(lambda: self.living.quiet == 1, what='the quiet speed of the unit')
        await self.settled()
        self.assertEqual(await page.text('.lcd-info [data-text="fan"]'), 'Quiet')
        await page.click('[data-action="view:schedule"]')
        self.assertTrue(await page.shown('#schedon'))
        self.assertFalse(await page.shown('.pad'))
        await page.click('[data-action="view:history"]')
        self.assertEqual((await page.texts('.sheet .hist-row .h-text'))[0], 'Fan speed quiet')
        await page.reload()                 # the browser sends the cookie, and the page starts in the theme
        await page.wait('document.querySelectorAll("#segsmall polygon.on").length === 16')
        self.assertEqual((await self.theme())[0], 'remote')
        self.assertEqual((await page.cookie('heatpump_theme'))['value'], 'remote')
        self.assertEqual(page.sent(), [('POST', '/prefs?theme=paper'), ('POST', '/prefs?theme=remote'), ('POST', SET)])
        self.no_error()

    async def theme(self):
        """[the theme that the page shows, {themes of each style sheet: whether it is switched on}]."""
        return await self.page.js('[document.documentElement.dataset.theme, (function () { var sheets = {};'
                                  ' [].forEach.call(document.querySelectorAll("style[data-theme]"), function (st) { sheets[st.dataset.theme] = st.media; });'
                                  ' return sheets; })()]')


class Schedule(live.PageCase):

    async def entries(self):
        """The entries that the page lists: [time, days, action, whether its switch is on] of each."""
        return await self.page.js('[].map.call(document.querySelectorAll(".sched-item"), function (item) {'
                                  ' return [item.querySelector(".when").textContent, item.querySelector(".days").textContent,'
                                  ' item.querySelector(".what").textContent, item.querySelector("input").checked]; })')

    async def entries_are(self, expected):
        return await self.entries() == expected

    async def test_add_change_switch_and_delete_an_entry(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await page.click('[data-action="sched-add"]')
        self.assertEqual(await page.text('.editor-lg h3'), 'New entry')
        self.assertFalse(await page.shown('[data-action="sched-add"]'))
        await page.set_value('#etime', '06:30')
        for day in (5, 6):                  # every day is chosen at first: Saturday and Sunday are taken out
            await page.click(f'[data-action="edit-day:{day}"]')
        await page.click('[data-action="edit-temp:+"]')
        await page.click('[data-action="edit-temp:+"]')
        self.assertEqual(await page.text('.editor-lg .value b'), '21.0 °C')
        await page.shot('editor')
        await page.click('[data-action="sched-save"]')
        await self.has_no_class('is-editing')
        self.assertEqual(await self.entries(), [['06:30', 'weekdays', 'Heat · 21.0 °C', True]])
        self.assertRegex(await page.text('[data-text="next"]'), r'^\S+ 06:30 · Heat · 21\.0 °C$')
        entry = (await self.sched(LIVING))['entries'][0]
        self.assertEqual({k: entry[k] for k in ('time', 'days', 'mode', 'target', 'on')},
                         {'time': '06:30', 'days': [0, 1, 2, 3, 4], 'mode': 'heat', 'target': 21.0, 'on': True})

        await page.click('.sched-item input')                           # its switch
        await live.until(lambda: self.entries_are([['06:30', 'weekdays', 'Heat · 21.0 °C', False]]), what='the switch of the entry')
        await live.until(self.entry_is('on', False), what='the entry switched off in the service')
        await page.wait_text('[data-text="next"]', 'nothing planned')
        await page.click('.sched-item input')
        await live.until(self.entry_is('on', True), what='the entry switched on in the service')

        await page.click('.sched-item .txt')                            # the entry opens in the editor
        self.assertEqual(await page.text('.editor-lg h3'), 'Edit entry')
        self.assertEqual(await page.js('document.getElementById("etime").value'), '06:30')
        self.assertEqual(await page.texts('.editor-lg .daybtns .is-active'), ['M', 'T', 'W', 'T', 'F'])
        await page.click('[data-action="edit-mode:keep"]')              # only a temperature: the mode stays as it is
        await page.click('[data-action="sched-save"]')
        await self.has_no_class('is-editing')
        self.assertEqual(await self.entries(), [['06:30', 'weekdays', '21.0 °C', True]])

        await page.click('[data-action="sched-add"]')                   # a second entry at the same time is refused, and says why
        await page.set_value('#etime', '06:30')
        await page.click('[data-action="sched-save"]')
        await page.wait_text('.editor-lg .err', 'Another entry has the same time on one of these days.')
        self.assertIn('is-editing', await page.classes())
        await page.click('[data-action="sched-cancel"]')
        self.assertFalse(await page.shown('.editor-lg'))

        await page.click('.sched-item .txt')
        await page.click('[data-action="sched-del"]')
        await live.until(lambda: self.entries_are([]), what='the list without the entry')
        self.assertEqual((await self.sched(LIVING))['entries'], [])
        self.assertEqual([method for method, _path in page.sent()], ['POST', 'PUT', 'PUT', 'PUT', 'POST', 'DELETE'])
        self.assertEqual(len(page.errors), 1)                           # the browser notes the refused request on its console
        self.assertIn('409', page.errors[0])

    def entry_is(self, key, value):
        async def check():
            entries = (await self.sched(LIVING))['entries']
            return len(entries) == 1 and entries[0][key] == value
        return check

    async def test_save_while_the_network_passes_nothing(self):
        """Until the answer to "Save" comes, the page opens no other entry in the editor: the answer is for the one that it shows."""
        status, _sched = await self.call('POST', f'/api/units/{LIVING}/entries', {'time': '06:30', 'days': [0], 'mode': 'heat', 'target': 21})
        self.assertEqual(status, 201)
        page = await self.open()
        await page.wait_text('.sched-item .when', '06:30')
        await page.click('[data-action="sched-add"]')
        self.relay.freeze()
        await page.click('[data-action="sched-save"]')
        self.assertTrue(await self.locked('.sched-item .txt'))
        self.assertTrue(await self.locked('[data-action="sched-save"]'))
        await self.relay.open()                         # the network is back: the request passes, and its answer too
        await self.has_no_class('is-editing')
        self.assertFalse(await self.locked('.sched-item .txt'))
        self.assertEqual([entry['time'] for entry in (await self.sched(LIVING))['entries']], ['06:30', '07:00'])
        self.only_network_errors()

    async def test_the_switch_of_the_whole_schedule(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        status, _sched = await self.call('POST', f'/api/units/{LIVING}/entries', {'time': '06:30', 'days': [0, 1, 2, 3, 4, 5, 6], 'mode': 'heat', 'target': 21})
        self.assertEqual(status, 201)
        await page.wait_text('.sched-item .when', '06:30')              # an entry made from another page shows up here
        self.assertRegex(await page.text('[data-text="next"]'), r'^(today|tomorrow) 06:30 · Heat · 21\.0 °C$')
        await page.click('#schedon')
        await page.wait_text('[data-text="next"]', 'nothing planned')
        self.assertFalse((await self.sched(LIVING))['on'])
        self.assertFalse(await page.js('document.getElementById("schedon").checked'))
        await page.click('#schedon')
        await live.until(self.schedule_is_on, what='the schedule switched on in the service')
        self.assertEqual(page.sent(), [('PUT', f'/api/units/{LIVING}/schedule'), ('PUT', f'/api/units/{LIVING}/schedule')])
        self.no_error()

    async def schedule_is_on(self):
        return (await self.sched(LIVING))['on']


class Troubles(live.PageCase):

    async def test_a_unit_that_does_not_answer(self):
        page = await self.open()
        await page.click(f'[data-action="unit:{STAIRS}"]')
        await page.wait_text(MEASURED, '18.5°C')
        self.stairs.powered = False
        await page.click('[data-action="mode:heat"]')           # not confirmed, then a round without answer: the unit is marked
        await self.has_class('is-noanswer')
        await self.settled()
        self.assertEqual(await page.text('.unit-alert b'), 'No answer from this unit')
        self.assertRegex(await page.text('.unit-alert [data-text="lastMsg"]'), r'^Last message (just now|1 min ago)$')
        self.assertEqual(await page.text('.unit-alert button'), 'Ask now')
        self.assertEqual(await page.texts('.tab.is-warn'), [STAIRS_NAME])
        self.assertEqual(await page.texts('.tiles .is-active'), ['Off'])         # the value of before the press
        self.assertTrue(await self.locked(MODES))
        self.assertRegex(await page.text('.statusline'), r'^No answer · Last message (just now|1 min ago)$')
        # the newest line first: the press is given up once the unit is known to be silent
        self.assertEqual(await self.history(2), [['Heat — not applied: no confirmation', 'this page'], ['No answer from the unit', '']])
        await page.shot('noanswer')
        await page.click(f'[data-action="unit:{LIVING}"]')      # the other unit is not concerned
        self.assertFalse(await page.shown('.unit-alert'))
        self.assertFalse(await self.locked(MODES))
        await page.click(f'[data-action="unit:{STAIRS}"]')
        self.stairs.powered = True
        await page.click('[data-action="retry"]')
        await self.has_no_class('is-noanswer')
        self.assertFalse(await page.shown('.unit-alert'))
        self.assertEqual(await self.history(), [['The unit answers again', '']])
        self.assertEqual(page.sent(), [('POST', f'/api/units/{STAIRS}/set'), ('POST', f'/api/units/{STAIRS}/ask')])
        self.no_error()

    async def test_zigbee2mqtt_is_unreachable(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        self.z2m.bridge.stop()
        await self.has_class('is-offline')
        self.assertEqual(await page.text('.banner'), 'Zigbee2MQTT is unreachable. The values may be out of date.')
        self.assertIn('is-stale', await page.classes())
        self.assertEqual(await page.text(MEASURED), '20.5°C')           # the last values stay on the page
        self.assertTrue(await self.locked(MODES))
        await page.click('#schedon')                                    # the service keeps the schedule: it can still be changed
        await live.until(self.schedule_is_off, what='the schedule switched off in the service')
        self.z2m.bridge.start()
        await self.has_no_class('is-offline')
        self.assertFalse(await page.shown('.banner'))
        self.assertFalse(await self.locked(MODES))
        self.no_error()

    async def schedule_is_off(self):
        return not (await self.sched(LIVING))['on']

    async def test_the_server_is_off_then_on_again(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await self.relay.cut()
        await self.has_class('is-noserver', 6)                          # 2.5 seconds without a line
        self.assertEqual(await page.text('.banner'), 'No connection to the server. The page tries again by itself.')
        self.assertEqual(await page.text(MEASURED), '20.5°C')
        self.assertTrue(await self.locked(MODES + ', #schedon, [data-action="sched-add"], .stepper-lg.main button'))
        await page.shot('noserver')
        await page.click('.lang-menu > summary')                        # what lives in the page still works
        await page.click('[data-action="lang:fr"]')
        self.assertEqual(await page.text('.banner'), 'Pas de connexion au serveur. La page réessaie toute seule.')
        await self.relay.open()
        await self.has_no_class('is-noserver', 8)                       # the page tries again every 5 seconds
        self.assertFalse(await page.shown('.banner'))
        await page.click('[data-action="mode:cool"]')
        await live.until(lambda: self.living.mode == 'cool', what='the mode of the unit')
        self.only_network_errors()

    async def test_a_press_just_after_the_server_went_off(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        await self.relay.cut()
        await page.click('[data-action="mode:cool"]')                   # the page does not know yet that the server is off
        await self.has_class('is-noserver', 2)                          # the press got no answer: the page says so at once
        self.assertEqual(await page.texts('.tiles .is-active'), ['Heat'])
        self.assertNotIn('is-pending', await page.classes())
        self.assertEqual(self.living.mode, 'heat')
        self.only_network_errors()

    async def test_a_network_that_passes_nothing(self):
        """The phone left the Wi-Fi: its connection stays open and nothing comes."""
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        self.relay.freeze()
        await self.has_class('is-noserver', 6)
        self.z2m.bridge.remote(self.living, local=22.5)                 # meanwhile the unit measures another temperature
        await self.relay.open()
        await self.has_no_class('is-noserver', 8)
        await page.wait_text(MEASURED, '22.5°C')
        self.only_network_errors()

    async def test_a_page_that_nobody_looks_at_closes_its_connection(self):
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        self.assertEqual((await self.api.state())['pages'], 1)
        await page.hide(True)
        await live.until(self.pages_are(0), what='the service to see that the page left')
        self.z2m.bridge.remote(self.living, local=22.5)
        await asyncio.sleep(3.5)
        await page.hide(False)
        await live.until(self.pages_are(1), what='the page to connect again')
        await page.wait_text(MEASURED, '22.5°C')
        self.assertNotIn('is-noserver', await page.classes())           # a page that comes back does not say that it lost the server
        self.no_error()

    async def test_a_newer_page_on_the_server(self):
        """When the service restarts with a newer page, the page that is open loads it: once per version."""
        page = await self.open()
        await page.wait_text(MEASURED, '20.5°C')
        build = (await self.api.state())['build']
        await page.js('document.querySelector("meta[name=build]").setAttribute("content", "000000000000"); window.pageBefore = true')
        await self.relay.cut()
        await self.relay.open()
        await live.until(page.renewed, seconds=12, what='the page to load its new version')
        await page.wait_text(MEASURED, '20.5°C')
        self.assertEqual(await page.js('[document.querySelector("meta[name=build]").getAttribute("content"), sessionStorage.getItem("heatpump_build")]'),
                         [build, build])
        self.only_network_errors()


if __name__ == '__main__':
    unittest.main()
