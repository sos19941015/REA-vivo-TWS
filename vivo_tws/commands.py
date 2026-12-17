"""vivo/iQOO TWS Vendor (0x001B) & Qualcomm (0x000A) GAIA Command Catalog & Codecs.

Every opcode, payload byte offset, enum value, and bitmask is reverse-engineered
directly from com.vivo.vivotws v5.0.2.2.20.0 (LP3/c;, LP3/e;, Lr3/c;, LH3/a;,
EarbudSettingsFetcher, VivoNoiseReductionPreference, LT5/b;, LH5/d$a$a;, resources.arsc).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum, IntFlag
from typing import Dict, List, Optional, Tuple

from .gaia import GaiaPacket, VENDOR_QUALCOMM, VENDOR_VIVO, CMD_GET_API_VERSION


class VivoCommand(IntEnum):
    """vivo Vendor (0x001B) GAIA command opcodes.

    Convention: 0x01xx = SET, 0x02xx = GET (SET + 0x0100).
    """

    # --- Settings SET (0x01xx) ---
    SET_DOUBLE_CLICK = 0x0102
    SET_WEAR_MONITOR = 0x0103
    SET_MIC_MODE = 0x0104
    SET_AOV = 0x0105
    SET_VOLUME_SLIDE = 0x0106
    SET_AUTO_PLAY = 0x010B
    SET_ANC_MODE_LEGACY = 0x010C
    SWITCH_AOV = 0x0110
    SET_AUDIO_EFFECT = 0x0118
    SET_AUDIO_PLAY_STATE = 0x0120  # Find Earbuds V2 (ring start/stop)
    SET_TIME_HM = 0x0121           # [hour, minute]
    SET_NOISE_CONTROL = 0x0130     # [mode, depth] or [mode, depth, trans_effect]
    SET_PRESS_GESTURE = 0x0131     # [0x05=long / 0x06=triple, left, right]
    SET_FIT_TEST = 0x0132          # [state, reason]
    SET_DEVICE_NAME = 0x0133       # UTF-8 bytes
    SET_CALL_NOISE_REDUCTION = 0x0134
    SET_SPATIAL_AUDIO = 0x0139     # [switch] or [switch, mode]
    SET_SPATIAL_AUDIO_ABILITY = 0x013F
    SET_QUICK_VOICE = 0x0145
    SET_DUAL_DEVICES_STATE = 0x014A   # N * (mac[6] + connect_flag[1])
    SET_DUAL_CONNECTION_ENABLE = 0x014C  # host_mac[6] + enable[1]
    SET_QUICK_TOUCH_BUTTON = 0x0150   # [btn_type, bitmask]
    SET_LOW_LATENCY_GAMING = 0x0151
    SET_HEARING_PROTECTION = 0x0152
    SET_HEARING_NOTICE_SOUND = 0x0153
    SET_HQ_CODEC = 0x0157
    SET_SEIZE_SUPPORT = 0x015D
    SET_WIND_NOISE_REDUCTION = 0x015E
    SET_SEIZE_CONNECTION = 0x015F

    # --- Settings & Status GET (0x02xx) ---
    GET_DOUBLE_CLICK = 0x0202
    GET_WEAR_MONITOR = 0x0203
    GET_MIC_MODE = 0x0204
    GET_AOV = 0x0205
    GET_VOLUME_SLIDE = 0x0206
    GET_BATTERY = 0x0207
    GET_VERSION = 0x0209
    GET_AUTO_PLAY = 0x020B
    GET_ANC_MODE_LEGACY = 0x020C
    GET_EAR_STATE = 0x020D
    GET_PEER_MAC = 0x020F
    GET_SERIAL_NUMBER = 0x0215
    SET_AUDIO_PLAY_LEGACY = 0x0217  # Find Earbuds V1 (e.g. TWS Neo): payload [1]/[0]
    GET_AUDIO_EFFECT = 0x0218
    GET_PLATFORM_PROJECT = 0x021B
    GET_SUPPORT_FEATURES_V1 = 0x021C
    GET_SUPPORT_FEATURES_V2 = 0x021D
    GET_NOISE_CONTROL = 0x0230
    GET_PRESS_GESTURE = 0x0231      # payload [0x05=long / 0x06=triple]
    GET_FIT_TEST = 0x0232
    GET_CALL_NOISE_REDUCTION = 0x0234
    GET_SPATIAL_AUDIO = 0x0239
    GET_QUICK_VOICE = 0x0245
    GET_SPATIAL_AUDIO_ALGO = 0x0248
    GET_DUAL_ALL_DEVICES = 0x0249
    REPORT_DUAL_CONNECT_RESULT = 0x024B
    GET_DUAL_CONNECTION_ENABLE = 0x024C
    GET_QUICK_TOUCH_BUTTON = 0x0250
    GET_LOW_LATENCY_GAMING = 0x0251
    GET_HEARING_PROTECTION = 0x0252
    GET_HEARING_NOTICE_SOUND = 0x0253
    GET_HQ_CODEC_CONFIG = 0x0256
    GET_HQ_CODEC = 0x0257
    GET_HQ_CODEC_CURRENT = 0x0258
    GET_WIND_NOISE_REDUCTION = 0x025E
    REPORT_SEIZE_SWITCH = 0x025F

    # --- Misc / Time sync ---
    SYNC_DATETIME = 0x0509  # [year//100, year%100, month, day, hour, minute, second]


class ChargeState(IntFlag):
    """Bitmask from 0x0207 byte 4 (verified in LH5/d$a$a;)."""

    NONE = 0x00
    LEFT_CHARGING = 0x01
    RIGHT_CHARGING = 0x02
    BOX_CHARGING = 0x04


class EarState(IntFlag):
    """Bitmask from 0x020D byte 1 (verified in LT5/b; & LG4/e;)."""

    NONE = 0x00
    LEFT_IN_CASE = 0x01
    RIGHT_IN_CASE = 0x02
    LEFT_IN_EAR = 0x04
    RIGHT_IN_EAR = 0x08


class NoiseMode(IntEnum):
    """0x0130 / 0x0230 byte 0 (verified in VivoNoiseReductionPreference.onClick & d2)."""

    ANC = 0
    OFF = 1
    TRANSPARENCY = 2
    ERROR_WEAR_BOTH = 3


class AncDepth(IntEnum):
    """0x0130 / 0x0230 byte 1 (verified in VivoNoiseReductionPreference.N2 & m2)."""

    STANDARD = 0
    MILD = 1       # 輕度降噪
    DEEP = 2       # 深度降噪 / 通用 (v5)
    SMART = 3      # 智慧動態降噪
    NORMAL = 4     # 均衡/常規降噪
    AIRPLANE = 5   # 飛機場景 (v5)
    METRO = 6      # 地鐵場景 (v5)
    OFFICE = 7     # 通勤/辦公室場景 (v5)


class TransparentEffect(IntEnum):
    """0x0130 / 0x0230 byte 2 (verified in VivoNoiseReductionPreference.O2)."""

    NONE = 0
    STANDARD = 1      # 標準通透
    HUMAN_VOICE = 2   # 人聲增強
    ENHANCED = 3      # 高通透


class AudioEffect(IntEnum):
    """DeepX EQ presets for 0x0118 / 0x0218 (verified in resources.arsc)."""

    STANDARD = 0
    CLEAR_VOICE = 1        # 清澈人聲
    MEGA_BASS = 2          # 超重低音
    CLEAR_HIGH_PITCH = 3   # 清亮高音
    MONSTER_SOUND = 4      # Monster Sound / 沉浸音效
    AUDIOBOOKS = 5         # 沉浸聽書


class SpatialAudioMode(IntEnum):
    """0x0139 / 0x0239 Spatial Audio switch/mode."""

    OFF = 0
    FIXED = 1
    HEAD_TRACKING = 2


class DoubleClickAction(IntEnum):
    """Double-click action values for 0x0102 / 0x0202 (from resources.arsc).

    Left earbud uses raw value (0..6); Right earbud sets bit 4 (action | 0x10).
    """

    VOICE_ASSISTANT = 0
    PLAY_PAUSE = 1
    PREV_TRACK = 2
    NEXT_TRACK = 3
    TRANSLATION = 5
    NONE = 6


class LongPressAction(IntEnum):
    """Long-press action values for 0x0131 / 0x0231 with sub-type 0x05."""

    ANC_OFF = 8               # 降噪 / 關閉
    TRANS_OFF = 9             # 通透 / 關閉
    ANC_TRANS = 10            # 降噪 / 通透
    ANC_OFF_TRANS = 11        # 降噪 / 關閉 / 通透
    NONE = 255


class TriplePressAction(IntEnum):
    """Triple-press action values for 0x0131 / 0x0231 with sub-type 0x06."""

    VOICE_ASSISTANT = 3
    TRANSLATION = 5
    PREV_TRACK = 6
    NEXT_TRACK = 7
    NONE = 255


class VolumeSlideMode(IntEnum):
    """Volume slide gesture for 0x0106 / 0x0206 (from resources.arsc)."""

    NONE = 0
    LEFT_ONLY = 1
    RIGHT_ONLY = 2
    BOTH = 3


class QuickTouchFlag(IntFlag):
    """Bitmask for 0x0150 / 0x0250 Quick Touch Button (verified in LM5/b;)."""

    NONE = 0x00
    REJECT_CALL = 0x01
    ANSWER_HANGUP = 0x02
    PLAY_PAUSE = 0x04


class HqCodec(IntEnum):
    """High-quality codec index for 0x0157 / 0x0257 (from resources.arsc)."""

    CLOSE = 0
    APTX_ADAPTIVE = 1
    APTX_LOSSLESS = 2
    LDAC = 3
    AAC = 4


class FeatureId(IntEnum):
    """Feature IDs returned by 0x021D (Get Support Features V2, from EarbudFeatures)."""

    NOISE_REDUCTION = 2
    AUDIO_EFFECT = 3
    TOUCH_OPERATION = 5
    FIND_EARPHONE = 9
    SPATIAL_AUDIO = 12
    EAR_TEMPERATURE = 14
    NOISE_NO_TRANS = 16
    DUAL_CONNECTION = 17
    HEARING_PROTECTION = 18
    QUICK_TOUCH_OR_ANTI_WIND = 20
    SUPER_AUDIO = 21


# =====================================================================
# Decoded Response Data Structures
# =====================================================================

@dataclass
class ApiVersionInfo:
    protocol_version: int
    api_major: int
    api_minor: int


@dataclass
class BatteryInfo:
    left: int   # 0..100 or -1 if disconnected
    right: int  # 0..100 or -1 if disconnected
    box: int    # 0..100 or -1 if unknown/closed
    charge_state: ChargeState

    @property
    def left_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.LEFT_CHARGING)

    @property
    def right_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.RIGHT_CHARGING)

    @property
    def box_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.BOX_CHARGING)


@dataclass
class VersionInfo:
    left_sw: int
    left_hw: int
    right_sw: int
    right_hw: int
    model_id: int
    box_sw: int
    box_hw: int
    primary: int = 0

    @staticmethod
    def format_sw(val: int) -> str:
        if val in (0xFFFF, 0xFF, -1):
            return "--"
        major = (val >> 8) & 0xFF
        minor = val & 0xFF
        return f"v{major}.{minor:02d}" if major else f"v{val}"


@dataclass
class NoiseControlState:
    mode: int            # NoiseMode
    depth: int           # AncDepth
    transparent_effect: int = 1  # TransparentEffect
    error_wear_both: bool = False


@dataclass
class PressGestureState:
    gesture_type: int  # 0x05 = long press, 0x06 = triple press
    left: int
    right: int


@dataclass
class FitTestState:
    status: int     # 0=none, 2=complete, 3=testing
    left_result: int
    right_result: int


@dataclass
class DualDevice:
    mac: str
    cod: int
    connected: bool
    name: str
    is_host: bool = False


# =====================================================================
# MAC Address Helpers
# =====================================================================

def format_mac(raw: bytes) -> str:
    if len(raw) != 6:
        raise ValueError(f"Expected 6 MAC bytes, got {len(raw)}")
    return ":".join(f"{b:02X}" for b in raw)


def parse_mac(mac: str) -> bytes:
    cleaned = mac.replace(":", "").replace("-", "").strip()
    if len(cleaned) != 12:
        raise ValueError(f"Invalid MAC address: {mac!r}")
    return bytes.fromhex(cleaned)


def _signed_i8(b: int) -> int:
    return b - 256 if b >= 128 else b


# =====================================================================
# Packet Builders (TX)
# =====================================================================

def build_get_api_version() -> GaiaPacket:
    """Initial Qualcomm GAIA handshake packet (FF 01 00 00 00 0A 03 00)."""
    return GaiaPacket(VENDOR_QUALCOMM, CMD_GET_API_VERSION, b"")


def build_vivo_get(cmd: VivoCommand | int, payload: bytes = b"") -> GaiaPacket:
    return GaiaPacket(VENDOR_VIVO, int(cmd), payload)


def build_vivo_set_u8(cmd: VivoCommand | int, value: int) -> GaiaPacket:
    return GaiaPacket(VENDOR_VIVO, int(cmd), bytes([value & 0xFF]))


def build_set_noise_control(
    mode: int,
    depth: int,
    transparent_effect: Optional[int] = None,
) -> GaiaPacket:
    if transparent_effect is not None:
        payload = bytes([mode & 0xFF, depth & 0xFF, transparent_effect & 0xFF])
    else:
        payload = bytes([mode & 0xFF, depth & 0xFF])
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_NOISE_CONTROL, payload)


def build_set_double_click(side: str, action: int) -> GaiaPacket:
    """side = 'left' (0..6) or 'right' (action | 0x10)."""
    val = (action & 0x0F) | (0x10 if side.lower() == "right" else 0x00)
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_DOUBLE_CLICK, bytes([val]))


def build_get_press_gesture(gesture_type: int) -> GaiaPacket:
    """gesture_type: 0x05 = long press, 0x06 = triple press."""
    return GaiaPacket(VENDOR_VIVO, VivoCommand.GET_PRESS_GESTURE, bytes([gesture_type & 0xFF]))


def build_set_press_gesture(gesture_type: int, left: int, right: int) -> GaiaPacket:
    """gesture_type: 0x05 = long press, 0x06 = triple press."""
    return GaiaPacket(
        VENDOR_VIVO,
        VivoCommand.SET_PRESS_GESTURE,
        bytes([gesture_type & 0xFF, left & 0xFF, right & 0xFF]),
    )


def build_set_spatial_audio(switch: int, mode: Optional[int] = None) -> GaiaPacket:
    if mode is not None:
        payload = bytes([switch & 0xFF, mode & 0xFF])
    else:
        payload = bytes([switch & 0xFF])
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_SPATIAL_AUDIO, payload)


def build_set_quick_touch(btn_type: int, bitmask: int) -> GaiaPacket:
    return GaiaPacket(
        VENDOR_VIVO,
        VivoCommand.SET_QUICK_TOUCH_BUTTON,
        bytes([btn_type & 0xFF, bitmask & 0xFF]),
    )


def build_set_fit_test(start: bool, reason: int = 0) -> GaiaPacket:
    return GaiaPacket(
        VENDOR_VIVO,
        VivoCommand.SET_FIT_TEST,
        bytes([1 if start else 0, reason & 0xFF]),
    )


def build_rename_device(new_name: str) -> GaiaPacket:
    encoded = new_name.encode("utf-8")
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_DEVICE_NAME, encoded)


def build_find_earbuds(ring: bool, legacy_v1: bool = False) -> GaiaPacket:
    """Ring earbuds. V2 (default) uses 0x0120; V1 (TWS Neo) uses 0x0217."""
    cmd = VivoCommand.SET_AUDIO_PLAY_LEGACY if legacy_v1 else VivoCommand.SET_AUDIO_PLAY_STATE
    return GaiaPacket(VENDOR_VIVO, cmd, bytes([1 if ring else 0]))


def build_set_dual_connection_enable(host_mac: str, enable: bool) -> GaiaPacket:
    payload = parse_mac(host_mac) + bytes([1 if enable else 0])
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_DUAL_CONNECTION_ENABLE, payload)


def build_set_dual_devices_state(devices: List[Tuple[str, bool]]) -> GaiaPacket:
    """Encode 0x014A payload: N * (mac[6] + connect_flag[1])."""
    buf = bytearray()
    for mac, should_connect in devices:
        buf.extend(parse_mac(mac))
        buf.append(1 if should_connect else 0)
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SET_DUAL_DEVICES_STATE, bytes(buf))


def build_sync_datetime(dt: Optional[datetime] = None) -> GaiaPacket:
    now = dt or datetime.now()
    payload = bytes([
        now.year // 100,
        now.year % 100,
        now.month,
        now.day,
        now.hour,
        now.minute,
        now.second,
    ])
    return GaiaPacket(VENDOR_VIVO, VivoCommand.SYNC_DATETIME, payload)


# =====================================================================
# Response Decoders (RX — takes ACK data AFTER the 1-byte status)
# =====================================================================

def parse_api_version(data: bytes) -> Optional[ApiVersionInfo]:
    if len(data) < 3:
        return None
    return ApiVersionInfo(protocol_version=data[0], api_major=data[1], api_minor=data[2])


def parse_battery(data: bytes) -> Optional[BatteryInfo]:
    """Parse 0x0207 ACK data: [left(i8), right(i8), box(i8), chargeState(u8)]."""
    if len(data) < 4:
        return None
    return BatteryInfo(
        left=_signed_i8(data[0]),
        right=_signed_i8(data[1]),
        box=_signed_i8(data[2]),
        charge_state=ChargeState(data[3] & 0x07),
    )


def parse_version(data: bytes) -> Optional[VersionInfo]:
    """Parse 0x0209 ACK data: [lSw(2), lHw(1), rSw(2), rHw(1), model(1), bSw(1), bHw(1), primary?(1)]."""
    if len(data) < 9:
        return None
    left_sw = (data[0] << 8) | data[1]
    left_hw = data[2]
    right_sw = (data[3] << 8) | data[4]
    right_hw = data[5]
    model_id = data[6]
    box_sw = data[7]
    box_hw = data[8]
    primary = data[9] if len(data) >= 10 else 0
    return VersionInfo(
        left_sw=left_sw,
        left_hw=left_hw,
        right_sw=right_sw,
        right_hw=right_hw,
        model_id=model_id,
        box_sw=box_sw,
        box_hw=box_hw,
        primary=primary,
    )


def parse_ear_state(data: bytes) -> Optional[EarState]:
    if len(data) < 1:
        return None
    return EarState(data[0] & 0x0F)


def parse_peer_mac(data: bytes) -> Optional[str]:
    if len(data) < 6:
        return None
    return format_mac(data[:6])


def parse_serial_number(data: bytes) -> Optional[str]:
    if not data:
        return None
    sn_raw = data[:18]
    return sn_raw.rstrip(b"\x00").decode("ascii", errors="replace").strip()


def parse_platform_project(data: bytes) -> Optional[Tuple[str, str]]:
    """Parse 0x021B ACK data: [projLen, project, platLen, platform] -> (project, platform)."""
    if len(data) < 2:
        return None
    proj_len = data[0]
    if len(data) < 1 + proj_len + 1:
        return None
    project = data[1 : 1 + proj_len].decode("utf-8", errors="replace")
    plat_off = 1 + proj_len
    plat_len = data[plat_off]
    platform = data[plat_off + 1 : plat_off + 1 + plat_len].decode("utf-8", errors="replace")
    return project, platform


def parse_features_v2(data: bytes) -> Dict[int, int]:
    """Parse 0x021D ACK data: repeated (feature_id, version) pairs."""
    feats: Dict[int, int] = {}
    for i in range(0, len(data) - 1, 2):
        feats[data[i]] = data[i + 1]
    return feats


def parse_double_click(data: bytes) -> Optional[Tuple[int, int]]:
    """Parse 0x0202 ACK data: [left(u8), right(u8)] (strips bit 4 on right)."""
    if len(data) < 2:
        return None
    left = data[0] & 0x0F
    right = data[1] & 0x0F
    return left, right


def parse_noise_control(data: bytes) -> Optional[NoiseControlState]:
    """Parse 0x0230 / 0x0130 ACK data: [mode, depth, transEffect?]."""
    if len(data) < 2:
        return None
    mode = data[0]
    depth = data[1]
    trans = data[2] if len(data) >= 3 else 1
    return NoiseControlState(
        mode=mode,
        depth=depth,
        transparent_effect=trans,
        error_wear_both=(mode == NoiseMode.ERROR_WEAR_BOTH and depth == 0),
    )


def parse_press_gesture(data: bytes) -> Optional[PressGestureState]:
    """Parse 0x0231 / 0x0131 ACK data: [type(5/6), left, right]."""
    if len(data) < 3:
        return None
    return PressGestureState(gesture_type=data[0], left=data[1], right=data[2])


def parse_fit_test(data: bytes) -> Optional[FitTestState]:
    if len(data) < 3:
        return None
    return FitTestState(status=data[0], left_result=data[1], right_result=data[2])


def parse_dual_devices(data: bytes, host_mac: str = "") -> List[DualDevice]:
    """Parse 0x0249 ACK data (verified in LH3/a.q):
      [count, repeat(mac[6], cod[3], connected(1), nameLen(1), name[nameLen])]
    """
    if len(data) < 1:
        return []
    count = data[0]
    pos = 1
    devices: List[DualDevice] = []
    host_norm = host_mac.upper()
    for _ in range(count):
        if pos + 11 > len(data):
            break
        mac = format_mac(data[pos : pos + 6])
        cod = (data[pos + 6] << 16) | (data[pos + 7] << 8) | data[pos + 8]
        connected = data[pos + 9] == 1
        name_len = data[pos + 10]
        pos += 11
        if pos + name_len > len(data):
            name_bytes = data[pos:]
            pos = len(data)
        else:
            name_bytes = data[pos : pos + name_len]
            pos += name_len
        name = name_bytes.decode("utf-8", errors="replace").rstrip("\x00")
        devices.append(
            DualDevice(
                mac=mac,
                cod=cod,
                connected=connected,
                name=name or mac,
                is_host=(bool(host_norm) and mac.upper() == host_norm),
            )
        )
    return devices


def parse_dual_connect_result(data: bytes) -> Optional[Tuple[str, bool]]:
    """Parse 0x024B report: [mac[6], connected(0/1)]."""
    if len(data) < 7:
        return None
    return format_mac(data[:6]), data[6] == 1


def command_name(vendor_id: int, opcode: int) -> str:
    if vendor_id == VENDOR_QUALCOMM:
        q_names = {
            0x0300: "QCOM_GET_API_VERSION",
            0x0301: "QCOM_GET_CURRENT_RSSI",
            0x0302: "QCOM_GET_CURRENT_BATTERY_LEVEL",
            0x4001: "QCOM_REGISTER_NOTIFICATION",
            0x4002: "QCOM_CANCEL_NOTIFICATION",
            0x4003: "QCOM_EVENT_NOTIFICATION",
        }
        return q_names.get(opcode, f"QCOM_0x{opcode:04X}")
    if vendor_id == VENDOR_VIVO:
        try:
            return VivoCommand(opcode).name
        except ValueError:
            return f"VIVO_0x{opcode:04X}"
    return f"V{vendor_id:04X}_0x{opcode:04X}"
