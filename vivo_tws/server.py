"""FastAPI + WebSocket local backend for vivo TWS Companion for Windows."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .audio_info import build_audio_codec_summary, query_windows_a2dp_endpoints
from .ble_parser import BleFastPairInfo, WindowsBleWatcher
from .client import PacketLogEntry, VivoTwsClient
from .models import ASSETS_DIR, ModelDatabase
from .transport import discover_paired_devices

logger = logging.getLogger(__name__)
WEB_DIR = Path(__file__).resolve().parent / "web"


# =====================================================================
# Request Schemas
# =====================================================================

class ConnectRequest(BaseModel):
    address: str = ""
    device_name: str = ""
    preferred_uuid: Optional[str] = None
    explicit_channel: Optional[int] = None
    simulator: bool = False
    simulator_model_id: int = 128


class NoiseRequest(BaseModel):
    mode: int
    depth: Optional[int] = None
    transparent_effect: Optional[int] = None


class AudioRequest(BaseModel):
    audio_effect: Optional[int] = None
    spatial_audio_switch: Optional[int] = None
    spatial_audio_mode: Optional[int] = None
    low_latency_gaming: Optional[bool] = None
    wind_noise_reduction: Optional[bool] = None
    hq_codec: Optional[int] = None


class GestureRequest(BaseModel):
    double_click_side: Optional[str] = None
    double_click_action: Optional[int] = None
    long_press_left: Optional[int] = None
    long_press_right: Optional[int] = None
    triple_press_left: Optional[int] = None
    triple_press_right: Optional[int] = None
    volume_slide: Optional[int] = None
    quick_touch_mask: Optional[int] = None


class SmartRequest(BaseModel):
    wear_monitor: Optional[bool] = None
    auto_play: Optional[bool] = None
    hearing_protection: Optional[bool] = None
    ring: Optional[bool] = None
    rename: Optional[str] = None
    fit_test: Optional[bool] = None
    sync_time: Optional[bool] = None


class DualRequest(BaseModel):
    enable: Optional[bool] = None
    target_mac: Optional[str] = None
    connect: Optional[bool] = None


class RawPacketRequest(BaseModel):
    vendor_id: int = 0x001B
    command_id: int
    payload_hex: str = ""
    use_checksum: bool = False


class BleToggleRequest(BaseModel):
    enabled: bool


# =====================================================================
# App Factory
# =====================================================================

def create_app(
    client: Optional[VivoTwsClient] = None,
    ble_watcher: Optional[WindowsBleWatcher] = None,
) -> FastAPI:
    model_db = client.model_db if client else ModelDatabase()
    tws = client or VivoTwsClient(model_db=model_db)
    ble = ble_watcher or WindowsBleWatcher()

    ws_clients: Set[WebSocket] = set()
    main_loop: Optional[asyncio.AbstractEventLoop] = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal main_loop
        main_loop = asyncio.get_running_loop()
        try:
            yield
        finally:
            ble.stop()
            tws.disconnect()

    app = FastAPI(title="vivo TWS Companion for Windows", version="1.0.0", lifespan=lifespan)
    app.state.client = tws
    app.state.ble = ble
    app.state.model_db = model_db

    async def _broadcast(payload: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(ws_clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_clients.discard(ws)

    def _schedule_broadcast(payload: Dict[str, Any]) -> None:
        if main_loop is not None and main_loop.is_running() and ws_clients:
            asyncio.run_coroutine_threadsafe(_broadcast(payload), main_loop)

    def _on_state_change(snapshot: Dict[str, Any]) -> None:
        _schedule_broadcast({"type": "state", "data": snapshot})

    def _on_packet(entry: PacketLogEntry) -> None:
        _schedule_broadcast({"type": "packet", "data": entry.to_dict()})

    def _on_ble_adv(info: BleFastPairInfo) -> None:
        cfg = model_db.get_by_id(info.model_id)
        d = info.to_dict()
        d["model_name"] = cfg.name if cfg else f"Model #{info.model_id}"
        d["icons"] = cfg.icon_paths() if cfg else {"left": None, "right": None}
        _schedule_broadcast({"type": "ble", "data": d})

    tws.add_state_listener(_on_state_change)
    tws.add_packet_listener(_on_packet)
    ble._on_detected = _on_ble_adv

    # Static assets
    if ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")
    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @app.get("/")
    async def index():
        return FileResponse(str(WEB_DIR / "index.html"))

    @app.get("/api/models")
    async def list_models():
        return {"count": len(model_db), "models": [m.to_dict() for m in model_db.all_models()]}

    @app.get("/api/devices")
    async def list_devices():
        paired = await asyncio.to_thread(discover_paired_devices, model_db)
        a2dp_map = await asyncio.to_thread(query_windows_a2dp_endpoints, True)
        paired_out = []
        active_audio = None

        for d in paired:
            item = d.to_dict()
            ep = a2dp_map.get(d.address.upper())
            if ep is not None and (ep.endpoint_active or d.connected):
                is_cur = tws.is_connected and tws.state.address.upper() == d.address.upper()
                summary = build_audio_codec_summary(
                    mac=d.address,
                    earbud_current_codec=tws.state.hq_current_codec if is_cur else -1,
                    earbud_codec_config=tws.state.hq_codec_config if is_cur else 0,
                    windows_endpoint=ep,
                )
                summary["device_name"] = d.name
                item["audio_info"] = summary
                if active_audio is None or (d.is_vivo_tws and (ep.endpoint_active or d.connected)):
                    active_audio = summary
            else:
                item["audio_info"] = None
            paired_out.append(item)

        if tws.is_connected:
            st_audio = tws.get_state_dict().get("audio_codec")
            if st_audio:
                st_audio = dict(st_audio)
                st_audio["device_name"] = tws.state.device_name or tws.state.model_name
                active_audio = st_audio

        ble_list = []
        for info in ble.snapshot():
            cfg = model_db.get_by_id(info.model_id)
            item = info.to_dict()
            item["model_name"] = cfg.name if cfg else f"Model #{info.model_id}"
            item["icons"] = cfg.icon_paths() if cfg else {"left": None, "right": None}
            ble_list.append(item)
        return {
            "paired": paired_out,
            "active_audio": active_audio,
            "ble": ble_list,
            "ble_running": ble.is_running,
            "ble_error": ble.last_error,
        }

    @app.get("/api/state")
    async def get_state():
        return tws.get_state_dict()

    @app.post("/api/connect")
    async def connect_device(req: ConnectRequest):
        try:
            state = await asyncio.to_thread(
                tws.connect,
                address=req.address,
                device_name=req.device_name,
                preferred_uuid=req.preferred_uuid,
                explicit_channel=req.explicit_channel,
                simulator=req.simulator,
                simulator_model_id=req.simulator_model_id,
            )
            return {"ok": True, "state": state}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/disconnect")
    async def disconnect_device():
        await asyncio.to_thread(tws.disconnect)
        return {"ok": True, "state": tws.get_state_dict()}

    @app.post("/api/refresh")
    async def refresh_device():
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        state = await asyncio.to_thread(tws.refresh_all)
        return {"ok": True, "state": state}

    @app.post("/api/noise")
    async def set_noise(req: NoiseRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        ack = await asyncio.to_thread(
            tws.set_noise_control,
            req.mode,
            req.depth,
            req.transparent_effect,
        )
        return {
            "ok": ack is not None,
            "ack_status": ack.ack_status.name if ack and ack.ack_status is not None else "TIMEOUT",
            "state": tws.get_state_dict(),
        }

    @app.post("/api/audio")
    async def set_audio(req: AudioRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        if req.audio_effect is not None:
            await asyncio.to_thread(tws.set_audio_effect, req.audio_effect)
        if req.spatial_audio_switch is not None:
            await asyncio.to_thread(tws.set_spatial_audio, req.spatial_audio_switch, req.spatial_audio_mode)
        if req.low_latency_gaming is not None:
            await asyncio.to_thread(tws.set_low_latency_gaming, req.low_latency_gaming)
        if req.wind_noise_reduction is not None:
            await asyncio.to_thread(tws.set_wind_noise_reduction, req.wind_noise_reduction)
        if req.hq_codec is not None:
            await asyncio.to_thread(tws.set_hq_codec, req.hq_codec)
        return {"ok": True, "state": tws.get_state_dict()}

    @app.post("/api/gestures")
    async def set_gestures(req: GestureRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        if req.double_click_side is not None and req.double_click_action is not None:
            await asyncio.to_thread(tws.set_double_click, req.double_click_side, req.double_click_action)
        if req.long_press_left is not None and req.long_press_right is not None:
            await asyncio.to_thread(tws.set_long_press, req.long_press_left, req.long_press_right)
        if req.triple_press_left is not None and req.triple_press_right is not None:
            await asyncio.to_thread(tws.set_triple_press, req.triple_press_left, req.triple_press_right)
        if req.volume_slide is not None:
            await asyncio.to_thread(tws.set_volume_slide, req.volume_slide)
        if req.quick_touch_mask is not None:
            await asyncio.to_thread(tws.set_quick_touch, req.quick_touch_mask)
        return {"ok": True, "state": tws.get_state_dict()}

    @app.post("/api/smart")
    async def set_smart(req: SmartRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        if req.wear_monitor is not None:
            await asyncio.to_thread(tws.set_wear_monitor, req.wear_monitor)
        if req.auto_play is not None:
            await asyncio.to_thread(tws.set_auto_play, req.auto_play)
        if req.hearing_protection is not None:
            await asyncio.to_thread(tws.set_hearing_protection, req.hearing_protection)
        if req.ring is not None:
            await asyncio.to_thread(tws.find_earbuds, req.ring)
        if req.rename is not None and req.rename.strip():
            await asyncio.to_thread(tws.rename_device, req.rename.strip())
        if req.fit_test is not None:
            await asyncio.to_thread(tws.start_fit_test, req.fit_test)
        if req.sync_time:
            await asyncio.to_thread(tws.sync_datetime)
        return {"ok": True, "state": tws.get_state_dict()}

    @app.post("/api/dual")
    async def set_dual(req: DualRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        if req.enable is not None:
            await asyncio.to_thread(tws.set_dual_connection_enable, req.enable)
        if req.target_mac is not None and req.connect is not None:
            await asyncio.to_thread(tws.set_dual_device_connection, req.target_mac, req.connect)
        return {"ok": True, "state": tws.get_state_dict()}

    @app.post("/api/ble")
    async def toggle_ble(req: BleToggleRequest):
        if req.enabled:
            ok = ble.start()
            return {"ok": ok, "running": ble.is_running, "error": ble.last_error}
        ble.stop()
        return {"ok": True, "running": False, "error": None}

    @app.get("/api/packets")
    async def get_packets():
        return {"packets": tws.get_packet_log()}

    @app.delete("/api/packets")
    async def clear_packets():
        tws.clear_packet_log()
        return {"ok": True}

    @app.post("/api/raw")
    async def send_raw_packet(req: RawPacketRequest):
        if not tws.is_connected:
            raise HTTPException(status_code=409, detail="尚未連線至耳機")
        cleaned = req.payload_hex.replace(" ", "").replace("0x", "").strip()
        try:
            payload = bytes.fromhex(cleaned) if cleaned else b""
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"無效的十六進位 payload: {exc}")
        ack = await asyncio.to_thread(
            tws.send_raw,
            req.vendor_id,
            req.command_id,
            payload,
            req.use_checksum,
            2.5,
        )
        return {
            "ok": ack is not None,
            "ack": {
                "vendor_id": f"0x{ack.vendor_id:04X}",
                "command_id": f"0x{ack.command_id:04X}",
                "status": ack.ack_status.name if ack.ack_status is not None else None,
                "payload_hex": ack.payload.hex(" ").upper(),
                "frame_hex": ack.hex_str(),
            }
            if ack
            else None,
            "state": tws.get_state_dict(),
        }

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        await ws.accept()
        ws_clients.add(ws)
        try:
            await ws.send_json({"type": "state", "data": tws.get_state_dict()})
            await ws.send_json({"type": "packets_init", "data": tws.get_packet_log()})
            while True:
                # Keepalive / ignore client pings
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_clients.discard(ws)
        except Exception:
            ws_clients.discard(ws)

    return app
