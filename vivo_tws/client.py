"""High-level thread-safe vivo TWS GAIA client with handshake, sync, and live event hooks."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from .audio_info import build_audio_codec_summary, query_windows_a2dp_endpoints
from .commands import (
    AncDepth,
    ApiVersionInfo,
    AudioEffect,
    ChargeState,
    DoubleClickAction,
    DualDevice,
    EarState,
    FitTestState,
    HqCodec,
    LongPressAction,
    NoiseMode,
    QuickTouchFlag,
    SpatialAudioMode,
    TransparentEffect,
    TriplePressAction,
    VersionInfo,
    VivoCommand,
    VolumeSlideMode,
    build_find_earbuds,
    build_get_api_version,
    build_get_press_gesture,
    build_rename_device,
    build_set_double_click,
    build_set_dual_connection_enable,
    build_set_dual_devices_state,
    build_set_fit_test,
    build_set_noise_control,
    build_set_press_gesture,
    build_set_quick_touch,
    build_set_spatial_audio,
    build_sync_datetime,
    build_vivo_get,
    build_vivo_set_u8,
    command_name,
    parse_api_version,
    parse_battery,
    parse_double_click,
    parse_dual_connect_result,
    parse_dual_devices,
    parse_ear_state,
    parse_features_v2,
    parse_fit_test,
    parse_noise_control,
    parse_peer_mac,
    parse_platform_project,
    parse_press_gesture,
    parse_serial_number,
    parse_version,
)
from .gaia import (
    CMD_EVENT_NOTIFICATION,
    GaiaAckStatus,
    GaiaPacket,
    GaiaStreamParser,
    VENDOR_QUALCOMM,
    VENDOR_VIVO,
)
from .models import ModelDatabase, TwsModelConfig
from .transport import (
    MockTwsTransport,
    TwsTransport,
    WindowsRfcommTransport,
    get_local_bluetooth_mac,
)

logger = logging.getLogger(__name__)


@dataclass
class PacketLogEntry:
    timestamp: float
    direction: str  # "TX" or "RX"
    vendor_id: int
    command_id: int
    opcode: int
    name: str
    is_ack: bool
    ack_status: Optional[str]
    payload_hex: str
    frame_hex: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EarbudState:
    """Complete live state snapshot of the connected vivo/iQOO TWS earbuds."""

    connected: bool = False
    simulator: bool = False
    address: str = ""
    device_name: str = ""
    active_uuid: str = ""
    local_host_mac: str = ""

    # Handshake & Identity
    api_version: Optional[str] = None
    model_id: int = -1
    model_name: str = "vivo TWS"
    project: str = ""
    platform: str = ""
    serial_number: str = ""
    peer_mac: str = ""
    left_sw: str = "--"
    right_sw: str = "--"
    box_sw: str = "--"
    left_hw: int = -1
    right_hw: int = -1
    box_hw: int = -1
    primary_ear: int = 0
    features_v2: Dict[int, int] = field(default_factory=dict)
    call_noise_reduction_supported: bool = False

    # Battery & Wear
    left_battery: int = -1
    right_battery: int = -1
    box_battery: int = -1
    charge_state: int = 0
    ear_state: int = 0

    # Noise Control
    noise_mode: int = int(NoiseMode.OFF)
    anc_depth: int = int(AncDepth.DEEP)
    transparent_effect: int = int(TransparentEffect.STANDARD)
    noise_wear_both_warning: bool = False
    wind_noise_reduction: bool = False

    # Audio & Gaming
    audio_effect: int = int(AudioEffect.STANDARD)
    spatial_audio_switch: int = int(SpatialAudioMode.OFF)
    spatial_audio_mode: int = 0
    low_latency_gaming: bool = False
    hq_codec: int = int(HqCodec.CLOSE)
    hq_current_codec: int = -1
    hq_codec_config: int = 0

    # Touch & Gestures
    double_click_left: int = int(DoubleClickAction.PLAY_PAUSE)
    double_click_right: int = int(DoubleClickAction.NEXT_TRACK)
    long_press_left: int = int(LongPressAction.ANC_OFF_TRANS)
    long_press_right: int = int(LongPressAction.ANC_OFF_TRANS)
    triple_press_left: int = int(TriplePressAction.PREV_TRACK)
    triple_press_right: int = int(TriplePressAction.NEXT_TRACK)
    volume_slide: int = int(VolumeSlideMode.NONE)
    quick_touch_type: int = 1
    quick_touch_mask: int = 0

    # Smart Features
    wear_monitor: bool = True
    auto_play: bool = False
    hearing_protection: bool = False
    quick_voice: bool = False
    ringing: bool = False
    fit_test_status: int = 0
    fit_test_left: int = -1
    fit_test_right: int = -1

    # Dual Connection (Multipoint)
    dual_connection_enabled: bool = False
    dual_devices: List[Dict[str, Any]] = field(default_factory=list)

    last_updated: float = 0.0

    def to_dict(self, model_cfg: Optional[TwsModelConfig] = None) -> Dict[str, Any]:
        d = asdict(self)
        cs = ChargeState(self.charge_state & 0x07)
        es = EarState(self.ear_state & 0x0F)
        d["left_charging"] = bool(cs & ChargeState.LEFT_CHARGING)
        d["right_charging"] = bool(cs & ChargeState.RIGHT_CHARGING)
        d["box_charging"] = bool(cs & ChargeState.BOX_CHARGING)
        d["left_in_case"] = bool(es & EarState.LEFT_IN_CASE)
        d["right_in_case"] = bool(es & EarState.RIGHT_IN_CASE)
        d["left_in_ear"] = bool(es & EarState.LEFT_IN_EAR)
        d["right_in_ear"] = bool(es & EarState.RIGHT_IN_EAR)
        d["model_config"] = model_cfg.to_dict() if model_cfg else None
        win_ep = None
        if self.address and not self.simulator:
            win_ep = query_windows_a2dp_endpoints(include_inactive=True).get(self.address.upper())
        d["audio_codec"] = build_audio_codec_summary(
            mac=self.address,
            earbud_current_codec=self.hq_current_codec,
            earbud_codec_config=self.hq_codec_config,
            windows_endpoint=win_ep,
        )
        return d


class _PendingRequest:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: Optional[GaiaPacket] = None


class VivoTwsClient:
    """High-level GAIA client managing RFCOMM connection, handshake, commands, and state."""

    def __init__(self, model_db: Optional[ModelDatabase] = None) -> None:
        self.model_db = model_db or ModelDatabase()
        self.state = EarbudState()
        self._transport: Optional[TwsTransport] = None
        self._rx_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._parser = GaiaStreamParser()
        self._pending_lock = threading.Lock()
        self._pending: Dict[Tuple[int, int], _PendingRequest] = {}
        self._send_lock = threading.Lock()
        self._packet_log: Deque[PacketLogEntry] = deque(maxlen=250)
        self._state_listeners: List[Callable[[Dict[str, Any]], None]] = []
        self._packet_listeners: List[Callable[[PacketLogEntry], None]] = []

    @property
    def is_connected(self) -> bool:
        return self._transport is not None and self._transport.is_connected

    def current_model_config(self) -> Optional[TwsModelConfig]:
        if self.state.model_id >= 0:
            cfg = self.model_db.get_by_id(self.state.model_id)
            if cfg:
                return cfg
        if self.state.device_name:
            return self.model_db.match_by_name(self.state.device_name)
        return None

    def get_state_dict(self) -> Dict[str, Any]:
        return self.state.to_dict(self.current_model_config())

    def get_packet_log(self) -> List[dict]:
        return [e.to_dict() for e in self._packet_log]

    def clear_packet_log(self) -> None:
        self._packet_log.clear()

    def add_state_listener(self, cb: Callable[[Dict[str, Any]], None]) -> None:
        self._state_listeners.append(cb)

    def remove_state_listener(self, cb: Callable[[Dict[str, Any]], None]) -> None:
        if cb in self._state_listeners:
            self._state_listeners.remove(cb)

    def add_packet_listener(self, cb: Callable[[PacketLogEntry], None]) -> None:
        self._packet_listeners.append(cb)

    def remove_packet_listener(self, cb: Callable[[PacketLogEntry], None]) -> None:
        if cb in self._packet_listeners:
            self._packet_listeners.remove(cb)

    def _emit_state(self) -> None:
        self.state.last_updated = time.time()
        snap = self.get_state_dict()
        for cb in list(self._state_listeners):
            try:
                cb(snap)
            except Exception as exc:
                logger.debug("State listener error: %s", exc)

    def _log_packet(self, direction: str, pkt: GaiaPacket) -> None:
        entry = PacketLogEntry(
            timestamp=time.time(),
            direction=direction,
            vendor_id=pkt.vendor_id,
            command_id=pkt.command_id,
            opcode=pkt.opcode,
            name=command_name(pkt.vendor_id, pkt.opcode),
            is_ack=pkt.is_ack,
            ack_status=pkt.ack_status.name if pkt.ack_status is not None else None,
            payload_hex=pkt.payload.hex(" ").upper(),
            frame_hex=pkt.hex_str(),
        )
        self._packet_log.append(entry)
        for cb in list(self._packet_listeners):
            try:
                cb(entry)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Connection Lifecycle
    # ------------------------------------------------------------------

    def connect(
        self,
        address: str,
        device_name: str = "",
        preferred_uuid: Optional[str] = None,
        explicit_channel: Optional[int] = None,
        simulator: bool = False,
        simulator_model_id: int = 128,
        auto_sync: bool = True,
    ) -> Dict[str, Any]:
        """Connect to physical vivo/iQOO earbuds (or simulator) and run GAIA handshake."""
        self.disconnect()

        if simulator:
            transport: TwsTransport = MockTwsTransport(address=address or "AA:BB:CC:11:22:33", model_id=simulator_model_id)
            if device_name:
                transport.device_name = device_name
        else:
            transport = WindowsRfcommTransport(
                bt_address=address,
                preferred_uuid=preferred_uuid,
                explicit_channel=explicit_channel,
            )

        transport.connect()
        self._transport = transport
        self._parser.reset()
        self._stop_event.clear()

        host_mac = "10:20:30:40:50:60" if simulator else (get_local_bluetooth_mac() or "00:00:00:00:00:00")
        self.state = EarbudState(
            connected=True,
            simulator=simulator,
            address=transport.address,
            device_name=device_name or (transport.device_name if isinstance(transport, MockTwsTransport) else transport.address),
            active_uuid=transport.active_uuid,
            local_host_mac=host_mac,
        )

        self._rx_thread = threading.Thread(target=self._rx_loop, name="vivo-tws-rx", daemon=True)
        self._rx_thread.start()

        # Exact APK handshake: Qualcomm 0x000A / 0x0300 GET_API_VERSION (from Ld2/b;)
        api_ack = self.send_command(build_get_api_version(), timeout=2.5)
        if api_ack and api_ack.ack_status == GaiaAckStatus.SUCCESS:
            info = parse_api_version(api_ack.ack_data)
            if info:
                self.state.api_version = f"proto={info.protocol_version} API={info.api_major}.{info.api_minor}"

        if auto_sync:
            self.refresh_all()
        else:
            self._emit_state()
        return self.get_state_dict()

    def connect_with_transport(self, transport: TwsTransport, auto_sync: bool = True) -> Dict[str, Any]:
        """Connect using a caller-provided TwsTransport instance (useful for testing)."""
        self.disconnect()
        transport.connect()
        self._transport = transport
        self._parser.reset()
        self._stop_event.clear()
        self.state = EarbudState(
            connected=True,
            simulator=isinstance(transport, MockTwsTransport),
            address=transport.address,
            device_name=getattr(transport, "device_name", transport.address),
            active_uuid=transport.active_uuid,
            local_host_mac="10:20:30:40:50:60",
        )
        self._rx_thread = threading.Thread(target=self._rx_loop, name="vivo-tws-rx", daemon=True)
        self._rx_thread.start()
        api_ack = self.send_command(build_get_api_version(), timeout=2.0)
        if api_ack and api_ack.ack_status == GaiaAckStatus.SUCCESS:
            info = parse_api_version(api_ack.ack_data)
            if info:
                self.state.api_version = f"proto={info.protocol_version} API={info.api_major}.{info.api_minor}"
        if auto_sync:
            self.refresh_all()
        else:
            self._emit_state()
        return self.get_state_dict()

    def disconnect(self) -> None:
        self._stop_event.set()
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:
                pass
            self._transport = None
        if self._rx_thread is not None and self._rx_thread.is_alive():
            if threading.current_thread() is not self._rx_thread:
                self._rx_thread.join(timeout=1.5)
        self._rx_thread = None
        with self._pending_lock:
            for req in self._pending.values():
                req.event.set()
            self._pending.clear()
        if self.state.connected:
            self.state.connected = False
            self._emit_state()

    # ------------------------------------------------------------------
    # Low-Level TX / RX Engine
    # ------------------------------------------------------------------

    def send_command(self, packet: GaiaPacket, timeout: float = 2.0) -> Optional[GaiaPacket]:
        """Send a GAIA command packet and wait for its matching ACK."""
        if not self.is_connected or self._transport is None:
            raise ConnectionError("Not connected to earbuds")

        key = (packet.vendor_id, packet.opcode)
        req = _PendingRequest()

        with self._send_lock:
            with self._pending_lock:
                self._pending[key] = req
            try:
                self._log_packet("TX", packet)
                self._transport.send(packet.to_bytes())
            except Exception:
                with self._pending_lock:
                    self._pending.pop(key, None)
                raise

        req.event.wait(timeout=timeout)
        with self._pending_lock:
            self._pending.pop(key, None)
        return req.response

    def send_raw(self, vendor_id: int, command_id: int, payload: bytes = b"", use_checksum: bool = False, timeout: float = 2.0) -> Optional[GaiaPacket]:
        pkt = GaiaPacket(vendor_id=vendor_id, command_id=command_id, payload=payload, use_checksum=use_checksum)
        return self.send_command(pkt, timeout=timeout)

    def _rx_loop(self) -> None:
        while not self._stop_event.is_set() and self._transport is not None:
            try:
                chunk = self._transport.recv(1024, timeout=0.35)
                if not chunk:
                    continue
                for pkt in self._parser.feed(chunk):
                    self._handle_incoming_packet(pkt)
            except ConnectionError as exc:
                if not self._stop_event.is_set():
                    logger.info("RFCOMM disconnected: %s", exc)
                    self.state.connected = False
                    self._emit_state()
                break
            except Exception as exc:
                if not self._stop_event.is_set():
                    logger.warning("RX loop error: %s", exc)
                break

    def _handle_incoming_packet(self, pkt: GaiaPacket) -> None:
        self._log_packet("RX", pkt)

        # Update cached state regardless of whether this was solicited ACK or unsolicited push
        if pkt.vendor_id == VENDOR_VIVO:
            if not pkt.is_ack or pkt.ack_status == GaiaAckStatus.SUCCESS:
                data = pkt.ack_data if pkt.is_ack else pkt.payload
                changed = self._apply_vivo_data(pkt.opcode, data)
                if changed:
                    self._emit_state()
        elif pkt.is_notification and pkt.opcode == CMD_EVENT_NOTIFICATION:
            logger.debug("GAIA notification event=0x%02X payload=%s", pkt.notification_event_id or 0, pkt.payload.hex())

        # Wake waiting caller if this is an ACK
        if pkt.is_ack:
            key = (pkt.vendor_id, pkt.opcode)
            with self._pending_lock:
                req = self._pending.get(key)
                if req is not None:
                    req.response = pkt
                    req.event.set()

    def _apply_vivo_data(self, opcode: int, data: bytes) -> bool:
        """Apply decoded 0x001B payload bytes onto self.state. Returns True if handled."""
        st = self.state

        if opcode == VivoCommand.GET_BATTERY:
            bat = parse_battery(data)
            if bat:
                st.left_battery = bat.left
                st.right_battery = bat.right
                st.box_battery = bat.box
                st.charge_state = int(bat.charge_state)
                return True

        elif opcode == VivoCommand.GET_VERSION:
            ver = parse_version(data)
            if ver:
                st.left_sw = VersionInfo.format_sw(ver.left_sw)
                st.right_sw = VersionInfo.format_sw(ver.right_sw)
                st.box_sw = f"v{ver.box_sw}" if ver.box_sw not in (0xFF, 0) else "--"
                st.left_hw = ver.left_hw
                st.right_hw = ver.right_hw
                st.box_hw = ver.box_hw
                st.model_id = ver.model_id
                st.primary_ear = ver.primary
                cfg = self.model_db.get_by_id(ver.model_id)
                if cfg:
                    st.model_name = cfg.name
                return True

        elif opcode == VivoCommand.GET_EAR_STATE:
            es = parse_ear_state(data)
            if es is not None:
                st.ear_state = int(es)
                return True

        elif opcode == VivoCommand.GET_PEER_MAC:
            pm = parse_peer_mac(data)
            if pm:
                st.peer_mac = pm
                return True

        elif opcode == VivoCommand.GET_SERIAL_NUMBER:
            sn = parse_serial_number(data)
            if sn is not None:
                st.serial_number = sn
                return True

        elif opcode == VivoCommand.GET_PLATFORM_PROJECT:
            pp = parse_platform_project(data)
            if pp:
                st.project, st.platform = pp
                return True

        elif opcode == VivoCommand.GET_SUPPORT_FEATURES_V2:
            st.features_v2 = parse_features_v2(data)
            return True

        elif opcode == VivoCommand.GET_CALL_NOISE_REDUCTION and data:
            st.call_noise_reduction_supported = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_NOISE_CONTROL, VivoCommand.SET_NOISE_CONTROL):
            nc = parse_noise_control(data)
            if nc:
                if nc.error_wear_both:
                    st.noise_wear_both_warning = True
                else:
                    st.noise_wear_both_warning = False
                    st.noise_mode = nc.mode
                    st.anc_depth = nc.depth
                    if len(data) >= 3:
                        st.transparent_effect = nc.transparent_effect
                return True

        elif opcode in (VivoCommand.GET_ANC_MODE_LEGACY, VivoCommand.SET_ANC_MODE_LEGACY) and data:
            st.noise_mode = data[0]
            return True

        elif opcode in (VivoCommand.GET_AUDIO_EFFECT, VivoCommand.SET_AUDIO_EFFECT) and data:
            st.audio_effect = data[0]
            return True

        elif opcode in (VivoCommand.GET_SPATIAL_AUDIO, VivoCommand.SET_SPATIAL_AUDIO) and data:
            st.spatial_audio_switch = data[0]
            if len(data) >= 2:
                st.spatial_audio_mode = data[1]
            return True

        elif opcode in (VivoCommand.GET_WEAR_MONITOR, VivoCommand.SET_WEAR_MONITOR) and data:
            st.wear_monitor = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_AUTO_PLAY, VivoCommand.SET_AUTO_PLAY) and data:
            st.auto_play = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_LOW_LATENCY_GAMING, VivoCommand.SET_LOW_LATENCY_GAMING) and data:
            st.low_latency_gaming = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_WIND_NOISE_REDUCTION, VivoCommand.SET_WIND_NOISE_REDUCTION) and data:
            st.wind_noise_reduction = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_HEARING_PROTECTION, VivoCommand.SET_HEARING_PROTECTION) and data:
            st.hearing_protection = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_QUICK_VOICE, VivoCommand.SET_QUICK_VOICE) and data:
            st.quick_voice = data[0] != 0
            return True

        elif opcode == VivoCommand.GET_HQ_CODEC_CONFIG and data:
            st.hq_codec_config = data[0]
            return True

        elif opcode == VivoCommand.GET_HQ_CODEC_CURRENT and data:
            st.hq_current_codec = data[0]
            return True

        elif opcode in (VivoCommand.GET_HQ_CODEC, VivoCommand.SET_HQ_CODEC) and data:
            st.hq_codec = data[0]
            return True

        elif opcode in (VivoCommand.GET_VOLUME_SLIDE, VivoCommand.SET_VOLUME_SLIDE) and data:
            st.volume_slide = data[0]
            return True

        elif opcode in (VivoCommand.GET_DOUBLE_CLICK, VivoCommand.SET_DOUBLE_CLICK):
            dc = parse_double_click(data)
            if dc:
                st.double_click_left, st.double_click_right = dc
                return True

        elif opcode in (VivoCommand.GET_PRESS_GESTURE, VivoCommand.SET_PRESS_GESTURE):
            pg = parse_press_gesture(data)
            if pg:
                if pg.gesture_type == 0x05:
                    st.long_press_left, st.long_press_right = pg.left, pg.right
                    return True
                if pg.gesture_type == 0x06:
                    st.triple_press_left, st.triple_press_right = pg.left, pg.right
                    return True

        elif opcode in (VivoCommand.GET_QUICK_TOUCH_BUTTON, VivoCommand.SET_QUICK_TOUCH_BUTTON) and len(data) >= 2:
            st.quick_touch_type = data[0]
            st.quick_touch_mask = data[1]
            return True

        elif opcode in (VivoCommand.SET_AUDIO_PLAY_STATE, VivoCommand.SET_AUDIO_PLAY_LEGACY) and data:
            st.ringing = data[0] != 0
            return True

        elif opcode in (VivoCommand.GET_FIT_TEST, VivoCommand.SET_FIT_TEST):
            ft = parse_fit_test(data)
            if ft:
                st.fit_test_status = ft.status
                st.fit_test_left = ft.left_result
                st.fit_test_right = ft.right_result
                return True

        elif opcode == VivoCommand.GET_DUAL_CONNECTION_ENABLE and data:
            st.dual_connection_enabled = data[0] == 1
            return True

        elif opcode == VivoCommand.SET_DUAL_CONNECTION_ENABLE and len(data) >= 7:
            st.dual_connection_enabled = data[6] == 1
            return True

        elif opcode == VivoCommand.GET_DUAL_ALL_DEVICES:
            devs = parse_dual_devices(data, host_mac=st.local_host_mac)
            st.dual_devices = [asdict(d) for d in devs]
            return True

        elif opcode == VivoCommand.REPORT_DUAL_CONNECT_RESULT:
            res = parse_dual_connect_result(data)
            if res:
                mac, is_conn = res
                for d in st.dual_devices:
                    if d["mac"].upper() == mac.upper():
                        d["connected"] = is_conn
                return True

        return False

    # ------------------------------------------------------------------
    # High-Level Status & Settings API
    # ------------------------------------------------------------------

    def refresh_status(self) -> Dict[str, Any]:
        """Execute LP3/e.f() status fetch sequence."""
        status_cmds = [
            VivoCommand.GET_BATTERY,
            VivoCommand.GET_VERSION,
            VivoCommand.GET_EAR_STATE,
            VivoCommand.GET_PEER_MAC,
            VivoCommand.GET_PLATFORM_PROJECT,
            VivoCommand.GET_SUPPORT_FEATURES_V2,
            VivoCommand.GET_CALL_NOISE_REDUCTION,
            VivoCommand.GET_SERIAL_NUMBER,
        ]
        for cmd in status_cmds:
            if not self.is_connected:
                break
            self.send_command(build_vivo_get(cmd), timeout=1.2)
        self._emit_state()
        return self.get_state_dict()

    def refresh_settings(self) -> Dict[str, Any]:
        """Execute Lr3/c.l() settings fetch sequence + dual connection."""
        settings_cmds = [
            VivoCommand.GET_NOISE_CONTROL,
            VivoCommand.GET_AUDIO_EFFECT,
            VivoCommand.GET_SPATIAL_AUDIO,
            VivoCommand.GET_WEAR_MONITOR,
            VivoCommand.GET_AUTO_PLAY,
            VivoCommand.GET_LOW_LATENCY_GAMING,
            VivoCommand.GET_WIND_NOISE_REDUCTION,
            VivoCommand.GET_HEARING_PROTECTION,
            VivoCommand.GET_HQ_CODEC_CONFIG,
            VivoCommand.GET_HQ_CODEC,
            VivoCommand.GET_HQ_CODEC_CURRENT,
            VivoCommand.GET_DOUBLE_CLICK,
            VivoCommand.GET_VOLUME_SLIDE,
            VivoCommand.GET_QUICK_TOUCH_BUTTON,
            VivoCommand.GET_DUAL_CONNECTION_ENABLE,
            VivoCommand.GET_DUAL_ALL_DEVICES,
        ]
        for cmd in settings_cmds:
            if not self.is_connected:
                break
            self.send_command(build_vivo_get(cmd), timeout=1.0)
        if self.is_connected:
            self.send_command(build_get_press_gesture(0x05), timeout=1.0)
            self.send_command(build_get_press_gesture(0x06), timeout=1.0)
        self._emit_state()
        return self.get_state_dict()

    def refresh_all(self) -> Dict[str, Any]:
        self.refresh_status()
        self.refresh_settings()
        return self.get_state_dict()

    def refresh_battery(self) -> Dict[str, Any]:
        self.send_command(build_vivo_get(VivoCommand.GET_BATTERY), timeout=1.5)
        self.send_command(build_vivo_get(VivoCommand.GET_EAR_STATE), timeout=1.5)
        return self.get_state_dict()

    def set_noise_control(
        self,
        mode: int,
        depth: Optional[int] = None,
        transparent_effect: Optional[int] = None,
    ) -> Optional[GaiaPacket]:
        d = self.state.anc_depth if depth is None else int(depth)
        cfg = self.current_model_config()
        include_trans = (transparent_effect is not None) or (cfg is not None and cfg.supports_transparent_effect)
        t = (self.state.transparent_effect if transparent_effect is None else int(transparent_effect)) if include_trans else None
        ack = self.send_command(build_set_noise_control(int(mode), d, t))
        if ack and ack.ack_status == GaiaAckStatus.SUCCESS:
            self.state.noise_mode = int(mode)
            self.state.anc_depth = d
            if t is not None:
                self.state.transparent_effect = t
            self._emit_state()
        return ack

    def set_audio_effect(self, effect: int) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_AUDIO_EFFECT, int(effect)))

    def set_spatial_audio(self, switch: int, mode: Optional[int] = None) -> Optional[GaiaPacket]:
        return self.send_command(build_set_spatial_audio(int(switch), mode))

    def set_low_latency_gaming(self, enabled: bool) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_LOW_LATENCY_GAMING, 1 if enabled else 0))

    def set_wind_noise_reduction(self, enabled: bool) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_WIND_NOISE_REDUCTION, 1 if enabled else 0))

    def set_wear_monitor(self, enabled: bool) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_WEAR_MONITOR, 1 if enabled else 0))

    def set_auto_play(self, enabled: bool) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_AUTO_PLAY, 1 if enabled else 0))

    def set_hearing_protection(self, enabled: bool) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_HEARING_PROTECTION, 1 if enabled else 0))

    def set_hq_codec(self, codec: int) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_HQ_CODEC, int(codec)))

    def set_double_click(self, side: str, action: int) -> Optional[GaiaPacket]:
        return self.send_command(build_set_double_click(side, int(action)))

    def set_long_press(self, left: int, right: int) -> Optional[GaiaPacket]:
        return self.send_command(build_set_press_gesture(0x05, int(left), int(right)))

    def set_triple_press(self, left: int, right: int) -> Optional[GaiaPacket]:
        return self.send_command(build_set_press_gesture(0x06, int(left), int(right)))

    def set_volume_slide(self, mode: int) -> Optional[GaiaPacket]:
        return self.send_command(build_vivo_set_u8(VivoCommand.SET_VOLUME_SLIDE, int(mode)))

    def set_quick_touch(self, bitmask: int, btn_type: Optional[int] = None) -> Optional[GaiaPacket]:
        bt = self.state.quick_touch_type if btn_type is None else int(btn_type)
        return self.send_command(build_set_quick_touch(bt, int(bitmask)))

    def find_earbuds(self, ring: bool) -> Optional[GaiaPacket]:
        cfg = self.current_model_config()
        legacy = cfg.find_earphone_v1 if cfg else False
        ack = self.send_command(build_find_earbuds(ring, legacy_v1=legacy))
        if ack and ack.ack_status == GaiaAckStatus.SUCCESS:
            self.state.ringing = ring
            self._emit_state()
        return ack

    def rename_device(self, new_name: str) -> Optional[GaiaPacket]:
        ack = self.send_command(build_rename_device(new_name))
        if ack and ack.ack_status == GaiaAckStatus.SUCCESS:
            self.state.device_name = new_name
            self._emit_state()
        return ack

    def start_fit_test(self, start: bool = True) -> Optional[GaiaPacket]:
        return self.send_command(build_set_fit_test(start, reason=0))

    def set_dual_connection_enable(self, enable: bool) -> Optional[GaiaPacket]:
        host = self.state.local_host_mac or "00:00:00:00:00:00"
        ack = self.send_command(build_set_dual_connection_enable(host, enable))
        if ack and ack.ack_status == GaiaAckStatus.SUCCESS:
            self.state.dual_connection_enabled = enable
            self._emit_state()
        return ack

    def set_dual_device_connection(self, target_mac: str, connect: bool) -> Optional[GaiaPacket]:
        """Connect or disconnect a remote multipoint device (0x014A)."""
        host_mac = self.state.local_host_mac or "00:00:00:00:00:00"
        pairs: List[Tuple[str, bool]] = []
        has_host = False
        for d in self.state.dual_devices:
            mac = d["mac"]
            is_host = bool(d.get("is_host")) or mac.upper() == host_mac.upper()
            if is_host:
                has_host = True
                pairs.insert(0, (mac, True))
            elif mac.upper() == target_mac.upper():
                pairs.append((mac, connect))
            else:
                pairs.append((mac, bool(d.get("connected"))))
        if not has_host:
            pairs.insert(0, (host_mac, True))
        if not any(m.upper() == target_mac.upper() for m, _ in pairs):
            pairs.append((target_mac, connect))

        ack = self.send_command(build_set_dual_devices_state(pairs))
        # Refresh device list after toggle
        self.send_command(build_vivo_get(VivoCommand.GET_DUAL_ALL_DEVICES), timeout=1.5)
        return ack

    def sync_datetime(self) -> Optional[GaiaPacket]:
        return self.send_command(build_sync_datetime())
