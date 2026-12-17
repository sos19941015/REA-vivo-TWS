"""Comprehensive unit & integration tests for vivo TWS Companion for Windows."""

from __future__ import annotations

import ctypes
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vivo_tws.ble_parser import parse_raw_scan_record, parse_vivo_ble_section
from vivo_tws.client import VivoTwsClient
from vivo_tws.commands import (
    AncDepth,
    AudioEffect,
    ChargeState,
    DoubleClickAction,
    EarState,
    FeatureId,
    HqCodec,
    LongPressAction,
    NoiseMode,
    QuickTouchFlag,
    SpatialAudioMode,
    TransparentEffect,
    TriplePressAction,
    VivoCommand,
    VolumeSlideMode,
    build_find_earbuds,
    build_get_api_version,
    build_rename_device,
    build_set_double_click,
    build_set_dual_connection_enable,
    build_set_dual_devices_state,
    build_set_noise_control,
    build_set_press_gesture,
    build_sync_datetime,
    parse_battery,
    parse_double_click,
    parse_dual_devices,
    parse_ear_state,
    parse_features_v2,
    parse_noise_control,
    parse_peer_mac,
    parse_platform_project,
    parse_serial_number,
    parse_version,
)
from vivo_tws.gaia import (
    CMD_GET_API_VERSION,
    GaiaAckStatus,
    GaiaPacket,
    GaiaStreamParser,
    VENDOR_QUALCOMM,
    VENDOR_VIVO,
)
from vivo_tws.models import ModelDatabase
from vivo_tws.transport import (
    MockTwsTransport,
    _GUID,
    _SOCKADDR_BTH,
    bth_addr_to_mac_str,
    is_vivo_sdp_uuid,
    mac_str_to_bth_addr,
)


class TestGaiaFraming(unittest.TestCase):
    def test_handshake_frame_exact_bytes(self):
        pkt = build_get_api_version()
        raw = pkt.to_bytes()
        self.assertEqual(raw, bytes.fromhex("FF 01 00 00 00 0A 03 00"))
        parser = GaiaStreamParser()
        parsed = parser.feed(raw)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].vendor_id, VENDOR_QUALCOMM)
        self.assertEqual(parsed[0].command_id, CMD_GET_API_VERSION)
        self.assertEqual(parsed[0].payload, b"")

    def test_checksum_and_fragmentation_and_garbage_resync(self):
        pkt = GaiaPacket(VENDOR_VIVO, VivoCommand.SET_NOISE_CONTROL, b"\x00\x02\x01", use_checksum=True)
        frame = pkt.to_bytes()
        self.assertEqual(frame[2], 0x01)
        # Verify XOR checksum byte
        xor = 0
        for b in frame[:-1]:
            xor ^= b
        self.assertEqual(frame[-1], xor)

        # Feed garbage prefix + 1-byte chunks
        parser = GaiaStreamParser()
        stream = b"\x11\x22\x33" + frame + frame
        out = []
        for b in stream:
            out.extend(parser.feed(bytes([b])))
        self.assertEqual(len(out), 2)
        self.assertEqual(parser.dropped_bytes, 3)
        self.assertEqual(out[0].payload, b"\x00\x02\x01")
        self.assertEqual(out[1].opcode, VivoCommand.SET_NOISE_CONTROL)

    def test_bad_checksum_rejected_and_resynced(self):
        good = GaiaPacket(VENDOR_VIVO, VivoCommand.GET_BATTERY, b"", use_checksum=True).to_bytes()
        bad = bytearray(good)
        bad[-1] ^= 0x55  # corrupt checksum
        parser = GaiaStreamParser()
        out = parser.feed(bytes(bad) + good)
        self.assertEqual(parser.checksum_errors, 1)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].opcode, VivoCommand.GET_BATTERY)

    def test_v4_16bit_length_extension(self):
        big_payload = bytes(range(256)) * 2  # 512 bytes > 254
        pkt = GaiaPacket(VENDOR_VIVO, VivoCommand.SET_DEVICE_NAME, big_payload, version=4, use_checksum=True)
        raw = pkt.to_bytes()
        self.assertEqual(raw[1], 4)
        self.assertEqual(raw[2], 0x03)  # checksum + length_ext
        self.assertEqual((raw[3] << 8) | raw[4], 512)
        parsed = GaiaStreamParser().feed(raw)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].payload, big_payload)


class TestCommandCodecs(unittest.TestCase):
    def test_battery_and_charge_bits(self):
        # L=95%, R=-1(disconnected), Box=60%, Left+Box charging (0x05)
        bat = parse_battery(bytes([95, 0xFF, 60, 0x05]))
        self.assertIsNotNone(bat)
        self.assertEqual(bat.left, 95)
        self.assertEqual(bat.right, -1)
        self.assertEqual(bat.box, 60)
        self.assertTrue(bat.left_charging)
        self.assertFalse(bat.right_charging)
        self.assertTrue(bat.box_charging)

    def test_ear_state_bits(self):
        # Left in ear (0x04) + Right in case (0x02) = 0x06
        es = parse_ear_state(bytes([0x06]))
        self.assertEqual(es, EarState.LEFT_IN_EAR | EarState.RIGHT_IN_CASE)

    def test_version_and_platform_and_features(self):
        ver = parse_version(bytes([0x01, 0x20, 0x02, 0x01, 0x20, 0x02, 128, 0x10, 0x01, 0x01]))
        self.assertEqual(ver.left_sw, 0x0120)
        self.assertEqual(ver.model_id, 128)
        self.assertEqual(ver.primary, 1)

        proj_plat = parse_platform_project(b"\x07DPD2337\x07QCC5181")
        self.assertEqual(proj_plat, ("DPD2337", "QCC5181"))

        feats = parse_features_v2(bytes([2, 3, 17, 1, 9, 2]))
        self.assertEqual(feats[FeatureId.NOISE_REDUCTION], 3)
        self.assertEqual(feats[FeatureId.DUAL_CONNECTION], 1)

        self.assertEqual(parse_peer_mac(bytes.fromhex("AA BB CC DD EE FF")), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(parse_serial_number(b"SN1234567890123456\x01"), "SN1234567890123456")

    def test_noise_control_and_gestures(self):
        pkt = build_set_noise_control(NoiseMode.TRANSPARENCY, AncDepth.DEEP, TransparentEffect.HUMAN_VOICE)
        self.assertEqual(pkt.payload, bytes([2, 2, 2]))
        nc = parse_noise_control(bytes([3, 0]))
        self.assertTrue(nc.error_wear_both)

        # Double click right sets bit 4 (0x10)
        p_dc_r = build_set_double_click("right", DoubleClickAction.NEXT_TRACK)
        self.assertEqual(p_dc_r.payload, bytes([0x13]))
        self.assertEqual(parse_double_click(bytes([0x01, 0x13])), (1, 3))

        # Long press & Triple press
        p_lp = build_set_press_gesture(0x05, LongPressAction.ANC_OFF_TRANS, LongPressAction.NONE)
        self.assertEqual(p_lp.payload, bytes([0x05, 11, 255]))

        # Find earbuds V1 vs V2
        self.assertEqual(build_find_earbuds(True, legacy_v1=False).opcode, VivoCommand.SET_AUDIO_PLAY_STATE)
        self.assertEqual(build_find_earbuds(True, legacy_v1=True).opcode, VivoCommand.SET_AUDIO_PLAY_LEGACY)

        # Rename & datetime
        self.assertEqual(build_rename_device("MyTWS").payload, b"MyTWS")
        dt_pkt = build_sync_datetime(datetime(2026, 4, 15, 14, 30, 5))
        self.assertEqual(dt_pkt.payload, bytes([20, 26, 4, 15, 14, 30, 5]))

    def test_dual_connection_codecs(self):
        # Encode 0x014C enable
        en = build_set_dual_connection_enable("11:22:33:44:55:66", True)
        self.assertEqual(en.payload, bytes.fromhex("11 22 33 44 55 66 01"))

        # Encode 0x014A device connect list
        st = build_set_dual_devices_state([("11:22:33:44:55:66", True), ("AA:BB:CC:DD:EE:FF", False)])
        self.assertEqual(st.payload, bytes.fromhex("11 22 33 44 55 66 01 AA BB CC DD EE FF 00"))

        # Decode 0x0249 device list
        raw = bytearray([2])
        raw.extend(bytes.fromhex("11 22 33 44 55 66 00 01 0C 01 02"))
        raw.extend(b"PC")
        raw.extend(bytes.fromhex("AA BB CC DD EE FF 5A 02 0C 00 05"))
        raw.extend(b"Phone")
        devs = parse_dual_devices(bytes(raw), host_mac="11:22:33:44:55:66")
        self.assertEqual(len(devs), 2)
        self.assertTrue(devs[0].is_host and devs[0].connected and devs[0].name == "PC")
        self.assertFalse(devs[1].is_host or devs[1].connected)
        self.assertEqual(devs[1].name, "Phone")


class TestBleFastPairParser(unittest.TestCase):
    def test_parse_v1_section_and_raw_scan(self):
        # Construct exact 22-byte V1 AD structure (len=21, type=0x16, uuid=0x8486 LE)
        ad = bytearray(22)
        ad[0] = 21
        ad[1] = 0x16
        ad[2] = 0x86
        ad[3] = 0x84
        ad[12] = (1 << 3) | 2  # pair_state=1, earbuds_count=2
        ad[13] = 80            # box battery
        ad[14] = 95            # right battery
        ad[15] = 90            # left battery
        ad[16] = 0x03          # left + right charging
        ad[17] = 128           # model 128
        ad[18:22] = b"\x01\x02\x03\x04"

        info = parse_raw_scan_record(bytes(ad), address="DE:AD:BE:EF:00:01", rssi=-52)
        self.assertIsNotNone(info)
        self.assertEqual(info.model_id, 128)
        self.assertEqual(info.box_battery, 80)
        self.assertEqual(info.right_battery, 95)
        self.assertEqual(info.left_battery, 90)
        self.assertTrue(info.left_charging and info.right_charging and not info.box_charging)
        self.assertEqual(info.pair_state, 1)
        self.assertEqual(info.base_earbuds_count, 2)

        # WinRT stripped section (starts at UUID bytes, no len/type)
        info2 = parse_vivo_ble_section(bytes(ad[2:]), address="DE:AD:BE:EF:00:01", includes_ad_header=False)
        self.assertIsNotNone(info2)
        self.assertEqual(info2.left_battery, 90)
        self.assertEqual(info2.model_id, 128)


class TestWin32StructsAndModels(unittest.TestCase):
    def test_sockaddr_bth_exact_30_bytes(self):
        # Windows SDK ws2bth.h SOCKADDR_BTH MUST be 30 bytes packed
        self.assertEqual(ctypes.sizeof(_SOCKADDR_BTH), 30)
        g = _GUID.from_uuid_str("00000837-d102-11e1-9b23-00025b00a5a5")
        self.assertEqual(g.to_uuid_str(), "00000837-d102-11e1-9b23-00025b00a5a5")
        self.assertTrue(is_vivo_sdp_uuid("00000837-d102-11e1-9b23-00025b00a5a5"))
        self.assertTrue(is_vivo_sdp_uuid("8486eb03-d102-11e1-9b23-00025b00a5a5"))
        self.assertFalse(is_vivo_sdp_uuid("0000110b-0000-1000-8000-00805f9b34fb"))

        addr_int = mac_str_to_bth_addr("AA:BB:CC:11:22:33")
        self.assertEqual(bth_addr_to_mac_str(addr_int), "AA:BB:CC:11:22:33")

    def test_model_database_51_models_and_icons(self):
        db = ModelDatabase()
        self.assertEqual(len(db), 51)
        m0 = db.get_by_id(0)
        self.assertIsNotNone(m0)
        self.assertEqual(m0.name, "vivo TWS 1")
        matched = db.match_by_name("vivo TWS 4 Hi-Fi")
        self.assertIsNotNone(matched)
        icons = matched.icon_paths()
        self.assertIsNotNone(icons["left"])
        self.assertIsNotNone(icons["right"])


class TestEndToEndClientAndServer(unittest.TestCase):
    def test_client_handshake_sync_and_commands(self):
        client = VivoTwsClient()
        transport = MockTwsTransport(model_id=128)
        state = client.connect_with_transport(transport)
        try:
            self.assertTrue(state["connected"])
            self.assertEqual(state["left_battery"], 92)
            self.assertEqual(state["right_battery"], 88)
            self.assertEqual(state["box_battery"], 75)
            self.assertEqual(state["model_id"], 128)
            self.assertEqual(state["serial_number"], "VTW4HIFI2025001234")
            self.assertTrue(state["left_in_ear"] and state["right_in_ear"])
            self.assertTrue(state["dual_connection_enabled"])
            self.assertEqual(len(state["dual_devices"]), 3)
            self.assertEqual(state["hq_current_codec"], 3)
            self.assertEqual(state["audio_codec"]["codec_name"], "LDAC")
            self.assertIn("990 kbps", state["audio_codec"]["bt_bitrate"])
            self.assertIn("LDAC", state["audio_codec"]["supported_codecs"])

            # Mutate ANC, EQ, Gaming, Gestures, Rename, Dual Connection
            client.set_noise_control(NoiseMode.TRANSPARENCY, AncDepth.DEEP, TransparentEffect.HUMAN_VOICE)
            client.set_audio_effect(AudioEffect.MEGA_BASS)
            client.set_low_latency_gaming(True)
            client.set_double_click("left", DoubleClickAction.PREV_TRACK)
            client.set_long_press(LongPressAction.ANC_TRANS, LongPressAction.ANC_OFF)
            client.set_triple_press(TriplePressAction.VOICE_ASSISTANT, TriplePressAction.NEXT_TRACK)
            client.set_volume_slide(VolumeSlideMode.RIGHT_ONLY)
            client.set_quick_touch(int(QuickTouchFlag.PLAY_PAUSE))
            client.find_earbuds(True)
            client.rename_device("My vivo TWS")
            client.set_dual_device_connection("88:C6:26:11:22:33", True)

            st = client.get_state_dict()
            self.assertEqual(st["noise_mode"], NoiseMode.TRANSPARENCY)
            self.assertEqual(st["transparent_effect"], TransparentEffect.HUMAN_VOICE)
            self.assertEqual(st["audio_effect"], AudioEffect.MEGA_BASS)
            self.assertTrue(st["low_latency_gaming"])
            self.assertEqual(st["double_click_left"], DoubleClickAction.PREV_TRACK)
            self.assertEqual(st["long_press_left"], LongPressAction.ANC_TRANS)
            self.assertEqual(st["triple_press_left"], TriplePressAction.VOICE_ASSISTANT)
            self.assertEqual(st["volume_slide"], VolumeSlideMode.RIGHT_ONLY)
            self.assertEqual(st["quick_touch_mask"], int(QuickTouchFlag.PLAY_PAUSE))
            self.assertTrue(st["ringing"])
            self.assertEqual(st["device_name"], "My vivo TWS")
            ipad = [d for d in st["dual_devices"] if d["mac"] == "88:C6:26:11:22:33"][0]
            self.assertTrue(ipad["connected"])

            # Verify unsolicited battery update push
            transport.inject_unsolicited(
                GaiaPacket(VENDOR_VIVO, VivoCommand.GET_BATTERY, bytes([50, 45, 70, 0x01]))
            )
            import time
            time.sleep(0.15)
            self.assertEqual(client.state.left_battery, 50)
            self.assertEqual(client.state.right_battery, 45)
            self.assertTrue(client.get_state_dict()["left_charging"])
        finally:
            client.disconnect()

    def test_fastapi_endpoints(self):
        from fastapi.testclient import TestClient
        from vivo_tws.server import create_app

        app = create_app()
        with TestClient(app) as tc:
            r = tc.get("/")
            self.assertEqual(r.status_code, 200)
            self.assertIn("vivo TWS", r.text)

            r = tc.get("/api/models")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["count"], 51)

            r = tc.post("/api/connect", json={"simulator": True, "simulator_model_id": 128})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["state"]["connected"])

            r = tc.post("/api/noise", json={"mode": 2, "transparent_effect": 2})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["state"]["noise_mode"], 2)

            r = tc.post("/api/raw", json={"vendor_id": 0x001B, "command_id": 0x0207, "payload_hex": ""})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["ack"]["status"], "SUCCESS")

            # Verify live WebSocket initial state & packet dump
            with tc.websocket_connect("/ws") as ws:
                msg1 = ws.receive_json()
                msg2 = ws.receive_json()
                self.assertEqual(msg1["type"], "state")
                self.assertTrue(msg1["data"]["connected"])
                self.assertEqual(msg2["type"], "packets_init")
                self.assertGreater(len(msg2["data"]), 0)

            r = tc.post("/api/disconnect")
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.json()["state"]["connected"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
