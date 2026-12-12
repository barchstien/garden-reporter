"""The HTTP side of the service: the files of the page, its requests, and the connection that each open page keeps.

  GET  /                            the page. /core.js and /themes.js are its 2 scripts
  GET  /events                      the connection of an open page: 1 line per change, and 1 line every 10 seconds
  GET  /api/state                   everything that a page shows, for a person who diagnoses
  POST /api/units/<addr>/set        a button press: {"setting": "mode", "value": "heat"}
  POST /api/units/<addr>/ask        "Ask now"
  PUT  /api/units/<addr>/schedule   the switch of the whole schedule: {"on": true}
  POST /api/units/<addr>/entries    a new schedule entry: {"time": "06:30", "days": [0, 1], "mode": "heat", "target": 20.5}
  PUT  /api/units/<addr>/entries/<id>       the same fields, for an entry that exists; or its switch alone: {"on": false}
  DELETE /api/units/<addr>/entries/<id>
  POST /prefs?theme=<id>            answers with the cookie that remembers the theme of this browser. Same with lang=<code>

<addr> is the Zigbee address of a unit. A request that the service does not carry out gets {"error": "<code>"}.
"""
import asyncio
import http.cookies
import ipaddress
import json
import logging
import pathlib
import re
import socket
import urllib.parse

from aiohttp import web

from .hub import Refused

log = logging.getLogger('web')

BUILT = pathlib.Path(__file__).resolve().parent.parent / 'page' / 'built'
FILES = {'/': ('index.html', 'text/html'), '/core.js': ('core.js', 'text/javascript'), '/themes.js': ('themes.js', 'text/javascript')}
COOKIES = {'theme': 'heatpump_theme', 'lang': 'heatpump_lang'}
WORD = re.compile(r'[a-z0-9_-]{1,32}')
KEEP = 400 * 24 * 3600          # seconds: Chrome keeps a cookie 400 days at most
BODY_MAX = 4096                 # bytes of a request of the page
COALESCE = 0.1                  # seconds: the changes that come together are written together
LABEL = re.compile(r'[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?')
# The page loads nothing from another site, and no other site may show it in a frame
POLICY = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _cookie(name, value):
    return f'{name}={value}; Max-Age={KEEP}; Path=/; SameSite=Lax'


class _Page:
    """What the service remembers of 1 open page: which parts changed since it last wrote to it, and what it wrote."""

    def __init__(self):
        self.dirty = {}
        self.sent = {}
        self.wake = asyncio.Event()
        self.closing = False


class Server:
    def __init__(self, config, hub, built=BUILT):
        self.config, self.hub = config, hub
        self.pages = set()
        self.files = {}
        for path, (name, kind) in FILES.items():
            self.files[path] = ((built / name).read_bytes(), kind + '; charset=utf-8')
        found = re.search(rb'<meta name="build" content="([0-9a-f]+)">', self.files['/'][0])
        if not found:
            raise RuntimeError('the page was not built: run page/build.py')
        self.build = found.group(1).decode()
        hub.listeners.append(self._changed)

    # ------------------------------------------------------------------ the server

    def app(self):
        app = web.Application(middlewares=[self._guard], client_max_size=BODY_MAX)
        add = app.router
        for path in self.files:
            add.add_get(path, self._file)
        add.add_get('/events', self._events)
        add.add_get('/api/state', self._state)
        add.add_post('/api/units/{addr}/set', self._set)
        add.add_post('/api/units/{addr}/ask', self._ask)
        add.add_put('/api/units/{addr}/schedule', self._schedule)
        add.add_post('/api/units/{addr}/entries', self._entry_add)
        add.add_put('/api/units/{addr}/entries/{id:\\d{1,15}}', self._entry_put)
        add.add_delete('/api/units/{addr}/entries/{id:\\d{1,15}}', self._entry_delete)
        add.add_post('/prefs', self._prefs)
        app.on_response_prepare.append(self._headers)
        app.on_shutdown.append(self._close_pages)
        return app

    async def run(self):
        """Serves until it is cancelled."""
        runner = web.AppRunner(self.app(), handler_cancellation=True, access_log=None, shutdown_timeout=2)
        await runner.setup()
        try:
            await web.TCPSite(runner, None, self.config.port).start()
            log.info('the page is served on port %d', self.config.port)
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()

    async def _close_pages(self, _app):
        for page in self.pages:
            page.closing = True
            page.wake.set()

    @staticmethod
    async def _headers(_request, response):
        response.headers.setdefault('Cache-Control', 'no-store')
        response.headers['Content-Security-Policy'] = POLICY
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'

    # ------------------------------------------------------------------ who may ask

    def _host_ok(self, request):
        """Whether the address that the browser used is one of this server: an IP address, a name without a dot,
        or a name of PAGE_HOSTS. A page of another web site can make its own name point to this server; it cannot
        take one of these addresses."""
        host = (request.headers.get('Host') or '').strip().lower()
        if host.startswith('['):
            host = host[1:].split(']', 1)[0]
        else:
            host = host.rsplit(':', 1)[0] if ':' in host else host
        if host in self.config.page_hosts:
            return True
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return bool(LABEL.fullmatch(host))

    @staticmethod
    def _same_origin(request):
        """Whether a request that changes something comes from the page itself, not from a page of another web site."""
        origin = request.headers.get('Origin')
        if origin is not None:
            try:
                return urllib.parse.urlsplit(origin).netloc.lower() == (request.headers.get('Host') or '').lower()
            except ValueError:      # not an address, such as "http://["
                return False
        return request.headers.get('Sec-Fetch-Site', 'same-origin') in ('same-origin', 'none')

    @web.middleware
    async def _guard(self, request, handler):
        if not self._host_ok(request):
            return web.Response(status=403, text='This page answers under an IP address, a name without a dot, or a name of PAGE_HOSTS.\n')
        if request.method not in ('GET', 'HEAD') and not self._same_origin(request):
            return web.json_response({'error': 'origin'}, status=403)
        try:
            return await handler(request)
        except Refused as refusal:
            return web.json_response({'error': refusal.code}, status=refusal.status)

    @staticmethod
    async def _body(request):
        """The JSON object of a request. A page of another web site cannot send this content type without asking first."""
        if request.content_type != 'application/json':
            raise Refused('invalid', 415)
        try:
            body = json.loads(await request.text())
        except (ValueError, RecursionError):
            raise Refused('invalid', 400) from None
        if not isinstance(body, dict):
            raise Refused('invalid', 400)
        return body

    # ------------------------------------------------------------------ the page and what it remembers

    async def _file(self, request):
        body, kind = self.files[request.path]
        headers = {'Content-Type': kind, 'ETag': f'"{self.build}"', 'Cache-Control': 'no-cache'}
        unchanged = request.headers.get('If-None-Match') == headers['ETag']
        response = web.Response(status=304, headers=headers) if unchanged else web.Response(body=body, headers=headers)
        if request.path == '/':
            # a browser that comes back keeps its theme and its language 400 more days
            for name in COOKIES.values():
                value = request.cookies.get(name, '')
                if WORD.fullmatch(value):
                    response.headers.add('Set-Cookie', _cookie(name, value))
        return response

    async def _prefs(self, request):
        """The service does not know the themes: it accepts any short lower-case word, and the page ignores a word
        that it does not know. Only such a word is ever written into a Set-Cookie line."""
        asked = request.query
        chosen = [(COOKIES[key], asked[key]) for key in asked if key in COOKIES and WORD.fullmatch(asked[key])]
        if not chosen or len(chosen) != len(asked):
            raise Refused('invalid', 400)
        response = web.Response(status=204)
        for name, value in chosen:
            response.headers.add('Set-Cookie', _cookie(name, value))
        return response

    async def _state(self, _request):
        return web.json_response({'build': self.build, 'pages': len(self.pages), **self.hub.snapshot()})

    # ------------------------------------------------------------------ the requests of the page

    async def _set(self, request):
        addr, body = request.match_info['addr'], await self._body(request)
        self.hub.press(addr, body.get('setting'), body.get('value'))
        log.info('%s: the page at %s set %s = %s', addr, request.remote, body.get('setting'), body.get('value'))
        return web.json_response(self.hub.unit_state(addr), status=202)

    async def _ask(self, request):
        addr = request.match_info['addr']
        self.hub.ask(addr)
        return web.json_response(self.hub.unit_state(addr), status=202)

    @staticmethod
    def _switch(body):
        if not isinstance(body.get('on'), bool):
            raise Refused('invalid', 400)
        return body['on']

    async def _schedule(self, request):
        addr, body = request.match_info['addr'], await self._body(request)
        self.hub.schedule_switch(addr, self._switch(body))
        log.info('%s: the page at %s switched the schedule %s', addr, request.remote, 'on' if body['on'] else 'off')
        return web.json_response(self.hub.sched_state(addr))

    async def _entry_add(self, request):
        addr, body = request.match_info['addr'], await self._body(request)
        self.hub.entry_add(addr, body)
        log.info('%s: the page at %s added the schedule entry %s', addr, request.remote, body)
        return web.json_response(self.hub.sched_state(addr), status=201)

    async def _entry_put(self, request):
        addr, entry, body = request.match_info['addr'], int(request.match_info['id']), await self._body(request)
        if set(body) == {'on'}:
            self.hub.entry_switch(addr, entry, self._switch(body))
        else:
            self.hub.entry_update(addr, entry, body)
        log.info('%s: the page at %s changed the schedule entry %d: %s', addr, request.remote, entry, body)
        return web.json_response(self.hub.sched_state(addr))

    async def _entry_delete(self, request):
        addr, entry = request.match_info['addr'], int(request.match_info['id'])
        self.hub.entry_delete(addr, entry)
        log.info('%s: the page at %s deleted the schedule entry %d', addr, request.remote, entry)
        return web.json_response(self.hub.sched_state(addr))

    # ------------------------------------------------------------------ the open pages

    def _changed(self, kind, addr):
        """Called by the Hub at each change."""
        for page in self.pages:
            if kind == 'hub':
                self._all_dirty(page)
            else:
                page.dirty[(kind, addr)] = True
            page.wake.set()

    def _all_dirty(self, page):
        page.dirty[('hub', None)] = True
        for addr in self.hub.order():
            for kind in ('unit', 'sched', 'hist'):
                page.dirty[(kind, addr)] = True

    def _part(self, kind, addr):
        if kind == 'hub':
            state = self.hub.hub_state()
            return {'link': state['link'], 'order': state['order']}
        return {'unit': self.hub.unit_state, 'sched': self.hub.sched_state, 'hist': self.hub.hist_state}[kind](addr)

    @staticmethod
    async def _write(response, event, data):
        await response.write(f'event: {event}\ndata: {json.dumps(data, separators=(",", ":"), ensure_ascii=False)}\n\n'.encode())

    async def _flush(self, response, page):
        """Writes to 1 page the parts that changed and that differ from what it got last."""
        dirty, page.dirty = page.dirty, {}
        for kind, addr in dirty:
            try:
                part = self._part(kind, addr)
            except Refused:
                continue            # the unit left the list of Zigbee2MQTT meanwhile
            text = json.dumps(part, sort_keys=True)
            if page.sent.get((kind, addr)) != text:
                page.sent[(kind, addr)] = text
                await self._write(response, kind, part)

    async def _events(self, request):
        response = web.StreamResponse(headers={'Content-Type': 'text/event-stream; charset=utf-8', 'X-Accel-Buffering': 'no'})
        await response.prepare(request)
        sock = request.transport.get_extra_info('socket') if request.transport else None
        if sock is not None and hasattr(socket, 'TCP_USER_TIMEOUT'):
            # a phone that left the network without closing: the server drops its connection after 30 seconds without an answer
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 30000)
        loop, tick = asyncio.get_running_loop(), self.config.timings.tick
        page = _Page()
        self.pages.add(page)
        self.hub.set_pages(len(self.pages))
        try:
            await self._write(response, 'hello', {'build': self.build, 'tick': tick})
            await self._write(response, 'tick', self.hub.hub_state()['now'])
            self._all_dirty(page)
            await self._flush(response, page)
            next_tick = loop.time() + tick
            while not page.closing:
                try:
                    async with asyncio.timeout(max(0.0, next_tick - loop.time())):
                        await page.wake.wait()
                        await asyncio.sleep(COALESCE)
                except TimeoutError:
                    pass
                page.wake.clear()
                if loop.time() >= next_tick:
                    next_tick += tick
                    await self._write(response, 'tick', self.hub.hub_state()['now'])
                    for addr in self.hub.order():       # the next entry and the entries that wait change with the time
                        page.dirty[('sched', addr)] = True
                await self._flush(response, page)
        except ConnectionError:
            pass                    # the browser closed the page
        finally:
            self.pages.discard(page)
            self.hub.set_pages(len(self.pages))
        return response
