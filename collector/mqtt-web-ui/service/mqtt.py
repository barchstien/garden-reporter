"""The connection to Mosquitto: gives the Hub what Zigbee2MQTT publishes, and sends what the Hub asks.

The service subscribes to 2 topics of Zigbee2MQTT, bridge/state and bridge/devices, and to the topic of each unit,
zigbee2mqtt/<name>. It publishes to zigbee2mqtt/<name>/get and zigbee2mqtt/<name>/set.
When the connection is lost, it tries again every few seconds (Timings.reconnect).
"""
import asyncio
import json
import logging

import aiomqtt

from . import model
from .hub import LinkDown

log = logging.getLogger('mqtt')


class Link:
    def __init__(self, config):
        self.config = config
        self.hub = None             # set by the program before run()
        self._client = None
        self._subscribed = set()    # the names of the units whose topic is subscribed

    async def publish(self, topic, message):
        """Gives 1 message to Mosquitto, and waits until Mosquitto has it (QoS 1). Raises LinkDown when it does not get it."""
        client = self._client
        if client is None:
            raise LinkDown
        try:
            await client.publish(topic, json.dumps(message, separators=(',', ':')), qos=1)
        except aiomqtt.MqttError as error:
            log.warning('a message was not sent to Mosquitto: %s', error)
            raise LinkDown from None

    async def run(self):
        config, base = self.config, self.config.base_topic
        while True:
            stopping = False
            try:
                async with aiomqtt.Client(config.mqtt_host, config.mqtt_port, identifier='mqtt-web-ui', timeout=5, keepalive=20) as client:
                    self._subscribed = set()
                    await self._follow(client, set(self.hub.names()))      # the units known from before the connection was lost
                    await client.subscribe([(f'{base}/bridge/state', 0), (f'{base}/bridge/devices', 0)])
                    self._client = client
                    self.hub.link_up()
                    async for message in client.messages:
                        await self._received(client, message)
            except aiomqtt.MqttError as error:
                log.warning('Mosquitto (%s:%d): %s', config.mqtt_host, config.mqtt_port, error)
            except asyncio.CancelledError:
                stopping = True         # the service stops: the end of its connection is not a failure, and the log gets no warning
                raise
            finally:
                self._client = None
                self.hub.link_down(stopping)
            await asyncio.sleep(config.timings.reconnect)

    async def _follow(self, client, names):
        """Subscribes to the topics of the units, which are their names in Zigbee2MQTT. 1 message for all the new ones:
        Mosquitto then has the subscription of a unit before the first request that the service sends to it."""
        base = self.config.base_topic
        new, gone = sorted(names - self._subscribed), sorted(self._subscribed - names)
        if new:
            await client.subscribe([(f'{base}/{name}', 0) for name in new])
        if gone:
            await client.unsubscribe([f'{base}/{name}' for name in gone])
        self._subscribed = set(names)

    async def _received(self, client, message):
        base = self.config.base_topic
        topic = str(message.topic)
        try:
            text = message.payload.decode('utf-8') if isinstance(message.payload, (bytes, bytearray)) else str(message.payload or '')
        except UnicodeDecodeError:
            return
        if topic == f'{base}/bridge/state':
            self.hub.bridge_state(_bridge_state(text), bool(message.retain))
        elif topic == f'{base}/bridge/devices':
            devices = _json(text)
            if isinstance(devices, list):       # an empty message is how Zigbee2MQTT or a person erases a retained one
                await self._follow(client, set(model.units_of(devices, self.config.units).values()))
                self.hub.devices(devices)
        elif topic.startswith(base + '/'):
            unit = self.hub.names().get(topic[len(base) + 1:])
            payload = _json(text)
            if unit is not None and isinstance(payload, dict):
                self.hub.publication(unit, payload)


def _json(text):
    try:
        return json.loads(text)
    except (ValueError, RecursionError):        # not JSON, or thousands of brackets inside one another
        return None


def _bridge_state(text):
    """Zigbee2MQTT publishes {"state":"online"}; its versions before 2 published the word alone."""
    payload = _json(text)
    if isinstance(payload, dict):
        return payload.get('state')
    return text.strip() or None
