"""Qualcomm GAIA V1/V2 wire protocol framer and streaming parser.

Reverse-engineered from com.vivo.vivotws (v5.0.2.2.20.0):
  - RX state machine: LX1/e;
  - TX frame builder: LX1/c;, LX1/f;, LY1/b;
  - Packet structure: La2/b;, La2/a;, Lw2/b;

Wire format (all multi-byte integers are Big-Endian):
  [0]     0xFF                     SOF (Start of Frame)
  [1]     version                  Protocol version (0x01 default; >= 0x04 supports 16-bit len)
  [2]     flags                    Bit 0 (0x01): XOR checksum; Bit 1 (0x02): 16-bit length ext
  [3]     payload_len              1 byte (or 2 bytes BE if flags & 0x02): len(payload) ONLY
  [4..5]  vendor_id                u16 BE (0x001B = vivo, 0x000A = Qualcomm)
  [6..7]  command_id               u16 BE (bit 15 = 0x8000 ACK flag; bits 14..0 = opcode)
  [8..]   payload                  payload_len bytes (for ACK, payload[0] is GaiaAckStatus)
  [end]   checksum (optional)      XOR of all preceding bytes (present iff flags & 0x01)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import List, Optional

SOF = 0xFF
DEFAULT_VERSION = 0x01
FLAG_CHECKSUM = 0x01
FLAG_LENGTH_EXT = 0x02

ACK_MASK = 0x8000
OPCODE_MASK = 0x7FFF

VENDOR_QUALCOMM = 0x000A
VENDOR_VIVO = 0x001B

CMD_GET_API_VERSION = 0x0300
CMD_REGISTER_NOTIFICATION = 0x4001
CMD_CANCEL_NOTIFICATION = 0x4002
CMD_EVENT_NOTIFICATION = 0x4003

MAX_PAYLOAD_8BIT = 254
MAX_PAYLOAD_16BIT = 65535


class GaiaAckStatus(IntEnum):
    """ACK status byte (payload[0] of an ACK packet, from La2/a;)."""

    SUCCESS = 0x00
    COMMAND_NOT_SUPPORTED = 0x01
    NOT_AUTHENTICATED = 0x02
    INSUFFICIENT_RESOURCES = 0x03
    AUTHENTICATING = 0x04
    INVALID_PARAMETER = 0x05
    INCORRECT_STATE = 0x06
    IN_PROGRESS = 0x07
    UNKNOWN = 0xFF

    @classmethod
    def from_byte(cls, value: int) -> "GaiaAckStatus":
        try:
            return cls(value)
        except ValueError:
            return cls.UNKNOWN


@dataclass(frozen=True)
class GaiaPacket:
    """Decoded GAIA V1/V2 PDU."""

    vendor_id: int
    command_id: int
    payload: bytes = b""
    version: int = DEFAULT_VERSION
    use_checksum: bool = False

    @property
    def is_ack(self) -> bool:
        return bool(self.command_id & ACK_MASK)

    @property
    def opcode(self) -> int:
        return self.command_id & OPCODE_MASK

    @property
    def is_notification(self) -> bool:
        return not self.is_ack and self.opcode == CMD_EVENT_NOTIFICATION

    @property
    def ack_status(self) -> Optional[GaiaAckStatus]:
        if not self.is_ack or not self.payload:
            return None
        return GaiaAckStatus.from_byte(self.payload[0])

    @property
    def ack_data(self) -> bytes:
        """Payload bytes following the 1-byte ACK status."""
        if not self.is_ack:
            return self.payload
        return self.payload[1:]

    @property
    def notification_event_id(self) -> Optional[int]:
        if not self.is_notification or not self.payload:
            return None
        return self.payload[0]

    def to_bytes(self) -> bytes:
        """Encode packet to raw GAIA V1/V2 wire bytes (matches LX1/c; & LX1/f;)."""
        payload_len = len(self.payload)
        flags = 0
        version = self.version

        if self.use_checksum:
            flags |= FLAG_CHECKSUM

        if payload_len > MAX_PAYLOAD_8BIT:
            if version < 4:
                version = 4
            if payload_len > MAX_PAYLOAD_16BIT:
                raise ValueError(f"GAIA payload too large: {payload_len} > {MAX_PAYLOAD_16BIT}")
            flags |= FLAG_LENGTH_EXT

        buf = bytearray()
        buf.append(SOF)
        buf.append(version & 0xFF)
        buf.append(flags & 0xFF)
        if flags & FLAG_LENGTH_EXT:
            buf.append((payload_len >> 8) & 0xFF)
            buf.append(payload_len & 0xFF)
        else:
            buf.append(payload_len & 0xFF)

        buf.append((self.vendor_id >> 8) & 0xFF)
        buf.append(self.vendor_id & 0xFF)
        buf.append((self.command_id >> 8) & 0xFF)
        buf.append(self.command_id & 0xFF)
        buf.extend(self.payload)

        if flags & FLAG_CHECKSUM:
            xor = 0
            for b in buf:
                xor ^= b
            buf.append(xor & 0xFF)

        return bytes(buf)

    def make_ack(self, status: GaiaAckStatus = GaiaAckStatus.SUCCESS, data: bytes = b"") -> "GaiaPacket":
        """Create an ACK packet responding to this command."""
        return GaiaPacket(
            vendor_id=self.vendor_id,
            command_id=self.opcode | ACK_MASK,
            payload=bytes([int(status)]) + data,
            version=self.version,
            use_checksum=self.use_checksum,
        )

    def hex_str(self) -> str:
        return self.to_bytes().hex(" ").upper()


def compute_xor_checksum(frame_without_checksum: bytes) -> int:
    xor = 0
    for b in frame_without_checksum:
        xor ^= b
    return xor & 0xFF


class GaiaStreamParser:
    """Incremental byte-stream parser for GAIA V1/V2 frames (matches LX1/e;).

    Handles arbitrary TCP/RFCOMM chunk fragmentation, coalesced frames,
    resynchronization on corrupt bytes, optional XOR checksums, and V4 16-bit lengths.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.checksum_errors: int = 0
        self.dropped_bytes: int = 0

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> List[GaiaPacket]:
        """Feed incoming RFCOMM bytes and return any complete decoded packets."""
        if not data:
            return []
        self._buf.extend(data)
        packets: List[GaiaPacket] = []

        while self._buf:
            # Resync to SOF (0xFF)
            sof_idx = self._buf.find(SOF)
            if sof_idx == -1:
                self.dropped_bytes += len(self._buf)
                self._buf.clear()
                break
            if sof_idx > 0:
                self.dropped_bytes += sof_idx
                del self._buf[:sof_idx]

            # Minimum header before length: SOF(1) + version(1) + flags(1) + len(1) = 4
            if len(self._buf) < 4:
                break

            version = self._buf[1]
            flags = self._buf[2]
            has_checksum = bool(flags & FLAG_CHECKSUM)
            has_len_ext = bool(flags & FLAG_LENGTH_EXT)

            if has_len_ext:
                if len(self._buf) < 5:
                    break
                payload_len = (self._buf[3] << 8) | self._buf[4]
                pdu_offset = 5
            else:
                payload_len = self._buf[3]
                pdu_offset = 4

            # PDU body is vendor(2) + command(2) + payload(payload_len)
            total_len = pdu_offset + 4 + payload_len + (1 if has_checksum else 0)
            if len(self._buf) < total_len:
                break

            frame = bytes(self._buf[:total_len])
            if has_checksum:
                expected = compute_xor_checksum(frame[:-1])
                actual = frame[-1]
                if expected != actual:
                    # Bad checksum: drop this SOF byte and try to resync on next 0xFF
                    self.checksum_errors += 1
                    del self._buf[0]
                    continue

            vendor_id = (frame[pdu_offset] << 8) | frame[pdu_offset + 1]
            command_id = (frame[pdu_offset + 2] << 8) | frame[pdu_offset + 3]
            payload = frame[pdu_offset + 4 : pdu_offset + 4 + payload_len]

            packets.append(
                GaiaPacket(
                    vendor_id=vendor_id,
                    command_id=command_id,
                    payload=payload,
                    version=version,
                    use_checksum=has_checksum,
                )
            )
            del self._buf[:total_len]

        return packets
