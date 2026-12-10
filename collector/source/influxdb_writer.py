from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client import InfluxDBClient, Point
import os

'''Get influxdb token, org and bucket, and expose a function to write a record'''
class InfluxDBWriter:
    # You can generate an API token from the "API Tokens Tab" in the UI
    token = "read from secrets/influx_token, see OPERATIONS.md"
    org = "set by compose.yaml"
    bucket = "set by compose.yaml"
    client = None

    def __init__(self, config):
        self.url = config['influxdb']['hostname']
        # API token: file secrets/influx_token, that compose.yaml gives as /run/secrets/influx_token.
        # Outside docker: set INFLUX_TOKEN_FILE to the path of that file
        with open(os.environ.get('INFLUX_TOKEN_FILE', '/run/secrets/influx_token')) as f:
            self.token = f.read().strip()
        # Org and bucket: 'environment' of the service collector in compose.yaml
        self.org = os.environ['ORG']
        self.bucket = os.environ['BUCKET']
        self.config = config
        # debug. The token is not printed
        print(f'Org: {self.org}\nBucket: {self.bucket}\nConfig: {self.config}')
        
        self.client = InfluxDBClient(
            url = self.url,
            token = self.token,
            org = self.org
        )
        self.write_api = self.client.write_api(write_options=SYNCHRONOUS)
    
    def __exit__(self, exc_type, exc_value, traceback):
        self.client.close()
    
    def write(self, record):
        #print('InfluxDBWriter write:', record)
        measurement = self.config['influxdb']['measurement']['probe']
        # if calibration is enabled, store as calibration measurement
        if record.get('calibration', False):
            measurement = self.config['influxdb']['measurement']['probe-calibration']
        try:
            p = Point(
                measurement) \
                .tag("probe_id", record['source_id'])\
                .tag("location", record['location'])\
                .field("batt", float(record['battery_level']))\
                .field("temp", float(record['temp']))\
                .field("light", int(record['light']))\
                .field("rssi", float(record['local_rssi']))
            if 'soil_moisture' in record:
                p.field("moist", float(record['soil_moisture']))
            if record['error_cca'] != None:
                p.field("error_cca", record['error_cca'])
            if record['error_ack'] != None:
                p.field("error_ack", record['error_ack'])
            if record['v_supply'] != None:
                p.field("v_supply", record['v_supply'])
            self.write_api.write(bucket=self.bucket, record=p)
        except Exception as e:
            print('Cant reach influx-db for record:', record)
            print(e)
    
    def write_water_counter(self, record):
        try:
            p = Point(
                self.config['influxdb']['measurement']['water-web-control']) \
                .field("water", float(record['water_liter']))\
                .field("battery", float(record['battery_volt']))\
                .field("rssi", float(record['rssi_dbm']))\
                .field("temp", float(record['temp_celsius']))
            self.write_api.write(bucket=self.bucket, record=p)
        except Exception as e:
            print('Cant reach influx-db for record:', record)
            print(e)
