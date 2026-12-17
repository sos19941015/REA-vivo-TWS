"""Audio codec, Bluetooth bitrate, and Windows A2DP format inspector.

Combines two sources of truth:
  1. Earbud firmware live telemetry via GAIA 0x0258 (GET_HQ_CODEC_CURRENT)
     and 0x0256 (GET_HQ_CODEC_CONFIG bitmask).
  2. Windows MMDevices Audio Render registry (PKEY_AudioEngine_DeviceFormat /
     WAVEFORMATEXTENSIBLE) + BthA2dp / Alternative A2DP Driver configuration,
     which works even before an RFCOMM GAIA session is established.
"""

from __future__ import annotations

import logging
import re
import struct
import sys
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Exact mapping verified from Lt5/c.t(I) & resources.arsc vivo_bluetooth_a2dp_codec_names
CODEC_SPECS: Dict[int, Dict[str, Any]] = {
    0: {
        "code": 0,
        "name": "SBC",
        "label": "SBC (標準)",
        "bt_bitrate": "~328 kbps",
        "max_spec": "16-bit / 48 kHz",
    },
    1: {
        "code": 1,
        "name": "aptX Adaptive",
        "label": "aptX Adaptive",
        "bt_bitrate": "279–860 kbps (動態)",
        "max_spec": "24-bit / 96 kHz",
    },
    2: {
        "code": 2,
        "name": "aptX Lossless",
        "label": "aptX Lossless",
        "bt_bitrate": "最高 1200 kbps (無損)",
        "max_spec": "16-bit / 44.1 kHz",
    },
    3: {
        "code": 3,
        "name": "LDAC",
        "label": "LDAC",
        "bt_bitrate": "330 / 660 / 990 kbps",
        "max_spec": "24-bit / 96 kHz",
    },
    4: {
        "code": 4,
        "name": "AAC",
        "label": "AAC",
        "bt_bitrate": "~256 kbps",
        "max_spec": "16-bit / 48 kHz",
    },
}

# Verified from LW5/e.G(I) bitmask checks on 0x0256 response byte
def parse_hq_codec_config_mask(mask: int) -> List[str]:
    supported: List[str] = ["SBC"]
    if mask & 0x02:
        supported.append("AAC")
    if mask & 0x04:
        supported.append("LDAC")
    if mask & 0x08:
        supported.append("aptX Adaptive / Lossless")
    return supported


@dataclass
class WindowsAudioEndpointInfo:
    mac: str
    device_name: str
    endpoint_id: str
    endpoint_active: bool = True
    sample_rate_hz: int = 0
    bit_depth: int = 0
    channels: int = 0
    pcm_bitrate_kbps: int = 0
    driver_name: str = "Microsoft Bluetooth A2DP Driver"
    driver_inf: str = ""
    is_alternative_a2dp: bool = False
    windows_aac_enabled: bool = True
    estimated_codec: str = "AAC"
    estimated_bt_bitrate: str = "~256 kbps"

    @property
    def format_display(self) -> str:
        if not self.sample_rate_hz:
            return "--"
        khz = self.sample_rate_hz / 1000.0
        khz_str = f"{khz:.1f}".rstrip("0").rstrip(".")
        ch_str = "立體聲" if self.channels == 2 else f"{self.channels}ch"
        return f"{khz_str} kHz · {self.bit_depth}-bit · {ch_str}"

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["format_display"] = self.format_display
        return d


def _is_windows_aac_enabled() -> bool:
    if sys.platform != "win32":
        return True
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Services\BthA2dp\Parameters",
        ) as k:
            val, _ = winreg.QueryValueEx(k, "BluetoothAacEnable")
            return int(val) != 0
    except OSError:
        # Windows 10 2004+ / Windows 11 enables AAC by default when value is absent
        return True


def _detect_alternative_a2dp_codec(mac_no_colon: str) -> Optional[Dict[str, str]]:
    """Best-effort check for Luculent Systems Alternative A2DP Driver per-device codec settings."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
        base = r"SOFTWARE\LuculentSystems\AlternativeA2DPDriver"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            # Driver installed — check subkeys for MAC if present
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                if mac_no_colon.lower() in sub.lower():
                    with winreg.OpenKey(root, sub) as sk:
                        try:
                            codec_val, _ = winreg.QueryValueEx(sk, "Codec")
                            return {"codec": str(codec_val), "driver": "Alternative A2DP Driver"}
                        except OSError:
                            pass
            return {"codec": "", "driver": "Alternative A2DP Driver"}
    except OSError:
        return None


def _parse_waveformat_propvariant(blob: bytes) -> Optional[Dict[str, int]]:
    """Decode PROPVARIANT BLOB containing WAVEFORMATEX / WAVEFORMATEXTENSIBLE."""
    if len(blob) < 26:
        return None
    # PROPVARIANT header is 8 bytes (vt + reserved + cbSize) followed by WAVEFORMATEX
    w_tag, n_ch, n_sr, n_avg_bps, _align, w_bps = struct.unpack_from("<HHIIHH", blob, 8)
    valid_bps = w_bps
    if w_tag == 0xFFFE and len(blob) >= 28:
        cand = struct.unpack_from("<H", blob, 26)[0]
        if 8 <= cand <= 32:
            valid_bps = cand
    if n_sr < 8000 or n_sr > 384000 or n_ch == 0 or n_ch > 8:
        return None
    pcm_kbps = (n_avg_bps * 8) // 1000 if n_avg_bps else (n_sr * valid_bps * n_ch) // 1000
    return {
        "sample_rate_hz": n_sr,
        "bit_depth": valid_bps,
        "channels": n_ch,
        "pcm_bitrate_kbps": pcm_kbps,
    }


_MAC_IN_BTHENUM_RE = re.compile(r"&([0-9A-Fa-f]{12})_", re.IGNORECASE)


def _format_mac_12(hex12: str) -> str:
    h = hex12.upper()
    return ":".join(h[i : i + 2] for i in range(0, 12, 2))


def query_windows_a2dp_endpoints(include_inactive: bool = False) -> Dict[str, WindowsAudioEndpointInfo]:
    """Query Windows Bluetooth A2DP Stereo audio endpoints keyed by uppercase MAC.

    Always prefers DEVICE_STATE_ACTIVE (1) endpoints over inactive ones.
    """
    results: Dict[str, WindowsAudioEndpointInfo] = {}
    if sys.platform != "win32":
        return results

    try:
        import winreg
    except ImportError:
        return results

    aac_enabled = _is_windows_aac_enabled()
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            idx = 0
            while True:
                try:
                    ep_id = winreg.EnumKey(root, idx)
                    idx += 1
                except OSError:
                    break
                try:
                    with winreg.OpenKey(root, ep_id) as ep_key:
                        state, _ = winreg.QueryValueEx(ep_key, "DeviceState")
                        is_active = (state == 1)
                        if not is_active and not include_inactive:
                            continue
                        with winreg.OpenKey(ep_key, "Properties") as pk:
                            pnp_id = ""
                            dev_name = ""
                            driver_inf = ""
                            for kname, target in (
                                ("{b3f8fa53-0004-438e-9003-51a46e139bfc},2", "pnp"),
                                ("{b3f8fa53-0004-438e-9003-51a46e139bfc},6", "name"),
                                ("{83da6326-97a6-4088-9453-a1923f573b29},3", "inf"),
                            ):
                                try:
                                    v, _ = winreg.QueryValueEx(pk, kname)
                                    if target == "pnp":
                                        pnp_id = str(v)
                                    elif target == "name":
                                        dev_name = str(v)
                                    elif target == "inf":
                                        driver_inf = str(v)
                                except OSError:
                                    pass

                            # Only match A2DP Stereo Sink endpoints (UUID 0000110b)
                            if "0000110b" not in pnp_id.lower():
                                continue
                            m = _MAC_IN_BTHENUM_RE.search(pnp_id)
                            if not m:
                                continue
                            mac12 = m.group(1).upper()
                            mac = _format_mac_12(mac12)

                            # Never overwrite an ACTIVE endpoint with an inactive one
                            if mac in results and results[mac].endpoint_active and not is_active:
                                continue

                            fmt_info = None
                            for prop_key in (
                                "{f19f064d-082c-4e27-bc73-6882a1bb8e4c},0",  # PKEY_AudioEngine_DeviceFormat
                                "{e4870e26-3cc5-4cd2-ba46-ca0a9a70ed04},0",  # PKEY_AudioEngine_OEMFormat
                            ):
                                try:
                                    blob, _ = winreg.QueryValueEx(pk, prop_key)
                                    if isinstance(blob, (bytes, bytearray)):
                                        fmt_info = _parse_waveformat_propvariant(bytes(blob))
                                        if fmt_info:
                                            break
                                except OSError:
                                    pass

                            is_alt = "alternativea2dp" in driver_inf.lower() or "luculent" in driver_inf.lower()
                            alt_info = _detect_alternative_a2dp_codec(mac12)
                            if alt_info and is_alt:
                                drv_name = "Alternative A2DP Driver"
                                est_codec = alt_info["codec"] or "LDAC / aptX"
                            elif "microsoft_bluetooth_a2dp" in driver_inf.lower() or not driver_inf:
                                drv_name = "Microsoft Bluetooth A2DP"
                                est_codec = "AAC" if aac_enabled else "SBC"
                            else:
                                drv_name = driver_inf.split(":")[0]
                                est_codec = "AAC" if aac_enabled else "SBC"

                            est_bt_rate = "~256 kbps" if est_codec == "AAC" else "~328 kbps"
                            if fmt_info and fmt_info["sample_rate_hz"] >= 88200:
                                est_bt_rate = "660–990 kbps (高解析)"

                            results[mac] = WindowsAudioEndpointInfo(
                                mac=mac,
                                device_name=dev_name,
                                endpoint_id=ep_id,
                                endpoint_active=is_active,
                                sample_rate_hz=fmt_info["sample_rate_hz"] if fmt_info else 0,
                                bit_depth=fmt_info["bit_depth"] if fmt_info else 0,
                                channels=fmt_info["channels"] if fmt_info else 0,
                                pcm_bitrate_kbps=fmt_info["pcm_bitrate_kbps"] if fmt_info else 0,
                                driver_name=drv_name,
                                driver_inf=driver_inf,
                                is_alternative_a2dp=is_alt,
                                windows_aac_enabled=aac_enabled,
                                estimated_codec=est_codec,
                                estimated_bt_bitrate=est_bt_rate,
                            )
                except OSError:
                    continue
    except OSError as exc:
        logger.debug("query_windows_a2dp_endpoints failed: %s", exc)

    return results


def build_audio_codec_summary(
    mac: str = "",
    earbud_current_codec: int = -1,
    earbud_codec_config: int = 0,
    windows_endpoint: Optional[WindowsAudioEndpointInfo] = None,
) -> Dict[str, Any]:
    """Build unified codec + bitrate + Windows output format summary for the UI."""
    supported = parse_hq_codec_config_mask(earbud_codec_config) if earbud_codec_config > 0 else []

    if earbud_current_codec in CODEC_SPECS:
        spec = CODEC_SPECS[earbud_current_codec]
        codec_name = spec["name"]
        bt_bitrate = spec["bt_bitrate"]
        source = "耳機即時回報 (GAIA 0x0258)"
        # If earbud reports 0 (HQ off) while Windows A2DP is running with AAC enabled, note both cleanly
        if earbud_current_codec == 0 and windows_endpoint and windows_endpoint.windows_aac_enabled:
            codec_name = "SBC / AAC (標準)"
            bt_bitrate = "~256–328 kbps"
    elif windows_endpoint is not None:
        codec_name = windows_endpoint.estimated_codec
        bt_bitrate = windows_endpoint.estimated_bt_bitrate
        source = f"{windows_endpoint.driver_name} 偵測"
    else:
        codec_name = "--"
        bt_bitrate = "--"
        source = "未偵測到作用中 A2DP 音訊"

    return {
        "mac": mac,
        "codec_code": earbud_current_codec,
        "codec_name": codec_name,
        "codec_source": source,
        "bt_bitrate": bt_bitrate,
        "sample_rate_hz": windows_endpoint.sample_rate_hz if windows_endpoint else 0,
        "bit_depth": windows_endpoint.bit_depth if windows_endpoint else 0,
        "channels": windows_endpoint.channels if windows_endpoint else 0,
        "pcm_bitrate_kbps": windows_endpoint.pcm_bitrate_kbps if windows_endpoint else 0,
        "format_display": windows_endpoint.format_display if windows_endpoint else "--",
        "driver_name": windows_endpoint.driver_name if windows_endpoint else "--",
        "windows_aac_enabled": windows_endpoint.windows_aac_enabled if windows_endpoint else None,
        "supported_codecs": supported,
        "has_active_audio": windows_endpoint is not None or earbud_current_codec >= 0,
    }
