'''The mocks of the test instance: a fake radio and a fake water controller. See README.md in this folder.

In production the collector receives the probes through the radio module /dev/ttyUSB0,
and the reports of the water controller over HTTP. The test instance has neither: this script plays both.

test/compose.test.yaml makes this script the program of the container garden-test-collector. The script:
  1. writes in collector.yaml the serial port of the fake radio and the address of the InfluxDB of the test instance
  2. starts the collector, source/collector.py, unchanged
  3. every PERIOD_SEC seconds: plays each probe of collector.yaml on the fake radio (a pseudo-terminal),
     then sends the report of the water controller (GET /report) to the web server of the collector
'''
import os, pty, signal, socket, subprocess, sys, threading, time, tty, urllib.request
import yaml

CONFIG = '/var/lib/garden-collector/collector.yaml'    # the configuration of the collector, in the volume garden-test_garden-collector
INFLUXDB = 'http://influxdb:8086'                      # the InfluxDB of the test instance. Never the address of the server
PERIOD_SEC = 60                                        # each probe wakes up, and the water controller reports, once per period
ADC = (600, 288, 597, 100)                             # raw values of every fake probe: battery, soil moisture, temperature, light
ADC_BYTES = b''.join(v.to_bytes(2, 'big') for v in ADC)
AT_ANSWERS = {                                         # what every fake probe answers to the requests of the collector
    '%V': (3300).to_bytes(2, 'big'),                   # supply voltage
    'EC': (0).to_bytes(2, 'big'),                      # counter of CCA failures
    'EA': (0).to_bytes(2, 'big'),                      # counter of ACK failures
    'IS': bytes([1, 0x1E, 0x00]) + ADC_BYTES,          # 1 sample of the 4 ADC
}


def log(text):
    print('[mock] ' + text, flush=True)


def frame(payload):
    '''XBee API frame: 0x7E, length of the payload on 2 bytes, payload, checksum'''
    return bytes([0x7E, len(payload) >> 8, len(payload) & 0xFF]) + payload + bytes([0xFF - sum(payload) % 256])


def wake_up(mac):
    '''Frame 0x82, sent by a probe when it wakes up: its address, RSSI 60 (-60 dBm), 1 sample of the 4 ADC'''
    return frame(bytes([0x82]) + mac.to_bytes(8, 'big') + bytes([60, 0, 1, 0x1E, 0x00]) + ADC_BYTES)


def fake_radio(master):
    '''Reads what the collector writes on its serial port. Answers each remote AT request (frame 0x17)
    with the response of the probe (frame 0x97). Other frames and other AT commands get no answer.'''
    buf = b''
    while True:
        buf += os.read(master, 4096)
        while len(buf) >= 4:
            if buf[0] != 0x7E:                         # not the start of a frame
                buf = buf[1:]
                continue
            size = (buf[1] << 8) + buf[2] + 4          # start, length (2 bytes), payload, checksum
            if len(buf) < size:
                break
            f, buf = buf[:size], buf[size:]
            at = f[16:18].decode('ascii', 'replace')
            if f[3] == 0x17 and at in AT_ANSWERS:
                # 0x97, frame id of the request, address of the probe, 0xFFFE, AT command, status 0 (OK), value
                os.write(master, frame(bytes([0x97, f[4]]) + f[5:13] + b'\xFF\xFE' + f[16:18] + b'\x00' + AT_ANSWERS[at]))


def water_controller_report(uptime_sec):
    '''The request of water-control/water-control/http_reporter.h: 1 litre since the last report, 3.7 V, -70 dBm,
    15 degrees, no watering, 1 log line. The collector answers with the watering schedule.'''
    url = ('http://localhost:8000/report?water_liter=1000&battery_milliv=3700&next_water_epoch_t=0&water_sch_enabled=0'
           '&last_water_epoch_t=0&water_on=0&uptime_sec=%d&rssi_dbm=-70&temperature_celsius=15.00'
           '&log=%x%%20fake%%20water%%20controller' % (uptime_sec, int(time.time())))
    try:
        answer = urllib.request.urlopen(url, timeout=10).read().decode()
        log('fake water controller: report sent. Schedule received: ' + answer)
    except Exception as e:
        log('fake water controller: report FAILED: %s' % e)


def main():
    if not os.path.isfile(CONFIG):
        sys.exit('[mock] ERROR: no %s. Restore an archive first: test/README.md, "Run the test instance"' % CONFIG)
    with open(CONFIG) as f:
        config = yaml.safe_load(f)

    # Pseudo-terminal: 2 ends linked like a serial cable. 'master' stays in this script.
    # The other end is a device file, /dev/pts/N: the serial port of the collector
    master, slave = pty.openpty()
    tty.setraw(slave)                                  # bytes pass unchanged, as on a serial line

    # The collector reads the name of its serial port and the address of InfluxDB in collector.yaml
    config['xbee']['port'] = os.ttyname(slave)
    config['influxdb']['hostname'] = INFLUXDB
    with open(CONFIG, 'w') as f:
        yaml.safe_dump(config, f, sort_keys=False)
    log('collector.yaml of the test instance: xbee.port = %s, influxdb.hostname = %s' % (os.ttyname(slave), INFLUXDB))

    collector = subprocess.Popen([sys.executable, '-u', './source/collector.py'])    # as CMD of the Dockerfile

    def stop(*_):                                      # 'docker stop' sends SIGTERM
        collector.kill()
        sys.exit(0)
    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=fake_radio, args=(master,), daemon=True).start()

    # The collector opens its serial port, then its web server: when the web server accepts a connection, both are ready
    start = time.time()
    while True:
        try:
            socket.create_connection(('localhost', 8000), timeout=1).close()
            break
        except OSError:
            if collector.poll() is not None or time.time() - start > 60:
                collector.kill()
                sys.exit('[mock] ERROR: the collector did not start. See its lines above')
            time.sleep(0.5)

    probes = config['probes']
    log('every %d s: %d probes wake up, the water controller reports' % (PERIOD_SEC, len(probes)))
    while collector.poll() is None:
        for probe in probes:
            log('fake radio: probe "%s" wakes up' % probe['location'])
            os.write(master, wake_up(probe['id']))
            time.sleep(2)                              # one probe after the other: the log is easier to read
        water_controller_report(int(time.time() - start))
        time.sleep(max(1, PERIOD_SEC - 2 * len(probes)))
    sys.exit('[mock] ERROR: the collector stopped. See its lines above')


main()
