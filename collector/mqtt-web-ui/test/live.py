"""What the tests with real containers share. run.sh starts the containers and gives their addresses in 3 variables:

  MQTT_HOST   the Mosquitto of the tests
  SERVICE     the service under test, http://<name>:8090. It runs with TIME_SCALE=0.1: its delays are 10 times shorter
  CHROME      the headless browser, http://127.0.0.1:9222

LiveBridge   connects fake.Bridge, the fake Zigbee2MQTT, to that Mosquitto.
Api          sends HTTP requests to the service, and reads the connection of a page (GET /events).
Relay        stands between the browser and the service, and cuts or freezes their connections on demand.
Browser      drives the headless browser through its debugging port, and Page is 1 page of it.
Case         is a test that starts with the 2 fake units in their first state; PageCase adds the page in the browser.
"""
import asyncio
import base64
import json
import os
import time
import unittest
import urllib.parse

import aiohttp
import aiomqtt

import fake

MQTT_HOST = os.environ.get('MQTT_HOST', '')
SERVICE = os.environ.get('SERVICE', '')
CHROME = os.environ.get('CHROME', '')
SHOTS = os.environ.get('SHOTS', '')
SCALE = 0.1                     # TIME_SCALE of the service under test
LIVING, STAIRS = '0x54f283fffe01f3e3', '0xe40a75fffe7243a6'


async def until(check, seconds=10.0, what='the expected state'):
    """Waits until check() gives something true, and returns it. check may be a coroutine function."""
    deadline = time.monotonic() + seconds
    while True:
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f'{what} did not come within {seconds} seconds')
        await asyncio.sleep(0.05)


class LiveBridge:
    """The fake Zigbee2MQTT with its 2 fake units, connected to the Mosquitto of the tests."""

    def __init__(self):
        self.bridge = fake.Bridge(self._publish, lambda delay, call: asyncio.get_running_loop().call_later(delay, call))
        self.bridge.DELAY = 0.03
        self.living = self.bridge.add(fake.FakeUnit(LIVING, 'Living Room Heat Pump'))
        self.stairs = self.bridge.add(fake.FakeUnit(STAIRS, 'Up The Stairs Heat Pump', mode='off', local=18.5, heat=19.0, fan='low', swing=0, louver=2))
        self._out = asyncio.Queue()
        self._tasks = []
        self._client = None

    async def __aenter__(self):
        self._client = aiomqtt.Client(MQTT_HOST, 1883, identifier='fake-zigbee2mqtt', timeout=5)
        await self._client.__aenter__()
        await self._client.subscribe([('zigbee2mqtt/+/get', 0), ('zigbee2mqtt/+/set', 0)])
        self._tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._write())]
        return self

    async def __aexit__(self, *error):
        self.bridge.stop()              # between 2 tests the service knows that Zigbee2MQTT is stopped, and asks nothing
        await self._out.join()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._client.__aexit__(None, None, None)

    def _publish(self, topic, payload, retain):
        self._out.put_nowait((topic, json.dumps(payload), retain))

    async def _write(self):
        while True:
            topic, text, retain = await self._out.get()
            await self._client.publish(topic, text, qos=1, retain=retain)
            self._out.task_done()

    async def _read(self):
        async for message in self._client.messages:
            self.bridge.message(str(message.topic), json.loads(message.payload))

    def raw(self, topic, text):
        """Publishes a text that Zigbee2MQTT would not publish."""
        self._out.put_nowait((topic, text, False))

    def asked(self, unit):
        """The names of what the service asked a unit and sent to it: "system_mode", "read", "quiet_fan"..."""
        return [next(iter(payload)) for topic, payload in self.bridge.got if topic.startswith(f'zigbee2mqtt/{unit.name}/')]


class Api:
    """HTTP requests to the service, as a page sends them."""

    def __init__(self, base=None):
        self.base = base or SERVICE
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10), cookie_jar=aiohttp.DummyCookieJar())

    async def close(self):
        await self.session.close()

    async def call(self, method, path, body=None, headers=None, raw=None):
        """Gives (status, the JSON of the answer or its text, its headers)."""
        headers = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body)
            headers.setdefault('Content-Type', 'application/json')
        async with self.session.request(method, self.base + path, data=data, headers=headers, allow_redirects=False) as response:
            text = await response.text()
            try:
                content = json.loads(text)
            except ValueError:
                content = text
            return response.status, content, response.headers

    async def state(self):
        status, content, _headers = await self.call('GET', '/api/state')
        assert status == 200, (status, content)
        return content

    async def unit(self, addr):
        return next(unit for unit in (await self.state())['units'] if unit['addr'] == addr)

    async def history(self, addr, count=1):
        """The last lines of the history of a unit, the newest first, without their times."""
        hist = next(h for h in (await self.state())['hists'] if h['addr'] == addr)
        return [{k: v for k, v in line.items() if k not in ('t', 'date', 'hm', 'dow')} for line in hist['items'][:count]]

    async def clear_schedules(self):
        for sched in (await self.state())['scheds']:
            for entry in sched['entries']:
                await self.call('DELETE', f"/api/units/{sched['addr']}/entries/{entry['id']}")
            if not sched['on']:
                await self.call('PUT', f"/api/units/{sched['addr']}/schedule", {'on': True})

    def events(self):
        return Events(self)


class Events:
    """The connection of a page: `async with api.events() as events`, then events.next('unit') gives the next line of that name."""

    def __init__(self, api):
        self.api, self.lines, self._task, self._response = api, asyncio.Queue(), None, None

    async def __aenter__(self):
        self._response = await self.api.session.get(self.api.base + '/events', timeout=aiohttp.ClientTimeout(total=None))
        assert self._response.status == 200, self._response.status
        self.headers = self._response.headers
        self._task = asyncio.create_task(self._read())
        return self

    async def __aexit__(self, *error):
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._response.close()

    async def _read(self):
        name = None
        async for line in self._response.content:
            line = line.decode().rstrip('\n')
            if line.startswith('event: '):
                name = line[7:]
            elif line.startswith('data: '):
                self.lines.put_nowait((name, json.loads(line[6:])))

    async def next(self, name=None, where=lambda data: True, seconds=5.0):
        """The data of the next line, of that name when given, for which where(data) holds."""
        deadline = time.monotonic() + seconds
        while True:
            try:
                got, data = await asyncio.wait_for(self.lines.get(), max(0.01, deadline - time.monotonic()))
            except TimeoutError:
                raise AssertionError(f'no line "{name}" came within {seconds} seconds') from None
            if (name is None or got == name) and where(data):
                return (got, data) if name is None else data


class Relay:
    """A TCP relay between the browser and the service. cut() closes every connection and refuses new ones,
    as a server that is off. freeze() keeps the connections and passes nothing, as a phone that left the Wi-Fi."""

    def __init__(self, port=8099):
        self.port, self.address = port, f'http://127.0.0.1:{port}'
        self._server, self._pipes, self.frozen = None, set(), False
        host, _, target_port = SERVICE.removeprefix('http://').partition(':')
        self._target = (host, int(target_port or 80))

    async def open(self):
        self.frozen = False
        if self._server is None:
            self._server = await asyncio.start_server(self._accept, '127.0.0.1', self.port)

    async def cut(self):
        if self._server is not None:
            self._server.close()
            self._server = None
        for task in list(self._pipes):
            task.cancel()
        await asyncio.gather(*self._pipes, return_exceptions=True)

    def freeze(self):
        self.frozen = True

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        self._pipes.add(task)
        try:
            up_reader, up_writer = await asyncio.open_connection(*self._target)
        except OSError:
            writer.close()
            self._pipes.discard(task)
            return
        try:
            await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
        except (asyncio.CancelledError, OSError):
            pass
        finally:
            self._pipes.discard(task)
            for end in (writer, up_writer):
                end.close()

    async def _pipe(self, reader, writer):
        while True:
            data = await reader.read(65536)
            if not data:
                break
            while self.frozen:
                await asyncio.sleep(0.05)
            writer.write(data)
            await writer.drain()
        raise OSError('closed')         # one side closed: the other one closes too


class Browser:
    """The headless browser, through the Chrome DevTools Protocol."""

    def __init__(self):
        self._session = self._ws = self._reader = None
        self._id = 0
        self._waiting = {}
        self.pages = {}

    async def __aenter__(self):
        self._session = aiohttp.ClientSession()
        async with self._session.get(CHROME + '/json/version') as response:
            address = (await response.json())['webSocketDebuggerUrl']
        self._ws = await self._session.ws_connect(address, max_msg_size=0)
        self._reader = asyncio.create_task(self._read())
        return self

    async def __aexit__(self, *error):
        for page in list(self.pages.values()):
            await page.close()
        self._reader.cancel()
        await asyncio.gather(self._reader, return_exceptions=True)
        await self._ws.close()
        await self._session.close()

    async def _read(self):
        async for message in self._ws:
            data = json.loads(message.data)
            if 'id' in data:
                future = self._waiting.pop(data['id'], None)
                if future is not None and not future.done():
                    future.set_result(data)
            elif data.get('sessionId') in self.pages:
                self.pages[data['sessionId']].event(data['method'], data.get('params', {}))

    async def send(self, method, params=None, session=None):
        self._id += 1
        message = {'id': self._id, 'method': method, 'params': params or {}}
        if session:
            message['sessionId'] = session
        future = self._waiting[self._id] = asyncio.get_running_loop().create_future()
        await self._ws.send_json(message)
        answer = await asyncio.wait_for(future, 20)
        if 'error' in answer:
            raise AssertionError(f"{method}: {answer['error']}")
        return answer['result']

    async def page(self, width=390, height=844):
        """A new page, in a browser profile of its own (no cookie of another test), with the screen of a phone."""
        context = (await self.send('Target.createBrowserContext'))['browserContextId']
        target = (await self.send('Target.createTarget', {'url': 'about:blank', 'browserContextId': context}))['targetId']
        session = (await self.send('Target.attachToTarget', {'targetId': target, 'flatten': True}))['sessionId']
        page = self.pages[session] = Page(self, session, target, context)
        for domain in ('Page', 'Runtime', 'Log', 'Network'):
            await page.send(domain + '.enable')
        await page.size(width, height)
        await page.zone('Europe/Paris')         # a phone in the house
        return page


class Page:
    def __init__(self, browser, session, target, context):
        self.browser, self.session, self.target, self.context = browser, session, target, context
        self.errors = []            # what the page wrote as an error on the console of the browser, and its script errors
        self.requests = []          # (method, address) of each HTTP request that the page sent
        self.base = ''              # the address of the server of the page, such as http://127.0.0.1:8099

    def event(self, method, params):
        if method == 'Runtime.exceptionThrown':
            details = params['exceptionDetails']
            self.errors.append(details.get('exception', {}).get('description') or details.get('text'))
        elif method == 'Runtime.consoleAPICalled' and params['type'] in ('error', 'assert'):
            self.errors.append(' '.join(str(arg.get('value', arg.get('description'))) for arg in params['args']))
        elif method == 'Log.entryAdded' and params['entry']['level'] == 'error':
            self.errors.append(params['entry']['text'] + ' ' + params['entry'].get('url', ''))
        elif method == 'Network.requestWillBeSent':
            self.requests.append((params['request']['method'], params['request']['url']))

    async def send(self, method, params=None):
        return await self.browser.send(method, params, self.session)

    async def close(self):
        self.browser.pages.pop(self.session, None)
        await self.browser.send('Target.closeTarget', {'targetId': self.target})
        await self.browser.send('Target.disposeBrowserContext', {'browserContextId': self.context})

    async def size(self, width, height):
        await self.send('Emulation.setDeviceMetricsOverride', {'width': width, 'height': height, 'deviceScaleFactor': 2, 'mobile': True})

    async def zone(self, name):
        await self.send('Emulation.setTimezoneOverride', {'timezoneId': name})

    async def go(self, address):
        parts = urllib.parse.urlsplit(address)
        self.base = f'{parts.scheme}://{parts.netloc}'
        await self.js('window.pageBefore = true')
        await self.send('Page.navigate', {'url': address})
        await until(self.renewed, what='the page')

    async def reload(self):
        await self.js('window.pageBefore = true')
        await self.send('Page.reload')
        await until(self.renewed, what='the page, loaded again')

    async def renewed(self):
        """Whether the browser shows a page that it loaded after go() or reload() was called, with its markup in place."""
        try:
            return await self.js('window.pageBefore !== true && document.readyState === "complete" && !!document.getElementById("app")'
                                 ' && document.getElementById("app").children.length > 0')
        except AssertionError:
            return False            # the browser is between 2 pages

    def loaded(self):
        """The paths that the page loaded with GET, in order. An address of another server is given whole."""
        return [url.removeprefix(self.base) for method, url in self.requests if method == 'GET' and not url.startswith('data:')]

    def sent(self):
        """(method, path) of each request of the page that is not a GET, in order."""
        return [(method, url.removeprefix(self.base)) for method, url in self.requests if method != 'GET']

    async def cookie(self, name):
        """The cookie of that name that the browser holds for the server of the page, or None."""
        cookies = (await self.send('Network.getCookies', {'urls': [self.base + '/']}))['cookies']
        return next((cookie for cookie in cookies if cookie['name'] == name), None)

    async def set_value(self, selector, value):
        """Gives a value to an <input>, as a person who types it."""
        await self.js(f"""(function () {{ var el = document.querySelector({json.dumps(selector)});
            el.value = {json.dumps(value)}; el.dispatchEvent(new Event("input", {{ bubbles: true }})); }})()""")

    async def hide(self, hidden):
        """The person switches to another application of the phone, or comes back."""
        await self.js(f"""Object.defineProperty(document, "hidden", {{ value: {json.dumps(hidden)}, configurable: true }});
            document.dispatchEvent(new Event("visibilitychange"))""")

    async def js(self, expression):
        """The value of a JavaScript expression in the page."""
        answer = await self.send('Runtime.evaluate', {'expression': expression, 'returnByValue': True, 'awaitPromise': True})
        if 'exceptionDetails' in answer:
            raise AssertionError(f"{expression}: {answer['exceptionDetails'].get('exception', {}).get('description')}")
        return answer['result'].get('value')

    async def text(self, selector):
        """The text of the first element of that selector that the page shows, or None."""
        return await self.js(f'''(function () {{
            var found = Array.prototype.filter.call(document.querySelectorAll({json.dumps(selector)}), function (el) {{ return el.getClientRects().length > 0; }});
            return found.length ? found[0].textContent.replace(/\\s+/g, " ").trim() : null; }})()''')

    async def texts(self, selector):
        return await self.js(f'''Array.prototype.filter.call(document.querySelectorAll({json.dumps(selector)}), function (el) {{ return el.getClientRects().length > 0; }})
            .map(function (el) {{ return el.textContent.replace(/\\s+/g, " ").trim(); }})''')

    async def shown(self, selector):
        return await self.js(f'Array.prototype.some.call(document.querySelectorAll({json.dumps(selector)}), function (el) {{ return el.getClientRects().length > 0; }})')

    async def classes(self, selector='body'):
        return (await self.js(f'(document.querySelector({json.dumps(selector)}) || {{className: ""}}).className')).split()

    async def click(self, selector):
        """Clicks the first element of that selector that the page shows, as a finger does: in its middle."""
        box = await self.js(f'''(function () {{
            var found = Array.prototype.filter.call(document.querySelectorAll({json.dumps(selector)}), function (el) {{ return el.getClientRects().length > 0; }});
            if (!found.length) return null;
            found[0].scrollIntoView({{ block: "center" }});
            var r = found[0].getBoundingClientRect();
            return [r.left + r.width / 2, r.top + r.height / 2]; }})()''')
        if box is None:
            raise AssertionError(f'the page shows no element "{selector}"')
        for kind in ('mousePressed', 'mouseReleased'):
            await self.send('Input.dispatchMouseEvent', {'type': kind, 'x': box[0], 'y': box[1], 'button': 'left', 'clickCount': 1})

    async def wait(self, expression, seconds=10.0):
        return await until(lambda: self.js(expression), seconds, what=expression)

    async def wait_text(self, selector, expected, seconds=10.0):
        async def check():
            return await self.text(selector) == expected
        try:
            await until(check, seconds)
        except AssertionError:
            raise AssertionError(f'"{selector}" shows {await self.text(selector)!r}, not {expected!r}') from None

    async def shot(self, name):
        """Saves a picture of the whole page into the folder SHOTS."""
        if not SHOTS:
            return
        height = await self.js('Math.ceil(document.documentElement.scrollHeight)')
        await self.js('window.scrollTo(0, 0)')
        data = await self.send('Page.captureScreenshot', {'format': 'png', 'captureBeyondViewport': True,
                                                          'clip': {'x': 0, 'y': 0, 'width': 390, 'height': height, 'scale': 1}})
        with open(os.path.join(SHOTS, name + '.png'), 'wb') as f:
            f.write(base64.b64decode(data['data']))


class Case(unittest.IsolatedAsyncioTestCase):
    """A test that starts with the service connected to the fake Zigbee2MQTT, the 2 fake units in their first state,
    and no schedule entry. self.living and self.stairs are the fake units, self.api sends requests to the service."""

    async def asyncSetUp(self):
        self.api = Api()
        self.addAsyncCleanup(self.api.close)
        await self.clear()
        self.z2m = LiveBridge()
        await self.z2m.__aenter__()
        self.addAsyncCleanup(self.z2m.__aexit__)
        self.living, self.stairs = self.z2m.living, self.z2m.stairs
        self.z2m.bridge.start()
        # The service keeps the values of the test before. Its first round of each unit ends with the request for the quiet speed
        await until(lambda: all(self.z2m.asked(unit)[-1:] == ['read'] and self.z2m.asked(unit).count('read') == 4
                                for unit in (self.living, self.stairs)), what='the first round of the 2 units')
        await until(self.fresh, seconds=2, what='the values of the 2 units')
        self.z2m.bridge.got.clear()

    async def clear(self):
        await self.api.clear_schedules()

    async def fresh(self):
        state = await self.api.state()
        units = {unit['addr']: unit for unit in state['units']}
        if state['hub']['link'] != 'ok' or len(units) != 2:
            return False
        first, second = units[LIVING], units[STAIRS]
        return ((first['marked'], first['mode'], first['frost'], first['heat'], first['local'], first['fan'], first['flap'], first['sending'])
                == (False, 'heat', False, 20.0, 20.5, 'auto', 'swing', [])
                and (second['marked'], second['mode'], second['frost'], second['local'], second['fan'], second['flap'], second['sending'])
                == (False, 'off', False, 18.5, 'low', '2', []))

    async def call(self, *args, **more):
        """(status, content) of the answer to a request."""
        status, content, _headers = await self.api.call(*args, **more)
        return status, content

    async def sched(self, addr):
        return next(sched for sched in (await self.api.state())['scheds'] if sched['addr'] == addr)

    def pages_are(self, count):
        """A check for until(): whether the service counts that many open pages."""
        async def check():
            return (await self.api.state())['pages'] == count
        return check

    def commands(self, unit):
        """The commands that the service sent to a unit, without its requests: [{"system_mode": "cool"}, ...]."""
        return [payload for topic, payload in self.z2m.bridge.got
                if topic == f'zigbee2mqtt/{unit.name}/set' and 'read' not in payload]


class PageCase(Case):
    """The same, with the headless browser: self.page is a page of it, on the screen of a phone, which reaches
    the service through self.relay."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.relay = Relay()
        await self.relay.open()
        self.addAsyncCleanup(self.relay.cut)
        self.browser = Browser()
        await self.browser.__aenter__()
        self.addAsyncCleanup(self.browser.__aexit__)
        self.page = await self.browser.page()

    async def open(self, query=''):
        """Opens the page, and waits until it shows the 2 units."""
        await self.page.go(self.relay.address + '/' + query)
        await self.page.wait('document.querySelectorAll("[data-action^=\\"unit:\\"]").length === 2')
        return self.page

    async def settled(self):
        """Waits until the page shows no "sending" any more."""
        await self.page.wait('!document.body.classList.contains("is-pending")')

    async def has_class(self, name, seconds=10.0):
        await self.page.wait(f'document.body.classList.contains("{name}")', seconds)

    async def has_no_class(self, name, seconds=10.0):
        await self.page.wait(f'!document.body.classList.contains("{name}")', seconds)

    async def history(self, count=1):
        """The newest lines of the history that the page holds: [text, origin] of each."""
        rows = await self.page.js('[].map.call(document.querySelectorAll(".hist-row"), function (row) {'
                                  ' return [row.querySelector(".h-text").textContent, row.querySelector(".h-src").textContent]; })')
        return rows[:count]

    async def locked(self, selector):
        """Whether every control of that selector is locked."""
        return await self.page.js(f'[].every.call(document.querySelectorAll({json.dumps(selector)}), function (el) {{ return el.disabled; }})')

    def no_error(self):
        """The console of the browser is empty: no script error, and nothing that the page was not allowed to load."""
        self.assertEqual(self.page.errors, [])

    def only_network_errors(self):
        for error in self.page.errors:
            self.assertRegex(error, 'net::ERR_|Failed to load resource')
