from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json

import pytest

from pyaprs.aprs import parse_info
from pyaprs.config import AppConfig, config_to_dict, load_config, save_config, update_config_from_dict
from pyaprs.telemetry import FILE_SOURCE, TelemetryService, load_channels, read_number_file
from pyaprs.weather import (
    WeatherObservation, WeatherService, parse_ambient, parse_ecowitt, parse_tempest,
    parse_weatherlink, parse_wunderground, provider_request, weather_info,
)

T0 = datetime(2026, 12, 19, 16, 5, tzinfo=timezone.utc)
EPOCH = T0.timestamp()


def test_ambient_parse_and_device_pick():
    payload = [
        {"macAddress": "AA:BB:CC:00:00:01", "lastData": {"dateutc": EPOCH * 1000, "tempf": 10}},
        {"macAddress": "AA:BB:CC:00:00:02", "lastData": {
            "dateutc": EPOCH * 1000, "tempf": 31.6, "humidity": 84, "windspeedmph": 4.5,
            "windgustmph": 9.2, "winddir": 225, "baromrelin": 30.05, "hourlyrainin": 0.02,
            "dailyrainin": 0.11, "24hourrainin": 0.3, "solarradiation": 212.4}},
    ]
    obs = parse_ambient(payload, "aabbcc000002")
    assert obs.observed_at == T0
    assert obs.temperature_f == 31.6
    assert round(obs.pressure_mb, 1) == 1017.6
    assert obs.rain_24h_in == 0.3


def test_wunderground_parse():
    obs = parse_wunderground({"observations": [{
        "obsTimeUtc": "2026-12-19T16:05:00Z", "winddir": 270, "humidity": 60, "solarRadiation": 50,
        "imperial": {"temp": 28, "windSpeed": 3, "windGust": 7, "pressure": 29.92, "precipTotal": 0.04}}]})
    assert obs.observed_at == T0 and obs.wind_direction == 270 and obs.rain_midnight_in == 0.04
    assert obs.rain_1h_in is None


def test_ecowitt_parse():
    obs = parse_ecowitt({"code": 0, "msg": "success", "time": str(int(EPOCH)), "data": {
        "outdoor": {"temperature": {"time": str(int(EPOCH)), "value": "45.3"}, "humidity": {"value": "80"}},
        "wind": {"wind_speed": {"value": "3.1"}, "wind_gust": {"value": "6"}, "wind_direction": {"value": "90"}},
        "pressure": {"relative": {"value": "30.01"}},
        "rainfall": {"daily": {"value": "0.10"}, "1_hour": {"value": "0.01"}, "24_hours": {"value": "0.2"}},
        "solar_and_uvi": {"solar": {"value": "120"}}}})
    assert obs.temperature_f == 45.3 and obs.rain_1h_in == 0.01 and obs.wind_direction == 90


def test_ecowitt_zero_rain_is_a_measurement():
    obs = parse_ecowitt({"code": 0, "data": {"rainfall": {"1_hour": {"value": 0},
                                                      "daily": {"value": 0}}}})
    assert obs.rain_1h_in == 0 and obs.rain_midnight_in == 0


def test_tempest_parse_converts_metric():
    obs = parse_tempest({"obs": [{"timestamp": EPOCH, "air_temperature": 0.0, "relative_humidity": 90,
                                  "wind_avg": 2.0, "wind_gust": 4.0, "wind_direction": 180,
                                  "sea_level_pressure": 1013.2, "precip_accum_local_day": 25.4}]})
    assert obs.temperature_f == 32.0
    assert round(obs.wind_speed_mph, 1) == 4.5
    assert obs.rain_midnight_in == 1.0


def test_weatherlink_merges_sensors():
    obs = parse_weatherlink({"sensors": [
        {"data": [{"ts": EPOCH, "temp": 40.1, "hum": 70, "wind_speed_last": 5, "wind_dir_last": 10,
                   "rainfall_daily_in": 0.0}]},
        {"data": [{"ts": EPOCH, "bar_sea_level": 30.1}]}]})
    assert obs.temperature_f == 40.1 and round(obs.pressure_mb) == 1019


def test_provider_request_needs_keys_and_hides_secret_in_header():
    cfg = AppConfig().weather
    cfg.source = "weatherlink"
    with pytest.raises(Exception):
        provider_request(cfg)
    cfg.api_key, cfg.api_secret, cfg.station_id = "k", "s3cret", "1234"
    url, headers = provider_request(cfg)
    assert "s3cret" not in url and headers["X-Api-Secret"] == "s3cret"


def test_weather_info_is_a_complete_report_that_round_trips():
    obs = WeatherObservation(observed_at=T0, wind_direction=220, wind_speed_mph=4.4, wind_gust_mph=5,
                             temperature_f=-7, humidity=50, pressure_mb=990.0, rain_1h_in=0,
                             rain_24h_in=0, rain_midnight_in=0, solar_wm2=1050)
    info = weather_info(obs, 49.0583, -72.0292)
    # Same layout as the APRS 1.01 example "@092345z4903.50N/07201.75W_220/004g005t-07r000p000P000h50b09900"
    assert info == "@191605z4903.50N/07201.75W_220/004g005t-07r000p000P000h50b09900l050"
    packet = parse_info(source="AI3I-10", destination="APRS", info=info)
    assert packet.weather["temperature_f"] == -7
    assert packet.weather["pressure"] == 990.0
    assert packet.weather["humidity"] == 50
    assert packet.weather["luminosity"] == 1050
    assert packet.symbol_code == "_"


def test_weather_info_marks_unknown_wind_gust_and_temperature():
    info = weather_info(WeatherObservation(observed_at=T0, humidity=100), 40.75163, -79.5514)
    assert info.endswith("_.../...g...t...r...p...P...h00b.....")


def test_rf_weather_keeps_every_field_in_kenwood_order_and_drops_solar():
    # The Ambient report that a TM-D710 showed only as ">P": no hourly or 24 h rain.
    obs = WeatherObservation(observed_at=T0, wind_direction=270, wind_speed_mph=2, wind_gust_mph=2,
                             temperature_f=33, rain_midnight_in=0, humidity=76, pressure_mb=1010.2,
                             solar_wm2=87)
    rf = weather_info(obs, 40.75163, -79.5514, rf=True)
    assert rf.endswith("_270/002g002t033r...p...P000h76b10102")
    assert weather_info(obs, 40.75163, -79.5514).endswith("b10102L087")
    packet = parse_info(source="AI3I-10", destination="APRS", info=rf)
    assert packet.weather["temperature_f"] == 33 and packet.weather["humidity"] == 76


class FakeTx:
    def __init__(self):
        self.sent = []

    async def send(self, packet):
        self.sent.append(packet)
        return {"ok": True}


class FakeIGate:
    def __init__(self, ok=True):
        self.lines, self.ok = [], ok

    def can_send_is(self):
        return self.ok

    def send_is_line(self, line):
        if self.ok:
            self.lines.append(line)
        return self.ok


def _cfg():
    cfg = AppConfig()
    cfg.node.call = "AI3I-10"
    cfg.node.latitude, cfg.node.longitude = 40.75163, -79.5514
    cfg.weather.enabled = True
    cfg.weather.source = "ambient"
    cfg.safety.rf_transmit_enabled = True
    return cfg


def test_weather_service_sends_once_per_observation_and_skips_stale():
    cfg = _cfg()
    tx, ig = FakeTx(), FakeIGate()
    now = [EPOCH + 60]
    obs = WeatherObservation(observed_at=T0, temperature_f=30, wind_direction=0, wind_speed_mph=0,
                             solar_wm2=50)

    async def fetch(_):
        return obs

    svc = WeatherService(cfg, tx, ig, clock=lambda: now[0], fetch=fetch)
    first = asyncio.run(svc.poll_once())
    assert first["sent"] == ["rf", "aprs-is"]
    assert first["info"] == first["rf_info"]
    assert not first["rf_info"].endswith("L050") and first["aprs_is_info"].endswith("L050")
    assert tx.sent[0].path == ("WIDE2-1",)
    assert ig.lines[0].startswith("AI3I-10>APRS,TCPIP*:@191605z")
    again = asyncio.run(svc.poll_once())
    assert again["sent"] == [] and len(tx.sent) == 1
    forced = asyncio.run(svc.send_now())          # console button bypasses dup/RF spacing
    assert forced["sent"] == ["rf", "aprs-is"]
    now[0] = EPOCH + 3600
    stale = asyncio.run(svc.poll_once())
    assert stale["ok"] is False and "stale" in stale["error"]


def test_weather_send_now_explains_why_nothing_went_out():
    cfg = _cfg()
    cfg.safety.rf_transmit_enabled = False

    async def fetch(_):
        return WeatherObservation(observed_at=T0)

    svc = WeatherService(cfg, FakeTx(), FakeIGate(ok=False), clock=lambda: EPOCH, fetch=fetch)
    result = asyncio.run(svc.send_now())
    assert result["ok"] is False
    assert "RF transmit is disabled" in result["error"] and "APRS-IS" in result["error"]


def test_kenwood_rf_test_packets_preview_and_transmit_without_provider():
    cfg = _cfg()
    cfg.weather.source = "disabled"
    tx, ig = FakeTx(), FakeIGate()
    svc = WeatherService(cfg, tx, ig, clock=lambda: EPOCH)
    complete = svc.test_packet("complete")
    missing = svc.test_packet("missing_rain")
    assert complete.info.endswith("_270/005g008t034r000p000P000h65b10185 pyAPRS WX test")
    assert missing.info.endswith("_270/005g008t034r...p...P000h65b10185 pyAPRS WX test")
    assert parse_info(source=complete.source, destination=complete.destination,
                      info=complete.info).weather["temperature_f"] == 34
    result = asyncio.run(svc.send_test_packet("complete"))
    assert result["sent"] == ["rf"] and tx.sent == [complete] and not ig.lines
    cfg.safety.rf_transmit_enabled = False
    denied = asyncio.run(svc.send_test_packet("missing_rain"))
    assert denied["ok"] is False and len(tx.sent) == 1


def test_weather_secrets_are_not_returned_and_blank_keeps_them():
    cfg = _cfg()
    cfg.weather.api_key = "secret-key"
    public = config_to_dict(cfg)["weather"]
    assert "api_key" not in public and public["api_key_set"] is True
    update_config_from_dict(cfg, {"weather": {"api_key": "", "station_id": "KPAX1"}})
    assert cfg.weather.api_key == "secret-key" and cfg.weather.station_id == "KPAX1"


def test_config_round_trips_control_characters(tmp_path):
    cfg = AppConfig()
    cfg.beacon.text = 'First line\nSecond "line"'
    path = tmp_path / "pyaprs.toml"
    save_config(path, cfg)
    assert load_config(path).beacon.text == cfg.beacon.text


def test_telemetry_packets_definitions_and_file_inputs(tmp_path):
    sensor = tmp_path / "w1_slave"
    sensor.write_text("4b 01 4b 46 7f ff 0c 10 1c : crc=1c YES\n4b 01 4b 46 7f ff 0c 10 1c t=20687\n")
    door = tmp_path / "door"
    door.write_text("1\n")
    assert read_number_file(str(sensor)) == 20687
    cfg = _cfg()
    cfg.telemetry.channels = json.dumps({
        "analog": [{"source": "rf_packets"}, {"source": FILE_SOURCE, "path": str(sensor), "name": "Shack",
                    "unit": "degC", "multiply": 0.001, "scale": 0.5}, {}, {}, {"source": "cpu_temp"}],
        "bits": [{"source": "kiss"}, {"source": FILE_SOURCE, "path": str(door), "name": "Door"}],
    })
    totals = {"rf_packets_total": 100}
    svc = TelemetryService(cfg, FakeTx(), FakeIGate(), context=lambda: {**totals, "kiss": True},
                           clock=lambda: EPOCH, readers={
                               "cpu_temp": lambda: 45.5, "core_volts": lambda: None, "load": lambda: 0.2,
                               "mem_used": lambda: None, "disk_used": lambda: None, "cpu_mhz": lambda: None,
                               "wifi_dbm": lambda: None, "system_uptime_h": lambda: None,
                               "undervolt": lambda: False, "throttled_flags": lambda: 0})
    svc.frame_gap = 0
    result = asyncio.run(svc.send_now())
    packets = result["packets"]
    assert packets[0] == "T#000,100,041,000,000,091,11000000"
    assert packets[1] == ":AI3I-10  :PARM.RFpkt,Shack,,,CPU,TNC,Door"
    assert packets[2] == ":AI3I-10  :UNIT.pkts,degC,,,degC,on,on"
    assert packets[3] == ":AI3I-10  :EQNS.0,1,0,0,0.5,0,0,1,0,0,1,0,0,0.5,0"
    assert packets[4].startswith(":AI3I-10  :BITS.11111111,")
    assert packets[5].startswith(">pyAPRS v")
    totals["rf_packets_total"] = 130
    second = asyncio.run(svc.send_now())["packets"]
    assert second[0].startswith("T#001,030,")     # interval count, no definitions this time
    assert len(second) == 2


def test_telemetry_default_channels_fill_when_unset():
    analog, bits = load_channels("")
    assert all(ch.source for ch in analog) and all(b.source for b in bits)


def test_parser_reads_negative_temperature_and_h00():
    packet = parse_info(source="X", destination="APRS", info="_12191605c090s005g010t-12h00b10132")
    assert packet.weather["temperature_f"] == -12
    assert packet.weather["humidity"] == 100


def test_weather_fields_stay_fixed_width_at_extremes():
    from pyaprs.weather import _field
    assert _field("t", -5, 3) == "t-05"
    assert _field("t", -140, 3) == "t-99"
    assert _field("t", 1200, 3) == "t999"
    assert _field("b", 10185.4, 5) == "b10185"


def test_ambient_gust_ignores_daily_peak():
    from pyaprs.weather import parse_ambient
    obs = parse_ambient([{"macAddress": "AA", "lastData": {"dateutc": 1766000000000,
                                                            "maxdailygust": 31.0}}])
    assert obs.wind_gust_mph is None
