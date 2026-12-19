from __future__ import annotations

from pyaprs.aprs import parse_ax25_ui, parse_info
from pyaprs.ax25.frame import AX25Address, AX25Frame


def test_parse_status_packet():
    packet = parse_info(
        source="ai3i-7",
        destination="aprs",
        path=("WIDE1-1",),
        info=">hello aprs",
    )

    assert packet is not None
    assert packet.source == "AI3I-7"
    assert packet.destination == "APRS"
    assert packet.category == "status"
    assert packet.text == "hello aprs"


def test_parse_message_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=":N0CALL   :hello",
    )

    assert packet is not None
    assert packet.category == "message"
    assert packet.addressee == "N0CALL"
    assert packet.text == "hello"
    assert packet.message_kind == "message"


def test_parse_message_packet_with_message_id():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=":N0CALL   :hello{42",
    )

    assert packet is not None
    assert packet.category == "message"
    assert packet.text == "hello"
    assert packet.message_id == "42"


def test_parse_message_ack_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=":N0CALL   :ack42",
    )

    assert packet is not None
    assert packet.category == "message"
    assert packet.message_kind == "ack"
    assert packet.message_id == "42"
    assert packet.text == ""


def test_malformed_colon_packet_is_not_message():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=":N0CALL malformed",
    )

    assert packet is not None
    assert packet.category == "other"
    assert packet.addressee == ""


def test_parse_ax25_ui_packet():
    frame = AX25Frame.ui(
        dest=AX25Address.parse("APRS"),
        src=AX25Address.parse("AI3I-7"),
        info=b">pyAPRS test",
        repeaters=[AX25Address.parse("WIDE1-1")],
    )

    packet = parse_ax25_ui(frame)

    assert packet is not None
    assert packet.source == "AI3I-7"
    assert packet.path == ("WIDE1-1",)
    assert packet.category == "status"


def test_empty_info_is_not_aprs():
    assert parse_info(source="AI3I", destination="APRS", info="") is None


def test_aprs_data_type_categories_cover_protocol_surface():
    cases = {
        "'": "mic-e",
        "`": "mic-e",
        "}": "third-party",
        "{": "user-defined",
        "$": "raw-gps",
        "<": "station-capabilities",
        "[": "maidenhead-grid",
        ",": "invalid",
    }

    for type_code, category in cases.items():
        packet = parse_info(source="AI3I", destination="APRS", info=f"{type_code}payload")
        assert packet is not None
        assert packet.category == category


def test_unknown_payload_preserves_first_character_as_text():
    packet = parse_info(
        source="K3ARL-6",
        destination="BEACON",
        info="K3ARL Ogletown APRS Digipeater",
    )

    assert packet is not None
    assert packet.category == "other"
    assert packet.type_code == "K"
    assert packet.text == "K3ARL Ogletown APRS Digipeater"
    assert packet.display_text == "K3ARL Ogletown APRS Digipeater"


def test_parse_uncompressed_position_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="!4903.50N/07201.75W>Test comment",
    )

    assert packet is not None
    assert packet.category == "position"
    assert packet.latitude == 49.058333
    assert packet.longitude == -72.029167
    assert packet.symbol_table == "/"
    assert packet.symbol_code == ">"
    assert packet.comment == "Test comment"


def test_parse_position_with_course_speed():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="=4903.50N/07201.75W>090/036moving",
    )

    assert packet is not None
    assert packet.course == 90
    assert packet.speed == 36
    assert packet.comment == "moving"


def test_parse_position_altitude_extension():
    packet = parse_info(
        source="KD3AYB-9",
        destination="APOSB4",
        info="@272156z4109.87N/07844.96W(/A=000000Home TG-314287",
    )

    assert packet is not None
    assert packet.category == "position-timestamp"
    assert packet.latitude == 41.1645
    assert packet.longitude == -78.749333
    assert packet.altitude_ft == 0
    assert packet.comment == "Home TG-314287"
    assert packet.display_text == "Home TG-314287"


def test_parse_position_phg_extension():
    packet = parse_info(
        source="NF3Q-1",
        destination="APRX29",
        info="!4033.42NI07945.80W#PHG2000NF3Q Digipeater + iGate",
    )

    assert packet is not None
    assert packet.category == "position"
    assert packet.latitude == 40.557
    assert packet.longitude == -79.763333
    assert packet.symbol_table == "I"
    assert packet.symbol_code == "#"
    assert packet.phg == {
        "raw": "PHG2000",
        "power_watts": 4,
        "height_ft": 10,
        "gain_db": 0,
        "directivity_degrees": 0,
    }
    assert packet.comment == "NF3Q Digipeater + iGate"
    assert packet.display_text == "NF3Q Digipeater + iGate"


def test_parse_stacked_phg_and_altitude_extensions():
    packet = parse_info(
        source="AG3U-10",
        destination="APU25N",
        info="=4032.92NI07948.11W#PHG5160/A=000950 Allegheny Valley {UIV32}",
    )

    assert packet is not None
    assert packet.latitude == 40.548667
    assert packet.longitude == -79.801833
    assert packet.phg == {
        "raw": "PHG5160",
        "power_watts": 25,
        "height_ft": 20,
        "gain_db": 6,
        "directivity_degrees": 0,
    }
    assert packet.altitude_ft == 950
    assert packet.comment == " Allegheny Valley {UIV32}"
    assert packet.display_text == "Allegheny Valley {UIV32}"


def test_parse_position_range_extension():
    packet = parse_info(
        source="K3WRB-C",
        destination="APDG02",
        info="!4122.84ND08024.79W&RNG0001/A=000010 2m Voice (D-Star) 145.43000MHz -0.6000MHz",
    )

    assert packet is not None
    assert packet.range_miles == 1
    assert packet.altitude_ft == 10
    assert packet.comment == " 2m Voice (D-Star) 145.43000MHz -0.6000MHz"
    assert packet.display_text == "2m Voice (D-Star) 145.43000MHz -0.6000MHz"


def test_display_strips_frequency_separator_after_phg():
    packet = parse_info(
        source="K3PSG-1",
        destination="APRS",
        info="=4052.34N/07955.83WrPHG9480/147.300MHz T131 +060 Allstar Node 43418",
    )

    assert packet is not None
    assert packet.phg == {
        "raw": "PHG9480",
        "power_watts": 81,
        "height_ft": 160,
        "gain_db": 8,
        "directivity_degrees": 0,
    }
    assert packet.comment == "/147.300MHz T131 +060 Allstar Node 43418"
    assert packet.display_text == "147.300MHz T131 +060 Allstar Node 43418"


def test_parse_timestamped_position_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="/092345z4903.50N/07201.75W>timestamped",
    )

    assert packet is not None
    assert packet.latitude == 49.058333
    assert packet.longitude == -72.029167


def _compressed_coordinate(value: int) -> str:
    chars = []
    for divisor in (91**3, 91**2, 91, 1):
        digit, value = divmod(value, divisor)
        chars.append(chr(digit + 33))
    return "".join(chars)


def test_parse_compressed_position_packet():
    lat = 40.0
    lon = -75.0
    lat_text = _compressed_coordinate(round((90 - lat) * 380926))
    lon_text = _compressed_coordinate(round((lon + 180) * 190463))

    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=f"!/{lat_text}{lon_text}>compressed",
    )

    assert packet is not None
    assert packet.category == "position"
    assert packet.latitude == 40.0
    assert packet.longitude == -75.0
    assert packet.symbol_table == "/"
    assert packet.symbol_code == ">"
    assert packet.comment == "compressed"


def test_position_display_text_hides_base91_extension_without_comment():
    packet = parse_info(
        source="KC3ARY",
        destination="APDW16",
        info='!I:!&N:;")#  !|&+/LO7K(0xP"|',
    )

    assert packet is not None
    assert packet.category == "position"
    assert packet.latitude == 40.542166
    assert packet.longitude == -79.956002
    assert packet.comment == '  !|&+/LO7K(0xP"|'
    assert packet.display_text == ""


def test_parse_mic_e_position_packet():
    packet = parse_info(
        source="AI3I-7",
        destination="S32U6T",
        info="'" + chr(117 + 28) + chr(30 + 28) + chr(12 + 28) + chr(28) * 3 + ">/mic-e",
    )

    assert packet is not None
    assert packet.category == "mic-e"
    assert packet.latitude == 33.427333
    assert packet.longitude == -117.502
    assert packet.symbol_table == "/"
    assert packet.symbol_code == ">"
    assert packet.comment == "mic-e"
    assert packet.display_text == "mic-e"


def test_mic_e_display_text_removes_status_framing():
    packet = parse_info(
        source="KB8OTK-5",
        destination="TPUX0T",
        info="'l=gl \x1c#/]NEW MIDDLETOWN DIGI=",
    )

    assert packet is not None
    assert packet.category == "mic-e"
    assert packet.comment == "]NEW MIDDLETOWN DIGI="
    assert packet.display_text == "NEW MIDDLETOWN DIGI"


def test_mic_e_display_text_removes_telemetry_prefix():
    packet = parse_info(
        source="BARKYV",
        destination="T1QQ4T",
        info="'kUpl \x1c#/\"95}Scharf Solar 13.7V 30C 87F",
    )

    assert packet is not None
    assert packet.category == "mic-e"
    assert packet.comment == '"95}Scharf Solar 13.7V 30C 87F'
    assert packet.display_text == "Scharf Solar 13.7V 30C 87F"


def test_mic_e_display_text_hides_telemetry_without_comment():
    packet = parse_info(
        source="KC3PXH-9",
        destination="TPUX3V",
        info='`l0~l"J>/`"7F}_%',
    )

    assert packet is not None
    assert packet.category == "mic-e"
    assert packet.comment == '`"7F}_%'
    assert packet.display_text == ""


def test_mic_e_display_text_removes_status_suffix_after_telemetry():
    packet = parse_info(
        source="KD9EJE-9",
        destination="TPQQ6P",
        info='`l,:l"Yk/`"8E}Go Bears, Bulls, White Sox, Cubs and Blackhawks_1',
    )

    assert packet is not None
    assert packet.category == "mic-e"
    assert packet.comment == '`"8E}Go Bears, Bulls, White Sox, Cubs and Blackhawks_1'
    assert packet.display_text == "Go Bears, Bulls, White Sox, Cubs and Blackhawks"


def test_parse_position_weather_payload():
    packet = parse_info(
        source="WX1",
        destination="APRS",
        info="!4903.50N/07201.75W_c090s012g020t075r001p005P010h50b10132",
    )

    assert packet is not None
    assert packet.category == "position"
    assert packet.symbol_code == "_"
    assert packet.weather == {
        "wind_direction": 90,
        "wind_speed": 12,
        "wind_gust": 20,
        "temperature_f": 75,
        "rain_1h": 0.01,
        "rain_24h": 0.05,
        "rain_since_midnight": 0.1,
        "humidity": 50,
        "pressure": 1013.2,
    }


def test_parse_positionless_weather_payload():
    packet = parse_info(
        source="WX1",
        destination="APRS",
        info="_05271234c180s006g012t068h99b10085",
    )

    assert packet is not None
    assert packet.category == "weather"
    assert packet.weather == {
        "wind_direction": 180,
        "wind_speed": 6,
        "wind_gust": 12,
        "temperature_f": 68,
        "humidity": 99,
        "pressure": 1008.5,
    }


def test_parse_object_packet_with_position():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=";TEST     *052712z4903.50N/07201.75W>object",
    )

    assert packet is not None
    assert packet.category == "object"
    assert packet.object_name == "TEST"
    assert packet.object_alive is True
    assert packet.latitude == 49.058333
    assert packet.comment == "object"


def test_parse_short_object_name_without_false_compressed_position():
    packet = parse_info(
        source="K3SMT-4",
        destination="APN382",
        info=";EL-2600*111111z4000.12NE07901.42W0147.195MHz T123 K3SMT-R",
    )

    assert packet is not None
    assert packet.category == "object"
    assert packet.object_name == "EL-2600"
    assert packet.object_alive is True
    assert packet.latitude == 40.002
    assert packet.longitude == -79.023667
    assert packet.symbol_table == "E"
    assert packet.symbol_code == "0"
    assert packet.comment == "147.195MHz T123 K3SMT-R"


def test_malformed_object_does_not_parse_compressed_position_from_wrong_offset():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=";BROKEN   x111111z4000.12NE07901.42W0bad",
    )

    assert packet is not None
    assert packet.category == "object"
    assert packet.latitude is None
    assert packet.longitude is None


def test_parse_item_packet_with_position():
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info=")ITEM!4903.50N/07201.75W>item",
    )

    assert packet is not None
    assert packet.category == "item"
    assert packet.item_name == "ITEM"
    assert packet.item_alive is True
    assert packet.longitude == -72.029167


def test_telemetry_definitions_are_telemetry_not_messages():
    for word in ("PARM", "UNIT", "EQNS", "BITS"):
        packet = parse_info(source="KC3ARY", destination="APRS", path=(),
                            info=f":KC3ARY   :{word}.Batt,Temp,Light")
        assert packet is not None
        assert packet.category == "telemetry"
        assert packet.message_kind == f"telemetry-{word.lower()}"
        assert packet.addressee == "KC3ARY"


def test_message_that_merely_mentions_parm_is_still_a_message():
    packet = parse_info(source="K3ABC", destination="APRS", path=(),
                        info=":N0CALL   :PARM is set now{12")
    assert packet.category == "message" and packet.message_kind == "message"
