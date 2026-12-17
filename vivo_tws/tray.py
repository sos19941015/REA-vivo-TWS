"""Native Windows System Tray Icon (pure Win32 ctypes + Pillow, zero extra deps).

Displays live vivo TWS earbud battery status in the taskbar notification area,
supports left-click to open the companion window, and right-click quick controls
for ANC / Transparency / Off, battery refresh, and quit.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import os
import sys
import tempfile
import threading
from typing import Callable, Dict, Optional

logger = logging.getLogger(__name__)

# Win32 constants
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020

ID_OPEN = 1001
ID_ANC_ON = 1002
ID_ANC_TRANS = 1003
ID_ANC_OFF = 1004
ID_REFRESH = 1005
ID_QUIT = 1006

if ctypes.sizeof(ctypes.c_void_p) == 8:
    LRESULT = ctypes.c_int64
    WPARAM = ctypes.c_uint64
    LPARAM = ctypes.c_int64
else:
    LRESULT = ctypes.c_long
    WPARAM = ctypes.c_uint
    LPARAM = ctypes.c_long

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
    ]


def _render_tray_ico(battery_pct: Optional[int], connected: bool) -> str:
    """Render a crisp 32x32 .ico file showing connection & battery level."""
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer badge circle (vivo blue when connected, slate gray when idle)
    bg = (58, 123, 255, 255) if connected else (92, 102, 122, 255)
    if connected and battery_pct is not None and battery_pct <= 20:
        bg = (239, 68, 68, 255)
    draw.ellipse((4, 4, size - 4, size - 4), fill=bg)

    if connected and battery_pct is not None and 0 <= battery_pct <= 100:
        # Inner dark ring + bright progress arc
        draw.ellipse((10, 10, size - 10, size - 10), fill=(18, 24, 38, 255))
        sweep = int(360 * (battery_pct / 100.0))
        arc_color = (74, 222, 128, 255) if battery_pct > 25 else (248, 113, 113, 255)
        draw.arc((6, 6, size - 6, size - 6), start=-90, end=-90 + sweep, fill=arc_color, width=6)
        # Centered earbud dot / level bar
        bar_w = max(8, int((size - 28) * (battery_pct / 100.0)))
        draw.rounded_rectangle((14, 26, 14 + bar_w, 38), radius=4, fill=(255, 255, 255, 255))
    else:
        # Minimalist twin earbud stems icon
        draw.ellipse((15, 16, 29, 30), fill=(255, 255, 255, 255))
        draw.rounded_rectangle((19, 24, 25, 48), radius=3, fill=(255, 255, 255, 255))
        draw.ellipse((35, 16, 49, 30), fill=(255, 255, 255, 255))
        draw.rounded_rectangle((39, 24, 45, 48), radius=3, fill=(255, 255, 255, 255))

    fd, path = tempfile.mkstemp(prefix="vivo_tws_tray_", suffix=".ico")
    os.close(fd)
    img.save(path, format="ICO", sizes=[(32, 32), (16, 16)])
    return path


class WindowsTrayIcon:
    """Background Win32 taskbar tray icon controller."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_noise_mode: Callable[[int], None],
        on_refresh: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_open = on_open
        self._on_noise_mode = on_noise_mode
        self._on_refresh = on_refresh
        self._on_quit = on_quit
        self._thread: Optional[threading.Thread] = None
        self._hwnd: Optional[int] = None
        self._hicon: Optional[int] = None
        self._ico_path: Optional[str] = None
        self._tooltip = "vivo TWS Companion — 未連線"
        self._running = False
        self._wndproc_ref = None

    def start(self) -> bool:
        if sys.platform != "win32" or self._running:
            return False
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="vivo-tws-tray", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running = False
        if self._hwnd and sys.platform == "win32":
            try:
                user32 = ctypes.WinDLL("user32.dll")
                user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
            except Exception:
                pass

    def update_state(self, state: Dict) -> None:
        """Update tray tooltip and battery icon from an EarbudState dict."""
        if not self._running or not self._hwnd or sys.platform != "win32":
            return
        try:
            connected = bool(state.get("connected"))
            if not connected:
                tip = "vivo TWS Companion — 未連線"
                avg_bat = None
            else:
                name = state.get("model_name") or state.get("device_name") or "vivo TWS"
                lb = state.get("left_battery", -1)
                rb = state.get("right_battery", -1)
                bb = state.get("box_battery", -1)
                parts = []
                vals = []
                if lb >= 0:
                    parts.append(f"L:{lb}%{'⚡' if state.get('left_charging') else ''}")
                    vals.append(lb)
                if rb >= 0:
                    parts.append(f"R:{rb}%{'⚡' if state.get('right_charging') else ''}")
                    vals.append(rb)
                if bb >= 0:
                    parts.append(f"盒:{bb}%{'⚡' if state.get('box_charging') else ''}")
                tip = f"{name}\n{' | '.join(parts) if parts else '已連線'}"
                avg_bat = min(vals) if vals else None

            self._tooltip = tip[:127]
            self._apply_icon(avg_bat, connected)
        except Exception as exc:
            logger.debug("Tray update error: %s", exc)

    def _apply_icon(self, battery_pct: Optional[int], connected: bool) -> None:
        user32 = ctypes.WinDLL("user32.dll")
        shell32 = ctypes.WinDLL("shell32.dll")
        old_ico = self._ico_path
        old_hicon = self._hicon
        try:
            new_path = _render_tray_ico(battery_pct, connected)
            hicon = user32.LoadImageW(None, new_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            self._ico_path = new_path
            self._hicon = hicon

            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = NIF_TIP | (NIF_ICON if hicon else 0)
            nid.hIcon = hicon or 0
            nid.szTip = self._tooltip
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        finally:
            if old_hicon:
                try:
                    user32.DestroyIcon(old_hicon)
                except Exception:
                    pass
            if old_ico and os.path.exists(old_ico):
                try:
                    os.remove(old_ico)
                except Exception:
                    pass

    def _show_context_menu(self, hwnd: int) -> None:
        user32 = ctypes.WinDLL("user32.dll")
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN, "開啟 vivo TWS 控制面板")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_ANC_ON, "降噪模式 (ANC)")
        user32.AppendMenuW(menu, MF_STRING, ID_ANC_TRANS, "通透模式 (Transparency)")
        user32.AppendMenuW(menu, MF_STRING, ID_ANC_OFF, "關閉降噪 (Off)")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_REFRESH, "重新整理電量")
        user32.AppendMenuW(menu, MF_STRING, ID_QUIT, "結束程式")

        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        user32.TrackPopupMenu(menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN, pt.x, pt.y, 0, hwnd, None)
        user32.DestroyMenu(menu)

    def _run_loop(self) -> None:
        user32 = ctypes.WinDLL("user32.dll")
        kernel32 = ctypes.WinDLL("kernel32.dll")
        shell32 = ctypes.WinDLL("shell32.dll")

        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        user32.DefWindowProcW.restype = LRESULT

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    threading.Thread(target=self._on_open, daemon=True).start()
                elif ev == WM_RBUTTONUP:
                    self._show_context_menu(hwnd)
                return 0
            if msg == WM_COMMAND:
                cmd = wparam & 0xFFFF
                if cmd == ID_OPEN:
                    threading.Thread(target=self._on_open, daemon=True).start()
                elif cmd == ID_ANC_ON:
                    threading.Thread(target=self._on_noise_mode, args=(0,), daemon=True).start()
                elif cmd == ID_ANC_TRANS:
                    threading.Thread(target=self._on_noise_mode, args=(2,), daemon=True).start()
                elif cmd == ID_ANC_OFF:
                    threading.Thread(target=self._on_noise_mode, args=(1,), daemon=True).start()
                elif cmd == ID_REFRESH:
                    threading.Thread(target=self._on_refresh, daemon=True).start()
                elif cmd == ID_QUIT:
                    threading.Thread(target=self._on_quit, daemon=True).start()
                    user32.PostQuitMessage(0)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"VivoTwsTrayWindow_{os.getpid()}"

        wc = _WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, cls_name, 0, 0, 0, 0, 0, 0, 0, hinst, None)
        self._hwnd = hwnd

        try:
            self._ico_path = _render_tray_ico(None, False)
            self._hicon = user32.LoadImageW(None, self._ico_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        except Exception as exc:
            logger.debug("Tray icon render failed: %s", exc)
            self._hicon = 0

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_TIP | (NIF_ICON if self._hicon else 0)
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon or 0
        nid.szTip = self._tooltip
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        msg = wt.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if self._hicon:
            user32.DestroyIcon(self._hicon)
        if self._ico_path and os.path.exists(self._ico_path):
            try:
                os.remove(self._ico_path)
            except Exception:
                pass
        self._hwnd = None
        self._running = False
