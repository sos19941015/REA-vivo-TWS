"""Native Windows Bluetooth Classic RFCOMM Transport & Simulator.

Reverse-engineered transport details from com.vivo.vivotws v5.0.2.2.20.0:
  - RFCOMM Service UUID priority (LR1/d.b, LR1/e):
      1. GAIA_MAIN_NEO:            00000837-d102-11e1-9b23-00025b00a5a5
      2. GAIA_TRANSPORT_DEFAULT:   00001101-0000-1000-8000-00805f9b34fb (SPP)
      3. GAIA_TRANSPORT_LEGACY:    00001107-d102-11e1-9b23-00025b00a5a5 (GAIA)
  - Device identification SDP UUIDs (LT5/i, Lc3/D):
      - 8486eb03-d102-11e1-9b23-00025b00a5a5
      - 8486eb04-d102-11e1-9b23-00025b00a5a5
      - 8486ffff-d102-11e1-9b23-00025b00a5a5
      - 00000837-d102-11e1-9b23-00025b00a5a5
      - Or any UUID starting with "8486" (plus reversed byte-order variants)

Windows Implementation:
  - Uses BluetoothAPIs.dll (Win32 built-in) for paired device discovery, SDP service
    GUID enumeration, and local radio MAC retrieval.
  - Uses Ws2_32.dll (Winsock2) AF_BTH / BTHPROTO_RFCOMM with packed SOCKADDR_BTH
    (serviceClassId GUID + port=0 for automatic Windows SDP channel resolution),
    falling back to explicit channel connect if needed.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import queue
import socket
import sys
import threading
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .commands import (
    AncDepth,
    AudioEffect,
    ChargeState,
    DoubleClickAction,
    DualDevice,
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
    format_mac,
    parse_mac,
)
from .gaia import (
    CMD_GET_API_VERSION,
    GaiaAckStatus,
    GaiaPacket,
    GaiaStreamParser,
    VENDOR_QUALCOMM,
    VENDOR_VIVO,
)

logger = logging.getLogger(__name__)

# Exact RFCOMM connect priority from LR1/d; & LR1/e;
UUID_GAIA_MAIN_NEO = "00000837-d102-11e1-9b23-00025b00a5a5"
UUID_GAIA_MAIN_NEO_REV = "a5a5005b-0200-239b-e111-02d137080000"
UUID_SPP = "00001101-0000-1000-8000-00805f9b34fb"
UUID_GAIA_LEGACY = "00001107-d102-11e1-9b23-00025b00a5a5"

RFCOMM_CONNECT_UUIDS: Tuple[Tuple[str, str], ...] = (
    ("GAIA_MAIN_NEO", UUID_GAIA_MAIN_NEO),
    ("SPP", UUID_SPP),
    ("GAIA_LEGACY", UUID_GAIA_LEGACY),
)

# Device identification SDP UUIDs from LT5/i;
VIVO_IDENT_UUIDS = {
    "8486eb03-d102-11e1-9b23-00025b00a5a5",
    "a5a5005b-0200-239b-e111-02d103eb8684",
    "8486eb04-d102-11e1-9b23-00025b00a5a5",
    "a5a5005b-0200-239b-e111-02d104eb8684",
    "8486ffff-d102-11e1-9b23-00025b00a5a5",
    UUID_GAIA_MAIN_NEO,
    UUID_GAIA_MAIN_NEO_REV,
    UUID_GAIA_LEGACY,
}

VIVO_NAME_HINTS = ("vivo tws", "iqoo tws", "tws neo", "tws air", "tws a1", "dpd2")


@dataclass
class DiscoveredDevice:
    """Paired Bluetooth Classic device found on Windows."""

    address: str
    name: str
    connected: bool = False
    remembered: bool = True
    authenticated: bool = True
    class_of_device: int = 0
    service_uuids: List[str] = field(default_factory=list)
    is_vivo_tws: bool = False
    matched_model_id: Optional[int] = None
    matched_model_name: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "name": self.name,
            "connected": self.connected,
            "remembered": self.remembered,
            "authenticated": self.authenticated,
            "class_of_device": self.class_of_device,
            "service_uuids": self.service_uuids,
            "is_vivo_tws": self.is_vivo_tws,
            "matched_model_id": self.matched_model_id,
            "matched_model_name": self.matched_model_name,
        }


def is_vivo_sdp_uuid(u: str) -> bool:
    low = u.lower().strip("{}")
    return low in VIVO_IDENT_UUIDS or low.startswith("8486")


def is_vivo_device_name(name: str) -> bool:
    low = (name or "").lower()
    return any(hint in low for hint in VIVO_NAME_HINTS)


# =====================================================================
# Win32 BluetoothAPIs.dll & Ws2_32.dll ctypes Structures
# =====================================================================

AF_BTH = 32
BTHPROTO_RFCOMM = 3
SOCK_STREAM = 1
SOL_SOCKET = 0xFFFF
SO_RCVTIMEO = 0x1006
SO_SNDTIMEO = 0x1005
INVALID_SOCKET = ctypes.c_size_t(-1).value
SOCKET_ERROR = -1


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_uuid_str(cls, uuid_str: str) -> "_GUID":
        u = uuid.UUID(uuid_str)
        raw = u.bytes_le
        g = cls()
        ctypes.memmove(ctypes.byref(g), raw, 16)
        return g

    def to_uuid_str(self) -> str:
        raw = bytes(self)
        return str(uuid.UUID(bytes_le=raw))


class _SOCKADDR_BTH(ctypes.Structure):
    """Exact Windows SDK ws2bth.h SOCKADDR_BTH (packed 1-byte, 30 bytes total)."""

    _pack_ = 1
    _fields_ = [
        ("addressFamily", ctypes.c_uint16),
        ("btAddr", ctypes.c_uint64),
        ("serviceClassId", _GUID),
        ("port", ctypes.c_uint32),
    ]


class _SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wt.WORD),
        ("wMonth", wt.WORD),
        ("wDayOfWeek", wt.WORD),
        ("wDay", wt.WORD),
        ("wHour", wt.WORD),
        ("wMinute", wt.WORD),
        ("wSecond", wt.WORD),
        ("wMilliseconds", wt.WORD),
    ]


class _BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD)]


class _BLUETOOTH_RADIO_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("address", ctypes.c_uint64),
        ("szName", wt.WCHAR * 248),
        ("ulClassofDevice", wt.ULONG),
        ("lmpSubversion", wt.USHORT),
        ("manufacturer", wt.USHORT),
    ]


class _BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("fReturnAuthenticated", wt.BOOL),
        ("fReturnRemembered", wt.BOOL),
        ("fReturnUnknown", wt.BOOL),
        ("fReturnConnected", wt.BOOL),
        ("fIssueInquiry", wt.BOOL),
        ("cTimeoutMultiplier", ctypes.c_ubyte),
        ("hRadio", wt.HANDLE),
    ]


class _BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("Address", ctypes.c_uint64),
        ("ulClassofDevice", wt.ULONG),
        ("fConnected", wt.BOOL),
        ("fRemembered", wt.BOOL),
        ("fAuthenticated", wt.BOOL),
        ("stLastSeen", _SYSTEMTIME),
        ("stLastUsed", _SYSTEMTIME),
        ("szName", wt.WCHAR * 248),
    ]


class _WSADATA(ctypes.Structure):
    _fields_ = [
        ("wVersion", wt.WORD),
        ("wHighVersion", wt.WORD),
        ("iMaxSockets", ctypes.c_ushort),
        ("iMaxUdpDg", ctypes.c_ushort),
        ("lpVendorInfo", ctypes.c_void_p),
        ("szDescription", ctypes.c_char * 257),
        ("szSystemStatus", ctypes.c_char * 129),
    ]


def mac_str_to_bth_addr(mac: str) -> int:
    raw = parse_mac(mac)
    return int.from_bytes(raw, byteorder="big")


def bth_addr_to_mac_str(addr: int) -> str:
    return ":".join(f"{(addr >> (8 * i)) & 0xFF:02X}" for i in range(5, -1, -1))


def get_local_bluetooth_mac() -> str:
    """Return local Windows Bluetooth adapter MAC address (or empty string)."""
    if sys.platform != "win32":
        return ""
    try:
        btapi = ctypes.WinDLL("BluetoothAPIs.dll")
        k32 = ctypes.WinDLL("kernel32.dll")
        btapi.BluetoothFindFirstRadio.argtypes = [ctypes.POINTER(_BLUETOOTH_FIND_RADIO_PARAMS), ctypes.POINTER(wt.HANDLE)]
        btapi.BluetoothFindFirstRadio.restype = wt.HANDLE
        btapi.BluetoothFindRadioClose.argtypes = [wt.HANDLE]
        btapi.BluetoothFindRadioClose.restype = wt.BOOL
        btapi.BluetoothGetRadioInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_BLUETOOTH_RADIO_INFO)]
        btapi.BluetoothGetRadioInfo.restype = wt.DWORD
        k32.CloseHandle.argtypes = [wt.HANDLE]

        params = _BLUETOOTH_FIND_RADIO_PARAMS(dwSize=ctypes.sizeof(_BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wt.HANDLE()
        h_find = btapi.BluetoothFindFirstRadio(ctypes.byref(params), ctypes.byref(h_radio))
        if not h_find:
            return ""
        try:
            info = _BLUETOOTH_RADIO_INFO(dwSize=ctypes.sizeof(_BLUETOOTH_RADIO_INFO))
            if btapi.BluetoothGetRadioInfo(h_radio, ctypes.byref(info)) == 0:
                return bth_addr_to_mac_str(info.address)
            return ""
        finally:
            k32.CloseHandle(h_radio)
            btapi.BluetoothFindRadioClose(h_find)
    except Exception as exc:
        logger.debug("get_local_bluetooth_mac failed: %s", exc)
        return ""


def discover_paired_devices(model_db=None) -> List[DiscoveredDevice]:
    """Enumerate paired Windows Bluetooth Classic devices and their SDP service UUIDs."""
    if sys.platform != "win32":
        return []
    devices: List[DiscoveredDevice] = []
    try:
        btapi = ctypes.WinDLL("BluetoothAPIs.dll")
        btapi.BluetoothFindFirstDevice.argtypes = [
            ctypes.POINTER(_BLUETOOTH_DEVICE_SEARCH_PARAMS),
            ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
        ]
        btapi.BluetoothFindFirstDevice.restype = wt.HANDLE
        btapi.BluetoothFindNextDevice.argtypes = [wt.HANDLE, ctypes.POINTER(_BLUETOOTH_DEVICE_INFO)]
        btapi.BluetoothFindNextDevice.restype = wt.BOOL
        btapi.BluetoothFindDeviceClose.argtypes = [wt.HANDLE]
        btapi.BluetoothFindDeviceClose.restype = wt.BOOL
        btapi.BluetoothEnumerateInstalledServices.argtypes = [
            wt.HANDLE,
            ctypes.POINTER(_BLUETOOTH_DEVICE_INFO),
            ctypes.POINTER(wt.DWORD),
            ctypes.POINTER(_GUID),
        ]
        btapi.BluetoothEnumerateInstalledServices.restype = wt.DWORD

        search = _BLUETOOTH_DEVICE_SEARCH_PARAMS()
        search.dwSize = ctypes.sizeof(_BLUETOOTH_DEVICE_SEARCH_PARAMS)
        search.fReturnAuthenticated = True
        search.fReturnRemembered = True
        search.fReturnUnknown = False
        search.fReturnConnected = True
        search.fIssueInquiry = False
        search.cTimeoutMultiplier = 0
        search.hRadio = None

        info = _BLUETOOTH_DEVICE_INFO()
        info.dwSize = ctypes.sizeof(_BLUETOOTH_DEVICE_INFO)

        h_find = btapi.BluetoothFindFirstDevice(ctypes.byref(search), ctypes.byref(info))
        if not h_find:
            return devices

        try:
            while True:
                addr = bth_addr_to_mac_str(info.Address)
                name = info.szName or addr
                uuids: List[str] = []
                # Query installed SDP service GUIDs (up to 32)
                max_svcs = wt.DWORD(32)
                guid_arr = (_GUID * 32)()
                res = btapi.BluetoothEnumerateInstalledServices(
                    None, ctypes.byref(info), ctypes.byref(max_svcs), guid_arr
                )
                if res == 0:
                    for i in range(max_svcs.value):
                        uuids.append(guid_arr[i].to_uuid_str())

                matched = model_db.match_by_name(name) if model_db is not None else None
                is_vivo = (
                    any(is_vivo_sdp_uuid(u) for u in uuids)
                    or is_vivo_device_name(name)
                    or matched is not None
                )
                devices.append(
                    DiscoveredDevice(
                        address=addr,
                        name=name,
                        connected=bool(info.fConnected),
                        remembered=bool(info.fRemembered),
                        authenticated=bool(info.fAuthenticated),
                        class_of_device=int(info.ulClassofDevice),
                        service_uuids=uuids,
                        is_vivo_tws=is_vivo,
                        matched_model_id=matched.model if matched else None,
                        matched_model_name=matched.name if matched else None,
                    )
                )
                info = _BLUETOOTH_DEVICE_INFO()
                info.dwSize = ctypes.sizeof(_BLUETOOTH_DEVICE_INFO)
                if not btapi.BluetoothFindNextDevice(h_find, ctypes.byref(info)):
                    break
        finally:
            btapi.BluetoothFindDeviceClose(h_find)
    except Exception as exc:
        logger.warning("Bluetooth device discovery failed: %s", exc)

    # Sort vivo/iQOO connected devices first
    devices.sort(key=lambda d: (not d.is_vivo_tws, not d.connected, d.name.lower()))
    return devices


# =====================================================================
# Abstract Transport Interface
# =====================================================================

class TwsTransport(ABC):
    """Bidirectional byte stream transport for GAIA packets."""

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @property
    @abstractmethod
    def address(self) -> str:
        ...

    @property
    def active_uuid(self) -> str:
        return ""

    @abstractmethod
    def connect(self) -> None:
        ...

    @abstractmethod
    def close(self) -> None:
        ...

    @abstractmethod
    def send(self, data: bytes) -> None:
        ...

    @abstractmethod
    def recv(self, max_bytes: int = 1024, timeout: float = 0.5) -> bytes:
        """Return received bytes, b'' on timeout, or raise ConnectionError on EOF/error."""
        ...


# =====================================================================
# Native Windows Winsock2 AF_BTH RFCOMM Transport
# =====================================================================

class WindowsRfcommTransport(TwsTransport):
    """Native Windows Bluetooth Classic RFCOMM transport via Ws2_32.dll.

    Attempts vivo's exact RFCOMM Service UUID priority:
      1. GAIA_MAIN_NEO (00000837-d102-11e1-9b23-00025b00a5a5)
      2. SPP           (00001101-0000-1000-8000-00805f9b34fb)
      3. GAIA_LEGACY   (00001107-d102-11e1-9b23-00025b00a5a5)
    Or an explicit RFCOMM channel (1..30) if specified.
    """

    def __init__(
        self,
        bt_address: str,
        preferred_uuid: Optional[str] = None,
        explicit_channel: Optional[int] = None,
        connect_timeout: float = 6.0,
    ) -> None:
        self._address = bt_address.upper()
        self._preferred_uuid = preferred_uuid
        self._explicit_channel = explicit_channel
        self._connect_timeout = connect_timeout
        self._sock: Optional[int] = None
        self._py_sock: Optional[socket.socket] = None
        self._active_uuid: str = ""
        self._ws2 = None
        self._wsa_started = False
        self._lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._sock is not None or self._py_sock is not None

    @property
    def address(self) -> str:
        return self._address

    @property
    def active_uuid(self) -> str:
        return self._active_uuid

    def _init_winsock(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WindowsRfcommTransport requires Windows")
        ws2 = ctypes.WinDLL("Ws2_32.dll")
        ws2.WSAStartup.argtypes = [wt.WORD, ctypes.POINTER(_WSADATA)]
        ws2.WSAStartup.restype = ctypes.c_int
        ws2.socket.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        ws2.socket.restype = ctypes.c_size_t
        ws2.connect.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int]
        ws2.connect.restype = ctypes.c_int
        ws2.send.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        ws2.send.restype = ctypes.c_int
        ws2.recv.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        ws2.recv.restype = ctypes.c_int
        ws2.setsockopt.argtypes = [ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        ws2.setsockopt.restype = ctypes.c_int
        ws2.closesocket.argtypes = [ctypes.c_size_t]
        ws2.closesocket.restype = ctypes.c_int
        ws2.WSAGetLastError.argtypes = []
        ws2.WSAGetLastError.restype = ctypes.c_int

        wsa = _WSADATA()
        err = ws2.WSAStartup(0x0202, ctypes.byref(wsa))
        if err != 0:
            raise OSError(f"WSAStartup failed with code {err}")
        self._ws2 = ws2
        self._wsa_started = True

    def _try_connect_winsock(self, bt_addr: int, service_uuid: Optional[str], port: int) -> int:
        ws2 = self._ws2
        sock = ws2.socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM)
        if sock == INVALID_SOCKET:
            raise OSError(f"WSASocket(AF_BTH) failed: WSA error {ws2.WSAGetLastError()}")

        sa = _SOCKADDR_BTH()
        sa.addressFamily = AF_BTH
        sa.btAddr = bt_addr
        if service_uuid:
            sa.serviceClassId = _GUID.from_uuid_str(service_uuid)
        sa.port = port

        # Set send/recv timeouts
        to_ms = wt.DWORD(int(self._connect_timeout * 1000))
        ws2.setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, ctypes.byref(to_ms), ctypes.sizeof(to_ms))
        ws2.setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, ctypes.byref(to_ms), ctypes.sizeof(to_ms))

        rc = ws2.connect(sock, ctypes.byref(sa), ctypes.sizeof(sa))
        if rc == SOCKET_ERROR:
            wsa_err = ws2.WSAGetLastError()
            ws2.closesocket(sock)
            raise OSError(f"RFCOMM connect failed (WSA error {wsa_err})")
        return sock

    def connect(self) -> None:
        self.close()
        self._init_winsock()
        bt_addr = mac_str_to_bth_addr(self._address)
        errors: List[str] = []

        if self._explicit_channel is not None:
            try:
                self._sock = self._try_connect_winsock(bt_addr, None, self._explicit_channel)
                self._active_uuid = f"CHANNEL:{self._explicit_channel}"
                return
            except OSError as exc:
                raise ConnectionError(f"RFCOMM channel {self._explicit_channel} failed: {exc}") from exc

        candidates: List[Tuple[str, str]] = []
        if self._preferred_uuid:
            candidates.append(("PREFERRED", self._preferred_uuid))
        for label, u in RFCOMM_CONNECT_UUIDS:
            if not self._preferred_uuid or u.lower() != self._preferred_uuid.lower():
                candidates.append((label, u))

        for label, u in candidates:
            try:
                logger.info("Connecting RFCOMM %s via %s (%s)...", self._address, label, u)
                self._sock = self._try_connect_winsock(bt_addr, u, 0)
                self._active_uuid = f"{label} ({u})"
                logger.info("RFCOMM connected via %s", self._active_uuid)
                return
            except OSError as exc:
                msg = f"{label}: {exc}"
                logger.debug("RFCOMM attempt failed: %s", msg)
                errors.append(msg)

        # Fallback: direct channel 1 (matches LQ1/d reflection createRfcommSocket(1))
        try:
            logger.info("Falling back to RFCOMM channel 1 for %s...", self._address)
            self._sock = self._try_connect_winsock(bt_addr, None, 1)
            self._active_uuid = "FALLBACK_CHANNEL:1"
            return
        except OSError as exc:
            errors.append(f"CHANNEL_1: {exc}")

        raise ConnectionError(
            f"Unable to open RFCOMM link to {self._address}. "
            f"Make sure the earbuds are out of the case and connected to Windows audio. "
            f"Attempts: {'; '.join(errors)}"
        )

    def send(self, data: bytes) -> None:
        with self._lock:
            if self._sock is None or self._ws2 is None:
                raise ConnectionError("RFCOMM socket not connected")
            total = 0
            n = len(data)
            while total < n:
                chunk = data[total:]
                sent = self._ws2.send(self._sock, chunk, len(chunk), 0)
                if sent == SOCKET_ERROR or sent <= 0:
                    wsa_err = self._ws2.WSAGetLastError()
                    raise ConnectionError(f"RFCOMM send failed (WSA error {wsa_err})")
                total += sent

    def recv(self, max_bytes: int = 1024, timeout: float = 0.5) -> bytes:
        if self._sock is None or self._ws2 is None:
            raise ConnectionError("RFCOMM socket not connected")
        to_ms = wt.DWORD(max(50, int(timeout * 1000)))
        self._ws2.setsockopt(self._sock, SOL_SOCKET, SO_RCVTIMEO, ctypes.byref(to_ms), ctypes.sizeof(to_ms))
        buf = ctypes.create_string_buffer(max_bytes)
        n = self._ws2.recv(self._sock, buf, max_bytes, 0)
        if n > 0:
            return buf.raw[:n]
        if n == 0:
            raise ConnectionError("RFCOMM peer closed connection")
        wsa_err = self._ws2.WSAGetLastError()
        # WSAETIMEDOUT = 10060
        if wsa_err == 10060:
            return b""
        raise ConnectionError(f"RFCOMM recv failed (WSA error {wsa_err})")

    def close(self) -> None:
        with self._lock:
            if self._sock is not None and self._ws2 is not None:
                try:
                    self._ws2.closesocket(self._sock)
                except Exception:
                    pass
                self._sock = None
            if self._py_sock is not None:
                try:
                    self._py_sock.close()
                except Exception:
                    pass
                self._py_sock = None
            self._active_uuid = ""


# =====================================================================
# Faithful Protocol-Level Simulator Transport (for Demo & Automated Tests)
# =====================================================================

class MockTwsTransport(TwsTransport):
    """In-memory vivo TWS 4 Hi-Fi simulator speaking byte-exact GAIA V1/V2.

    Useful both for automated unit/integration testing and for letting users
    explore the full Windows UI & Protocol Inspector before pairing hardware.
    """

    def __init__(self, address: str = "AA:BB:CC:11:22:33", model_id: int = 128) -> None:
        self._address = address.upper()
        self._connected = False
        self._rx_queue: "queue.Queue[bytes]" = queue.Queue()
        self._parser = GaiaStreamParser()

        # Simulated earbud internal state
        self.model_id = model_id
        self.device_name = "vivo TWS 4 Hi-Fi"
        self.left_battery = 92
        self.right_battery = 88
        self.box_battery = 75
        self.charge_state = ChargeState.BOX_CHARGING
        self.ear_state = EarState.LEFT_IN_EAR | EarState.RIGHT_IN_EAR
        self.left_sw = 0x020A
        self.right_sw = 0x020A
        self.left_hw = 0x01
        self.right_hw = 0x01
        self.box_sw = 0x15
        self.box_hw = 0x01
        self.primary = 1
        self.peer_mac = "AA:BB:CC:11:22:34"
        self.serial_number = "VTW4HIFI2025001234"
        self.project = "DPD2337"
        self.platform = "QCC5181"
        self.noise_mode = int(NoiseMode.ANC)
        self.anc_depth = int(AncDepth.DEEP)
        self.trans_effect = int(TransparentEffect.STANDARD)
        self.audio_effect = int(AudioEffect.STANDARD)
        self.spatial_switch = int(SpatialAudioMode.FIXED)
        self.spatial_mode = 0
        self.wear_monitor = 1
        self.auto_play = 1
        self.low_latency = 0
        self.wind_noise = 1
        self.hearing_protection = 0
        self.hearing_notice = 0
        self.quick_voice = 0
        self.hq_codec = int(HqCodec.APTX_LOSSLESS)
        self.hq_current_codec = int(HqCodec.LDAC)
        self.hq_codec_config = 0x0E  # AAC (0x02) | LDAC (0x04) | aptX Adaptive/Lossless (0x08)
        self.volume_slide = int(VolumeSlideMode.BOTH)
        self.double_left = int(DoubleClickAction.PLAY_PAUSE)
        self.double_right = int(DoubleClickAction.NEXT_TRACK)
        self.long_left = int(LongPressAction.ANC_OFF_TRANS)
        self.long_right = int(LongPressAction.ANC_OFF_TRANS)
        self.triple_left = int(TriplePressAction.PREV_TRACK)
        self.triple_right = int(TriplePressAction.NEXT_TRACK)
        self.quick_touch_type = 1
        self.quick_touch_mask = int(QuickTouchFlag.PLAY_PAUSE | QuickTouchFlag.ANSWER_HANGUP)
        self.ringing = False
        self.fit_status = 0
        self.dual_enabled = True
        self.dual_devices: List[DualDevice] = [
            DualDevice(mac="10:20:30:40:50:60", cod=0x00010C, connected=True, name="Windows PC", is_host=True),
            DualDevice(mac="D4:61:9D:AA:BB:CC", cod=0x5A020C, connected=True, name="vivo X200 Pro"),
            DualDevice(mac="88:C6:26:11:22:33", cod=0x28010C, connected=False, name="iPad Pro"),
        ]

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def address(self) -> str:
        return self._address

    @property
    def active_uuid(self) -> str:
        return f"SIMULATOR ({UUID_GAIA_MAIN_NEO})"

    def connect(self) -> None:
        self._connected = True
        self._parser.reset()

    def close(self) -> None:
        self._connected = False
        self._rx_queue.put(b"")

    def inject_unsolicited(self, packet: GaiaPacket) -> None:
        """Push an unsolicited notification/status packet from the simulated earbuds."""
        self._rx_queue.put(packet.to_bytes())

    def send(self, data: bytes) -> None:
        if not self._connected:
            raise ConnectionError("Mock transport not connected")
        for pkt in self._parser.feed(data):
            resp = self._handle_packet(pkt)
            if resp is not None:
                self._rx_queue.put(resp.to_bytes())

    def recv(self, max_bytes: int = 1024, timeout: float = 0.5) -> bytes:
        if not self._connected:
            raise ConnectionError("Mock transport closed")
        try:
            chunk = self._rx_queue.get(timeout=timeout)
            if not self._connected:
                raise ConnectionError("Mock transport closed")
            return chunk
        except queue.Empty:
            return b""

    def _handle_packet(self, pkt: GaiaPacket) -> Optional[GaiaPacket]:
        if pkt.vendor_id == VENDOR_QUALCOMM and pkt.opcode == CMD_GET_API_VERSION:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0x01, 0x02, 0x00]))

        if pkt.vendor_id != VENDOR_VIVO:
            return pkt.make_ack(GaiaAckStatus.COMMAND_NOT_SUPPORTED)

        op = pkt.opcode
        p = pkt.payload

        if op == VivoCommand.GET_BATTERY:
            data = bytes([
                self.left_battery & 0xFF,
                self.right_battery & 0xFF,
                self.box_battery & 0xFF,
                int(self.charge_state) & 0xFF,
            ])
            return pkt.make_ack(GaiaAckStatus.SUCCESS, data)

        if op == VivoCommand.GET_VERSION:
            data = bytes([
                (self.left_sw >> 8) & 0xFF, self.left_sw & 0xFF, self.left_hw,
                (self.right_sw >> 8) & 0xFF, self.right_sw & 0xFF, self.right_hw,
                self.model_id & 0xFF,
                self.box_sw & 0xFF, self.box_hw & 0xFF,
                self.primary & 0xFF,
            ])
            return pkt.make_ack(GaiaAckStatus.SUCCESS, data)

        if op == VivoCommand.GET_EAR_STATE:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([int(self.ear_state)]))

        if op == VivoCommand.GET_PEER_MAC:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, parse_mac(self.peer_mac))

        if op == VivoCommand.GET_SERIAL_NUMBER:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, self.serial_number.encode("ascii")[:18].ljust(18, b"\x00"))

        if op == VivoCommand.GET_PLATFORM_PROJECT:
            proj = self.project.encode("utf-8")
            plat = self.platform.encode("utf-8")
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([len(proj)]) + proj + bytes([len(plat)]) + plat)

        if op == VivoCommand.GET_SUPPORT_FEATURES_V1:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0xFF, 0xFF]))

        if op == VivoCommand.GET_SUPPORT_FEATURES_V2:
            pairs = [
                (FeatureId.NOISE_REDUCTION, 3),
                (FeatureId.AUDIO_EFFECT, 4),
                (FeatureId.TOUCH_OPERATION, 2),
                (FeatureId.FIND_EARPHONE, 2),
                (FeatureId.SPATIAL_AUDIO, 2),
                (FeatureId.DUAL_CONNECTION, 1),
                (FeatureId.HEARING_PROTECTION, 2),
                (FeatureId.QUICK_TOUCH_OR_ANTI_WIND, 1),
                (FeatureId.SUPER_AUDIO, 1),
            ]
            data = bytes(b for fid, ver in pairs for b in (int(fid), ver))
            return pkt.make_ack(GaiaAckStatus.SUCCESS, data)

        if op == VivoCommand.GET_CALL_NOISE_REDUCTION:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([1]))

        if op == VivoCommand.GET_NOISE_CONTROL:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.noise_mode, self.anc_depth, self.trans_effect]))

        if op == VivoCommand.SET_NOISE_CONTROL:
            if len(p) >= 2:
                self.noise_mode = p[0]
                self.anc_depth = p[1]
            if len(p) >= 3:
                self.trans_effect = p[2]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.noise_mode, self.anc_depth, self.trans_effect]))

        if op == VivoCommand.GET_AUDIO_EFFECT:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.audio_effect]))

        if op == VivoCommand.SET_AUDIO_EFFECT and p:
            self.audio_effect = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.audio_effect]))

        if op == VivoCommand.GET_SPATIAL_AUDIO:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.spatial_switch, self.spatial_mode]))

        if op == VivoCommand.SET_SPATIAL_AUDIO and p:
            self.spatial_switch = p[0]
            if len(p) >= 2:
                self.spatial_mode = p[1]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.spatial_switch, self.spatial_mode]))

        if op == VivoCommand.GET_WEAR_MONITOR:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.wear_monitor]))

        if op == VivoCommand.SET_WEAR_MONITOR and p:
            self.wear_monitor = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.wear_monitor]))

        if op == VivoCommand.GET_AUTO_PLAY:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.auto_play]))

        if op == VivoCommand.SET_AUTO_PLAY and p:
            self.auto_play = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.auto_play]))

        if op == VivoCommand.GET_LOW_LATENCY_GAMING:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.low_latency]))

        if op == VivoCommand.SET_LOW_LATENCY_GAMING and p:
            self.low_latency = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.low_latency]))

        if op == VivoCommand.GET_WIND_NOISE_REDUCTION:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.wind_noise]))

        if op == VivoCommand.SET_WIND_NOISE_REDUCTION and p:
            self.wind_noise = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.wind_noise]))

        if op == VivoCommand.GET_HEARING_PROTECTION:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hearing_protection]))

        if op == VivoCommand.SET_HEARING_PROTECTION and p:
            self.hearing_protection = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hearing_protection]))

        if op == VivoCommand.GET_HQ_CODEC_CONFIG:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hq_codec_config]))

        if op == VivoCommand.GET_HQ_CODEC_CURRENT:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hq_current_codec]))

        if op == VivoCommand.GET_HQ_CODEC:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hq_codec]))

        if op == VivoCommand.SET_HQ_CODEC and p:
            self.hq_codec = p[0]
            self.hq_current_codec = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.hq_codec]))

        if op == VivoCommand.GET_VOLUME_SLIDE:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.volume_slide]))

        if op == VivoCommand.SET_VOLUME_SLIDE and p:
            self.volume_slide = p[0]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.volume_slide]))

        if op == VivoCommand.GET_DOUBLE_CLICK:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.double_left, self.double_right | 0x10]))

        if op == VivoCommand.SET_DOUBLE_CLICK and p:
            v = p[0]
            if v & 0x10:
                self.double_right = v & 0x0F
            else:
                self.double_left = v & 0x0F
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.double_left, self.double_right | 0x10]))

        if op == VivoCommand.GET_PRESS_GESTURE and p:
            if p[0] == 0x05:
                return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0x05, self.long_left, self.long_right]))
            if p[0] == 0x06:
                return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0x06, self.triple_left, self.triple_right]))
            return pkt.make_ack(GaiaAckStatus.INVALID_PARAMETER)

        if op == VivoCommand.SET_PRESS_GESTURE and len(p) >= 3:
            if p[0] == 0x05:
                self.long_left, self.long_right = p[1], p[2]
                return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0x05, self.long_left, self.long_right]))
            if p[0] == 0x06:
                self.triple_left, self.triple_right = p[1], p[2]
                return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([0x06, self.triple_left, self.triple_right]))
            return pkt.make_ack(GaiaAckStatus.INVALID_PARAMETER)

        if op == VivoCommand.GET_QUICK_TOUCH_BUTTON:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.quick_touch_type, self.quick_touch_mask]))

        if op == VivoCommand.SET_QUICK_TOUCH_BUTTON and len(p) >= 2:
            self.quick_touch_type, self.quick_touch_mask = p[0], p[1]
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.quick_touch_type, self.quick_touch_mask]))

        if op in (VivoCommand.SET_AUDIO_PLAY_STATE, VivoCommand.SET_AUDIO_PLAY_LEGACY) and p:
            self.ringing = p[0] != 0
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([1 if self.ringing else 0]))

        if op == VivoCommand.SET_DEVICE_NAME and p:
            self.device_name = p.decode("utf-8", errors="replace")
            return pkt.make_ack(GaiaAckStatus.SUCCESS)

        if op == VivoCommand.GET_FIT_TEST:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.fit_status, 0, 0]))

        if op == VivoCommand.SET_FIT_TEST and p:
            self.fit_status = 2 if p[0] else 0  # immediately report good seal (0=good, 0=good)
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([self.fit_status, 0, 0]))

        if op == VivoCommand.GET_DUAL_CONNECTION_ENABLE:
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes([1 if self.dual_enabled else 0]))

        if op == VivoCommand.SET_DUAL_CONNECTION_ENABLE and len(p) >= 7:
            self.dual_enabled = p[6] == 1
            return pkt.make_ack(GaiaAckStatus.SUCCESS, p[:6] + bytes([1 if self.dual_enabled else 0]))

        if op == VivoCommand.GET_DUAL_ALL_DEVICES:
            buf = bytearray([len(self.dual_devices)])
            for d in self.dual_devices:
                buf.extend(parse_mac(d.mac))
                buf.extend([(d.cod >> 16) & 0xFF, (d.cod >> 8) & 0xFF, d.cod & 0xFF])
                buf.append(1 if d.connected else 0)
                nb = d.name.encode("utf-8")
                buf.append(len(nb))
                buf.extend(nb)
            return pkt.make_ack(GaiaAckStatus.SUCCESS, bytes(buf))

        if op == VivoCommand.SET_DUAL_DEVICES_STATE and len(p) >= 7:
            # Update simulated device connection state from N*7 bytes
            for off in range(0, len(p) - 6, 7):
                mac = format_mac(p[off : off + 6])
                want = p[off + 6] == 1
                for d in self.dual_devices:
                    if d.mac.upper() == mac.upper():
                        d.connected = want
            return pkt.make_ack(GaiaAckStatus.SUCCESS)

        return pkt.make_ack(GaiaAckStatus.SUCCESS)
