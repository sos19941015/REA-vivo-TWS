"""vivo/iQOO BLE Fast Pair Advertisement Parser & Windows WinRT BLE Watcher.

Reverse-engineered from com.vivo.vivotws v5.0.2.2.20.0:
  - TwsParserV1 (Lcom/android/vivo/tws/fastpair/parse/parser/TwsParserV1;)
  - ParserV0    (Lcom/android/vivo/tws/fastpair/parse/parser/ParserV0;)
  - Lw0/a; & Lx0/b; & Lx0/d;

V1 Advertisement payload (relative to AD structure length byte, or -2 bytes when
read from WinRT BluetoothLEAdvertisementDataSection where len+type are stripped):
  raw[0]      AD length
  raw[1]      AD type (0x16 Service Data or 0xFF Manufacturer Data)
  raw[2..3]   16-bit UUID LE (0x8486 or 0x0837)
  raw[4..5]   Protocol header bytes
  raw[12]     Flags: (b >> 3) & 0x03 = pair_state; b & 0x07 = base_state_earbuds_count
  raw[13]     box_battery (i8, -1/0xFF = unknown)
  raw[14]     right_battery (i8)
  raw[15]     left_battery (i8)
  raw[16]     charge_state (bit 0 = Left, bit 1 = Right, bit 2 = Box)
  raw[17]     model_id (u8, matches assets/tws_config.json)
  raw[18..21] mask_data (4 bytes)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .commands import ChargeState

logger = logging.getLogger(__name__)

VIVO_COMPANY_ID = 0x0837  # 2103
VIVO_FASTPAIR_UUIDS = {0x0837, 0x8486}


def _signed_i8(b: int) -> int:
    return b - 256 if b >= 128 else b


def _normalize_battery(val: int) -> int:
    """Return 0..100 or -1 for invalid/disconnected."""
    s = _signed_i8(val & 0xFF)
    if s < 0 or s > 100:
        return -1
    return s


@dataclass
class BleFastPairInfo:
    """Decoded vivo BLE Fast Pair advertisement."""

    address: str
    rssi: int
    uuid16: int
    model_id: int
    left_battery: int
    right_battery: int
    box_battery: int
    charge_state: ChargeState
    pair_state: int
    base_earbuds_count: int
    mask_data: bytes = b""
    raw_hex: str = ""
    timestamp: float = field(default_factory=time.time)
    parser_version: str = "V1"

    @property
    def left_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.LEFT_CHARGING)

    @property
    def right_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.RIGHT_CHARGING)

    @property
    def box_charging(self) -> bool:
        return bool(self.charge_state & ChargeState.BOX_CHARGING)

    def to_dict(self) -> dict:
        return {
            "address": self.address,
            "rssi": self.rssi,
            "uuid16": f"0x{self.uuid16:04X}",
            "model_id": self.model_id,
            "left_battery": self.left_battery,
            "right_battery": self.right_battery,
            "box_battery": self.box_battery,
            "charge_state": int(self.charge_state),
            "left_charging": self.left_charging,
            "right_charging": self.right_charging,
            "box_charging": self.box_charging,
            "pair_state": self.pair_state,
            "base_earbuds_count": self.base_earbuds_count,
            "raw_hex": self.raw_hex,
            "timestamp": self.timestamp,
            "parser_version": self.parser_version,
        }


def parse_vivo_ble_section(
    section_data: bytes,
    address: str = "",
    rssi: int = 0,
    includes_ad_header: bool = False,
) -> Optional[BleFastPairInfo]:
    """Parse a vivo BLE Fast Pair V1 section (from TwsParserV1).

    If includes_ad_header is True, section_data starts with [ad_len, ad_type, uuid_lo, uuid_hi, ...].
    If includes_ad_header is False (WinRT DataSection format), section_data starts at [uuid_lo, uuid_hi, ...].
    """
    base = 0 if includes_ad_header else -2
    min_len = 22 if includes_ad_header else 20
    if len(section_data) < min_len:
        return None

    def at(offset: int) -> int:
        return section_data[offset + base]

    uuid16 = at(2) | (at(3) << 8)
    if uuid16 not in VIVO_FASTPAIR_UUIDS:
        return None

    flags = at(12)
    pair_state = (flags >> 3) & 0x03
    base_count = flags & 0x07

    box_bat = _normalize_battery(at(13))
    right_bat = _normalize_battery(at(14))
    left_bat = _normalize_battery(at(15))
    charge = ChargeState(at(16) & 0x07)
    model_id = at(17)
    mask_start = 18 + base
    mask_data = bytes(section_data[mask_start : mask_start + 4])

    return BleFastPairInfo(
        address=address,
        rssi=rssi,
        uuid16=uuid16,
        model_id=model_id,
        left_battery=left_bat,
        right_battery=right_bat,
        box_battery=box_bat,
        charge_state=charge,
        pair_state=pair_state,
        base_earbuds_count=base_count,
        mask_data=mask_data,
        raw_hex=section_data.hex(" ").upper(),
        parser_version="V1",
    )


def parse_raw_scan_record(
    scan_record: bytes,
    address: str = "",
    rssi: int = 0,
) -> Optional[BleFastPairInfo]:
    """Walk AD structures in a raw BLE scan record and parse vivo Fast Pair V1."""
    pos = 0
    n = len(scan_record)
    while pos < n:
        ad_len = scan_record[pos]
        if ad_len == 0:
            break
        end = pos + 1 + ad_len
        if end > n:
            break
        ad_type = scan_record[pos + 1]
        if ad_type in (0x16, 0xFF) and ad_len >= 21:
            info = parse_vivo_ble_section(
                scan_record[pos:end],
                address=address,
                rssi=rssi,
                includes_ad_header=True,
            )
            if info is not None:
                return info
        pos = end
    return None


def _format_winrt_bt_address(addr_int: int) -> str:
    return ":".join(f"{(addr_int >> (8 * i)) & 0xFF:02X}" for i in range(5, -1, -1))


class WindowsBleWatcher:
    """Passive Windows 10/11 BLE Advertisement watcher for vivo Fast Pair broadcasts.

    Uses WinRT `BluetoothLEAdvertisementWatcher` (preinstalled winrt packages) so it
    requires zero elevated privileges and never interrupts Classic audio or RFCOMM.
    """

    def __init__(self, on_detected: Optional[Callable[[BleFastPairInfo], None]] = None) -> None:
        self._on_detected = on_detected
        self._watcher = None
        self._token = None
        self._running = False
        self.devices: Dict[str, BleFastPairInfo] = {}
        self.last_error: Optional[str] = None

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> bool:
        if self._running:
            return True
        try:
            from winrt.windows.devices.bluetooth.advertisement import (
                BluetoothLEAdvertisementWatcher,
                BluetoothLEScanningMode,
            )
            from winrt.windows.storage.streams import DataReader
        except Exception as exc:
            self.last_error = f"WinRT BLE unavailable: {exc}"
            logger.warning(self.last_error)
            return False

        try:
            watcher = BluetoothLEAdvertisementWatcher()
            watcher.scanning_mode = BluetoothLEScanningMode.PASSIVE

            def _handle_received(_sender, args) -> None:
                try:
                    addr = _format_winrt_bt_address(args.bluetooth_address)
                    rssi = int(args.raw_signal_strength_in_d_bm)
                    adv = args.advertisement
                    # Inspect raw data sections (0x16 Service Data / 0xFF Manufacturer Data)
                    for section in adv.data_sections:
                        if section.data_type not in (0x16, 0xFF):
                            continue
                        reader = DataReader.from_buffer(section.data)
                        length = reader.unconsumed_buffer_length
                        if length < 20:
                            continue
                        raw = bytes(reader.read_byte() for _ in range(length))
                        info = parse_vivo_ble_section(
                            raw,
                            address=addr,
                            rssi=rssi,
                            includes_ad_header=False,
                        )
                        if info is not None:
                            self.devices[addr] = info
                            if self._on_detected:
                                self._on_detected(info)
                            return
                except Exception as inner_exc:
                    logger.debug("BLE ad parse error: %s", inner_exc)

            self._token = watcher.add_received(_handle_received)
            watcher.start()
            self._watcher = watcher
            self._running = True
            self.last_error = None
            return True
        except Exception as exc:
            self.last_error = f"Failed to start BLE watcher: {exc}"
            logger.warning(self.last_error)
            return False

    def stop(self) -> None:
        if self._watcher is not None:
            try:
                self._watcher.stop()
                if self._token is not None:
                    self._watcher.remove_received(self._token)
            except Exception:
                pass
        self._watcher = None
        self._token = None
        self._running = False

    def snapshot(self, max_age_sec: float = 60.0) -> List[BleFastPairInfo]:
        now = time.time()
        return [
            d for d in self.devices.values()
            if (now - d.timestamp) <= max_age_sec
        ]
