"""Command-line interface and Windows desktop window launcher for vivo TWS."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from typing import List, Optional

from .ble_parser import WindowsBleWatcher
from .client import VivoTwsClient
from .commands import AncDepth, AudioEffect, NoiseMode, TransparentEffect
from .models import ModelDatabase
from .transport import discover_paired_devices


def _find_edge_exe() -> Optional[str]:
    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def _pick_free_port(preferred: int = 18730) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 18730


def _open_app_window(url: str) -> None:
    edge = _find_edge_exe()
    if edge:
        try:
            subprocess.Popen(
                [
                    edge,
                    f"--app={url}",
                    "--window-size=490,860",
                    "--disable-extensions",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception:
            pass
    webbrowser.open(url)


def run_gui(
    port: int = 18730,
    open_window: bool = True,
    enable_tray: bool = True,
    simulator: bool = False,
    auto_connect_mac: Optional[str] = None,
) -> int:
    import uvicorn
    from .server import create_app
    from .tray import WindowsTrayIcon

    actual_port = _pick_free_port(port)
    url = f"http://127.0.0.1:{actual_port}"

    model_db = ModelDatabase()
    client = VivoTwsClient(model_db=model_db)
    ble = WindowsBleWatcher()
    app = create_app(client=client, ble_watcher=ble)

    config = uvicorn.Config(app, host="127.0.0.1", port=actual_port, log_level="warning")
    server = uvicorn.Server(config)

    tray: Optional[WindowsTrayIcon] = None

    def _quit_app() -> None:
        ble.stop()
        client.disconnect()
        server.should_exit = True

    if enable_tray and sys.platform == "win32":
        tray = WindowsTrayIcon(
            on_open=lambda: _open_app_window(url),
            on_noise_mode=lambda m: client.set_noise_control(m) if client.is_connected else None,
            on_refresh=lambda: client.refresh_battery() if client.is_connected else None,
            on_quit=_quit_app,
        )
        tray.start()
        client.add_state_listener(tray.update_state)

    def _post_start() -> None:
        time.sleep(0.75)
        if simulator:
            try:
                client.connect(address="AA:BB:CC:11:22:33", simulator=True)
            except Exception:
                pass
        elif auto_connect_mac:
            try:
                client.connect(address=auto_connect_mac)
            except Exception:
                pass
        if open_window:
            _open_app_window(url)

    threading.Thread(target=_post_start, daemon=True).start()
    print(f"vivo TWS Companion for Windows running at {url}")
    print("Press Ctrl+C to stop (or use the Windows System Tray menu).")
    try:
        server.run()
    finally:
        if tray:
            tray.stop()
        ble.stop()
        client.disconnect()
    return 0


def _connect_cli(args) -> VivoTwsClient:
    client = VivoTwsClient()
    if args.simulator:
        client.connect(address="AA:BB:CC:11:22:33", simulator=True)
        return client
    mac = args.mac
    if not mac:
        paired = discover_paired_devices(client.model_db)
        vivo = [d for d in paired if d.is_vivo_tws and d.connected] or [d for d in paired if d.is_vivo_tws]
        if not vivo:
            raise SystemExit("找不到已配對的 vivo/iQOO 耳機，請使用 --mac XX:XX:XX:XX:XX:XX 或 --simulator。")
        mac = vivo[0].address
        print(f"自動選擇裝置: {vivo[0].name} ({mac})")
    client.connect(address=mac, explicit_channel=getattr(args, "channel", None))
    return client


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vivo-tws",
        description="vivo / iQOO TWS Companion for Windows (Reverse-Engineered GAIA Client)",
    )
    sub = parser.add_subparsers(dest="cmd")

    # GUI
    p_gui = sub.add_parser("gui", help="啟動 Windows 桌面視窗與系統匣圖示 (預設)")
    p_gui.add_argument("--port", type=int, default=18730)
    p_gui.add_argument("--no-browser", action="store_true", help="不自動開啟視窗")
    p_gui.add_argument("--no-tray", action="store_true", help="停用 Windows 系統匣圖示")
    p_gui.add_argument("--simulator", action="store_true", help="以內建模擬耳機啟動示範模式")
    p_gui.add_argument("--mac", help="啟動時自動連線的藍牙 MAC")

    # Scan paired Classic BT devices
    sub.add_parser("scan", help="掃描 Windows 已配對的藍牙裝置與 vivo SDP UUID")

    # BLE passive scan
    p_ble = sub.add_parser("ble-scan", help="監聽 vivo BLE Fast Pair 廣播電量 (不需連線 RFCOMM)")
    p_ble.add_argument("--seconds", type=int, default=8)

    # Models catalog
    sub.add_parser("models", help="列出從 APK 提取的 51 款支援 vivo/iQOO 耳機型號")

    # Status
    p_st = sub.add_parser("status", help="連線並顯示電量、韌體版本、降噪與設定狀態")
    p_st.add_argument("--mac", help="藍牙 MAC 位址")
    p_st.add_argument("--channel", type=int, help="強制指定 RFCOMM 通道")
    p_st.add_argument("--simulator", action="store_true")
    p_st.add_argument("--json", action="store_true", help="輸出 JSON")

    # ANC control
    p_anc = sub.add_parser("anc", help="設定降噪模式")
    p_anc.add_argument("mode", choices=["anc", "off", "trans"])
    p_anc.add_argument("--depth", choices=["standard", "mild", "deep", "smart", "normal"], default="deep")
    p_anc.add_argument("--trans", choices=["standard", "voice", "enhanced"], default=None)
    p_anc.add_argument("--mac")
    p_anc.add_argument("--simulator", action="store_true")

    # EQ
    p_eq = sub.add_parser("eq", help="設定 DeepX 音效")
    p_eq.add_argument("preset", choices=["standard", "voice", "bass", "treble", "monster", "audiobook"])
    p_eq.add_argument("--mac")
    p_eq.add_argument("--simulator", action="store_true")

    # Gaming
    p_gm = sub.add_parser("gaming", help="切換電競低延遲模式")
    p_gm.add_argument("state", choices=["on", "off"])
    p_gm.add_argument("--mac")
    p_gm.add_argument("--simulator", action="store_true")

    # Ring
    p_rg = sub.add_parser("ring", help="尋找耳機響鈴")
    p_rg.add_argument("state", choices=["on", "off"])
    p_rg.add_argument("--mac")
    p_rg.add_argument("--simulator", action="store_true")

    # Raw packet
    p_raw = sub.add_parser("raw", help="傳送自訂 GAIA 封包")
    p_raw.add_argument("command", help="十六進位指令碼，例如 0x0207")
    p_raw.add_argument("payload", nargs="?", default="", help="十六進位 payload，例如 0002")
    p_raw.add_argument("--vendor", default="0x001B")
    p_raw.add_argument("--mac")
    p_raw.add_argument("--simulator", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd is None or args.cmd == "gui":
        return run_gui(
            port=getattr(args, "port", 18730),
            open_window=not getattr(args, "no_browser", False),
            enable_tray=not getattr(args, "no_tray", False),
            simulator=getattr(args, "simulator", False),
            auto_connect_mac=getattr(args, "mac", None),
        )

    if args.cmd == "scan":
        db = ModelDatabase()
        devs = discover_paired_devices(db)
        if not devs:
            print("未偵測到已配對的藍牙裝置。")
            return 0
        for d in devs:
            tag = "[vivo TWS]" if d.is_vivo_tws else "[BT]"
            conn = "已連線" if d.connected else "已配對"
            print(f"{tag:10s} {d.address}  {conn:4s}  {d.name}")
            if d.matched_model_name:
                print(f"           匹配型號: {d.matched_model_name} (ID={d.matched_model_id})")
            if d.service_uuids:
                print(f"           SDP UUIDs: {', '.join(d.service_uuids[:4])}")
        return 0

    if args.cmd == "ble-scan":
        db = ModelDatabase()
        w = WindowsBleWatcher(
            on_detected=lambda info: print(
                f"[BLE] {info.address} RSSI={info.rssi} model={info.model_id} "
                f"({(db.get_by_id(info.model_id).name if db.get_by_id(info.model_id) else 'Unknown')}) "
                f"L={info.left_battery}% R={info.right_battery}% Box={info.box_battery}% "
                f"charge=0x{int(info.charge_state):02X}"
            )
        )
        if not w.start():
            print(f"無法啟動 BLE 掃描: {w.last_error}")
            return 1
        print(f"正在被動監聽 vivo BLE Fast Pair 廣播 ({args.seconds} 秒)...")
        time.sleep(args.seconds)
        w.stop()
        if not w.devices:
            print("未收到 vivo BLE Fast Pair 廣播 (請嘗試打開充電盒蓋)。")
        return 0

    if args.cmd == "models":
        db = ModelDatabase()
        print(f"共載入 {len(db)} 款 vivo / iQOO TWS 型號:")
        for m in db.all_models():
            flags = []
            if m.supports_anc:
                flags.append(f"ANCv{m.feature_level('noise_reduction')}")
            if m.supports_dual_connection:
                flags.append("Dual")
            if m.supports_spatial_audio:
                flags.append("Spatial")
            if m.supports_low_latency:
                flags.append("Gaming")
            print(f"  ID {m.model:3d} | {m.name:28s} | {', '.join(flags) or 'Basic'}")
        return 0

    if args.cmd == "status":
        c = _connect_cli(args)
        try:
            st = c.get_state_dict()
            if args.json:
                print(json.dumps(st, ensure_ascii=False, indent=2))
            else:
                print(f"型號: {st['model_name']} (ID={st['model_id']}) | MAC: {st['address']}")
                print(f"通道: {st['active_uuid']} | GAIA: {st['api_version']}")
                print(f"電量: 左耳 {st['left_battery']}% | 右耳 {st['right_battery']}% | 充電盒 {st['box_battery']}%")
                print(f"韌體: 左 {st['left_sw']} | 右 {st['right_sw']} | 盒 {st['box_sw']} | SN: {st['serial_number']}")
                print(f"降噪: mode={st['noise_mode']} depth={st['anc_depth']} trans={st['transparent_effect']} | 抗風噪={st['wind_noise_reduction']}")
                print(f"音效: EQ={st['audio_effect']} | 空間音訊={st['spatial_audio_switch']} | 低延遲={st['low_latency_gaming']}")
                print(f"雙裝置連線: enabled={st['dual_connection_enabled']} ({len(st['dual_devices'])} 台裝置)")
        finally:
            c.disconnect()
        return 0

    if args.cmd == "anc":
        mode_map = {"anc": NoiseMode.ANC, "off": NoiseMode.OFF, "trans": NoiseMode.TRANSPARENCY}
        depth_map = {
            "standard": AncDepth.STANDARD,
            "mild": AncDepth.MILD,
            "deep": AncDepth.DEEP,
            "smart": AncDepth.SMART,
            "normal": AncDepth.NORMAL,
        }
        trans_map = {
            "standard": TransparentEffect.STANDARD,
            "voice": TransparentEffect.HUMAN_VOICE,
            "enhanced": TransparentEffect.ENHANCED,
        }
        c = _connect_cli(args)
        try:
            ack = c.set_noise_control(
                mode_map[args.mode],
                depth_map[args.depth],
                trans_map[args.trans] if args.trans else None,
            )
            print("ACK:", ack.ack_status.name if ack and ack.ack_status is not None else "TIMEOUT")
        finally:
            c.disconnect()
        return 0

    if args.cmd == "eq":
        eq_map = {
            "standard": AudioEffect.STANDARD,
            "voice": AudioEffect.CLEAR_VOICE,
            "bass": AudioEffect.MEGA_BASS,
            "treble": AudioEffect.CLEAR_HIGH_PITCH,
            "monster": AudioEffect.MONSTER_SOUND,
            "audiobook": AudioEffect.AUDIOBOOKS,
        }
        c = _connect_cli(args)
        try:
            ack = c.set_audio_effect(eq_map[args.preset])
            print("ACK:", ack.ack_status.name if ack and ack.ack_status is not None else "TIMEOUT")
        finally:
            c.disconnect()
        return 0

    if args.cmd == "gaming":
        c = _connect_cli(args)
        try:
            ack = c.set_low_latency_gaming(args.state == "on")
            print("ACK:", ack.ack_status.name if ack and ack.ack_status is not None else "TIMEOUT")
        finally:
            c.disconnect()
        return 0

    if args.cmd == "ring":
        c = _connect_cli(args)
        try:
            ack = c.find_earbuds(args.state == "on")
            print("ACK:", ack.ack_status.name if ack and ack.ack_status is not None else "TIMEOUT")
        finally:
            c.disconnect()
        return 0

    if args.cmd == "raw":
        c = _connect_cli(args)
        try:
            vid = int(args.vendor, 0)
            cid = int(args.command, 0)
            payload = bytes.fromhex(args.payload.replace(" ", "")) if args.payload else b""
            ack = c.send_raw(vid, cid, payload)
            if ack:
                print(f"RX ACK status={ack.ack_status.name} payload={ack.payload.hex(' ').upper()}")
            else:
                print("TIMEOUT (no ACK)")
        finally:
            c.disconnect()
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
