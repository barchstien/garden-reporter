"""Starts the service: python -m service

The program runs 3 things at the same time, as tasks of 1 event loop: the connection to Mosquitto (mqtt.py),
the workers of the units (hub.py) and the web server (web.py). When one of them stops on an error, the program
exits with status 1, and Docker starts the container again.

The program exits with status 2, after 1 log line, when it does not start: a variable of its environment is wrong
(config.py), or the system refuses to give its data file (store.py).
"""
import asyncio
import logging
import signal
import sys
import time

from . import config as configuration
from . import hub, mqtt, store, web

log = logging.getLogger('service')


async def run(config):
    data = store.Store(config.data_dir / 'mqtt-web-ui.json')
    try:
        loaded = data.load()
    except store.StoreError as error:
        log.error('%s', error)
        return 2
    log.info('data file %s: %s', data.path, {'file': 'read', 'bak': 'read from its previous version', 'new': 'not there yet'}[loaded])
    link = mqtt.Link(config)
    units = hub.Hub(config, data, link, time.time)
    link.hub = units
    server = web.Server(config, units)
    log.info('time zone %s, Mosquitto %s:%d, units %s, page %s', config.tz.key, config.mqtt_host, config.mqtt_port,
             'all' if config.units is None else ' '.join(sorted(config.units)), server.build)

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stop.set)
    tasks = [asyncio.create_task(job, name=name) for name, job in
             (('units', units.run()), ('Mosquitto', link.run()), ('page', server.run()))]
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait([*tasks, stopping], return_when=asyncio.FIRST_COMPLETED)
    stopping.cancel()
    for task in tasks:
        task.cancel()
    status = 0
    for task, result in zip(tasks, await asyncio.gather(*tasks, return_exceptions=True)):
        if isinstance(result, Exception):
            status = 1
            log.error('the task "%s" stopped on an error', task.get_name(), exc_info=result)
    log.info('stopped')
    return status


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s', stream=sys.stdout)
    try:
        config = configuration.from_env()
    except configuration.ConfigError as error:
        log.error('%s', error)
        return 2
    return asyncio.run(run(config))


if __name__ == '__main__':
    sys.exit(main())
