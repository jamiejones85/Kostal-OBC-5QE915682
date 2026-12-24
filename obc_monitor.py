#!/usr/bin/env python3
"""Live CAN + UDS/DTC monitor for VW/Kostal MQB single-phase OBC (5QE915682).

Stdlib-only. Uses the workspace's slcan.py driver and protocol tables extracted
from FL_5QE915682_4531_OBC (Renesas RH850, SW 4531) and verified against live
5QE915682AF (TriCore TC1782N-320, SW 4013) bench captures.

Examples:
  ./obc_monitor.py
  ./obc_monitor.py --port /dev/cu.usbmodem31101 --uds-interval 2.0 --log run.jsonl
  ./obc_monitor.py --no-uds --plain
  ./obc_monitor.py --replay capture.json --plain
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import datetime
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

from slcan import Slcan

# Optional VAG DTC label table (dtc/ subfolder). Falls back to no-op if absent.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "dtc"))
    import dtc_labels as _dtc_labels

    def dtc_label(code: str) -> str:
        """Human-readable label for a DTC (obc form 'C11B8-49' or packed). '' if unknown."""
        return _dtc_labels.label(code)
except Exception:
    def dtc_label(code: str) -> str:
        return ""

# ---------------------------------------------------------------------------
# Protocol constants (verified against RENESAS_CHARGE_PROTOCOL.md & capture.json)
# ---------------------------------------------------------------------------
WAKE_FRAME = (0x570, bytes([0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]))
UDS_TX_ID = 0x744
UDS_RX_ID = 0x7AE

# AUTOSAR E2E Profile 2 (CRC8H2F: poly 0x2F, init 0xFF, xorout 0xFF)
# DataID lists indexed by alive counter (frame[1] & 0x0F).
E2E_DATA_IDS: dict[int, list[int]] = {
    # OBC TX frames (live-verified on capture.json)
    0x566: [0x13, 0xE5, 0x07, 0xDD, 0x94, 0x9B, 0x93, 0x33, 0x70, 0x1A, 0x9A, 0xB5, 0xEA, 0x04, 0x7E, 0xD4],
    0x564: [0x24] * 16,
    0x67E: [0x25] * 16,
    # Vehicle -> OBC E2E-protected RX frames (SG 0..14 from obc_pflash.bin)
    0x040: [0x40] * 16,
    0x097: [0x3C, 0x54, 0xCF, 0xA3, 0x81, 0x93, 0x0B, 0xC7, 0x3E, 0xDF, 0x1C, 0xB0, 0xA7, 0x25, 0xD3, 0xD8],
    0x3AA: [0x6B, 0x3E, 0x4D, 0x9D, 0xF2, 0xB9, 0xBE, 0xE8, 0x2D, 0x20, 0x38, 0x36, 0x61, 0x17, 0x78, 0xA1],
    0x124: [0x12, 0x7E, 0x34, 0x16, 0x25, 0x8F, 0x8E, 0x35, 0xBA, 0x7F, 0xEA, 0x59, 0x4C, 0xF0, 0x88, 0x15],
    0x6A3: [0xC1, 0x8B, 0x38, 0xA8, 0xA4, 0x27, 0xEB, 0xC8, 0xEF, 0x05, 0x9A, 0xBB, 0x39, 0xF7, 0x80, 0xA7],
    0x489: [0x7A, 0x13, 0xF4, 0xE5, 0xC9, 0x07, 0x21, 0xDD, 0x6F, 0x94, 0x63, 0x9B, 0xD2, 0x93, 0x42, 0x33],
    0x09C: [0x04, 0x4C, 0x86, 0xAC, 0x03, 0x0D, 0xB9, 0xB3, 0xBD, 0x13, 0x62, 0xAB, 0x26, 0x36, 0x23, 0xEB],
    0x3AF: [0x94, 0x6A, 0xB5, 0x38, 0x8A, 0xB4, 0xAB, 0x27, 0xCB, 0x22, 0x88, 0xEF, 0xA3, 0xE1, 0xD0, 0xBB],
    0x0FD: [0xB4, 0xEF, 0xF8, 0x49, 0x1E, 0xE5, 0xC2, 0xC0, 0x97, 0x19, 0x3C, 0xC9, 0xF1, 0x98, 0xD6, 0x61],
    0x3C0: [0xC3] * 16,  # DLC 4
    0x3A6: [0xB6, 0x1C, 0xC1, 0x23, 0x6D, 0x8B, 0x0C, 0x51, 0x38, 0x32, 0x24, 0xA8, 0x3F, 0x3A, 0xA4, 0x02],
    0x0A8: [0x52, 0x8C, 0x50, 0xEE, 0x4F, 0xA6, 0xCC, 0xCF, 0x7D, 0x2F, 0x98, 0x6B, 0x27, 0x41, 0x9F, 0x93],
    0x3BE: [0x1F, 0x28, 0xC6, 0x85, 0xE6, 0xF8, 0xB0, 0x19, 0x5B, 0x64, 0x35, 0x21, 0xE4, 0xF7, 0x9C, 0x24],
    0x641: [0x47] * 16,
    0x187: [0x7F, 0xED, 0x17, 0xC2, 0x7C, 0xEB, 0x44, 0x21, 0x01, 0xFA, 0xDB, 0x15, 0x4A, 0x6B, 0x23, 0x05],
}

# Expected DLCs for E2E RX frames (default 8 if omitted)
EXPECTED_DLC: dict[int, int] = {
    0x3C0: 4,
}

# CanMon timeout thresholds (0x033A34 @ 10 ms tick: 51/101/201/501 ticks -> ms)
CANMON_TIMEOUT_MS: dict[int, int] = {
    # E2E-protected RX frames
    0x124: 510,
    0x09C: 510,
    0x3AA: 1010,
    0x3AF: 1010,
    0x489: 1010,
    0x0FD: 2010,
    0x3C0: 2010,
    0x3BE: 2010,
    0x187: 2010,
    0x641: 5010,
    0x6A3: 5010,
    # Additional supervised RX frames
    0x3D6: 1010,
    0x3DB: 1010,
    0x3DD: 1010,
    0x3DE: 1010,
    0x365: 2010,
    0x391: 2010,
    0x521: 2010,
    0x5F0: 2010,
    0x131: 5010,
    0x569: 5010,
    0x585: 5010,
    0x5E7: 5010,
    0x5EA: 5010,
    0x643: 5010,
    0x6B7: 5010,
    0x6BB: 5010,
    0x1A55552B: 5010,
}

KEY_VEHICLE_RX_IDS = (0x3A6, 0x097, 0x124, 0x3AF, 0x3C0, 0x0FD, 0x040, 0x187, 0x3AA, 0x3BE)
OBC_TX_IDS = (0x566, 0x564, 0x565, 0x67E, 0x38B, 0x594)

STATE_566_B3: dict[int, str] = {
    0x01: "STANDBY",
    0x02: "SHUTDOWN",
    0x21: "STARTUP",
    0x25: "RAMP-UP",
    0x26: "STEADY",
}

ID_DIDS: list[tuple[int, str]] = [
    (0xF187, "VW Part No"),
    (0xF189, "SW Version"),
    (0xF191, "HW Part No"),
    (0xF197, "ECU Name"),
    (0xF19E, "ASAM/ODX"),
]

# Names are the VW/ediag "C6 High-Voltage Battery Charger > 08 Live Data"
# parameter names, mapped DID<->name by capturing ediag's 22<DID> read order
# with a read-only CAN sniff and pairing it against the on-screen list order
# (the two orders were confirmed identical on the bus). Full 79-DID catalogue:
# did/vag_obc_live_dids.json.
LIVE_DIDS: list[tuple[int, str]] = [
    (0x0286, "Voltage Terminal 30"),
    (0x15D8, "Temperature Battery Charger System Board"),
    (0x15D1, "Current Voltage Protection"),
    (0x15D2, "Warning Status Battery Charger"),
    (0x15D4, "AC Network Frequency"),
    (0x15D6, "Power Efficiency"),
    (0x15DF, "Error Status Battery Charger"),
    (0x1DA0, "Act. Charger Operating Condition"),
    (0x1DA4, "Function Limitation Charging Due To Temp. Charge Unit"),
    (0x1DA7, "HV Charger - Current Output Voltage"),
    (0x1DA9, "AC Line Voltage, Actual Val"),
    (0x1DD0, "HV Battery Charge State"),
    (0x1DD1, "SOC Limits, Set By Customer"),
    (0x1DD2, "Spec. Mode, Load Mgmnt."),
    (0x1DDA, "Power Outlet A For Battery Charging"),
    (0x1DDB, "Power Outlet B For Battery Charging"),
    (0x1DE6, "Values From Battery Mgmt System"),
    (0x1DE8, "Statistics Of Power Outlet A For Battery Charging"),
    (0x1DF1, "Control Signal DC Charge"),
]

DTC_STATUS_BITS: list[tuple[int, str]] = [
    (0x01, "TF"),
    (0x02, "TFTOC"),
    (0x04, "PDTC"),
    (0x08, "CDTC"),
    (0x10, "TNCSLC"),
    (0x20, "TFSLC"),
    (0x40, "TNCTOC"),
    (0x80, "WIR"),
]

# Precomputed CRC8H2F lookup table (poly 0x2F)
_CRC8H2F_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = ((_c << 1) ^ 0x2F) & 0xFF if (_c & 0x80) else (_c << 1) & 0xFF
    _CRC8H2F_TABLE.append(_c)


def crc8h2f(data_bytes: bytes | list[int]) -> int:
    """Compute AUTOSAR E2E CRC-8-H2F (poly 0x2F, init 0xFF, xorout 0xFF)."""
    crc = 0xFF
    for b in data_bytes:
        crc = _CRC8H2F_TABLE[crc ^ (b & 0xFF)]
    return crc ^ 0xFF


def get_bits_le(data: bytes, start_bit: int, bit_len: int) -> int:
    """Extract unsigned little-endian (Intel) bitfield."""
    val = int.from_bytes(data, "little")
    return (val >> start_bit) & ((1 << bit_len) - 1)


def check_e2e(cid: int, data: bytes) -> Optional[tuple[bool, int, int, int]]:
    """Return (ok, rx_crc, expected_crc, bz) if cid is E2E-protected, else None."""
    did_list = E2E_DATA_IDS.get(cid)
    if did_list is None or len(data) < 2:
        return None
    bz = data[1] & 0x0F
    exp = crc8h2f(bytes(data[1:]) + bytes([did_list[bz]]))
    return (exp == data[0], data[0], exp, bz)


def decode_dtc_code(raw3: bytes) -> str:
    """Format 3-byte ISO 14229 / VW DTC into P/C/B/Uxxxx-xx."""
    prefix = "PCBU"[raw3[0] >> 6]
    return f"{prefix}{(raw3[0] >> 4) & 3:X}{raw3[0] & 0xF:X}{raw3[1]:02X}-{raw3[2]:02X}"


def decode_dtc_flags(status: int) -> str:
    """Decode ISO 14229 DTC status byte into compact flag names."""
    flags = [name for bit, name in DTC_STATUS_BITS if status & bit]
    return ",".join(flags) if flags else "-"


def parse_dtc_response(payload: bytes) -> list[tuple[str, int, bytes]]:
    """Parse UDS 0x59 0x02 <availMask> <DTC(3) status(1)>... response."""
    if not payload or len(payload) < 3 or payload[0] != 0x59 or payload[1] != 0x02:
        return []
    out: list[tuple[str, int, bytes]] = []
    for i in range(3, len(payload) - 3, 4):
        raw3 = bytes(payload[i : i + 3])
        status = payload[i + 3]
        out.append((decode_dtc_code(raw3), status, raw3))
    return out


def format_did_0286(raw: bytes) -> tuple[str, str]:
    """DID 0x0286: firmware (FUN_000747b0) returns (255 - internal), where
    internal = *( *0x038130 + 0x79 ).  This is NOT a linear KL30 0.1 V/bit
    voltage (the earlier assumption); the complement + indexed source rule that
    out, and no ODX/A2L is available to name the real units.  Show raw only."""
    if not raw:
        return "-", ""
    b = raw[0]
    return f"0x{b:02X} ({b})", "fw:255-internal src[*0x38130+0x79]; units unknown"


def format_did_15d8(raw: bytes) -> tuple[str, str]:
    """DID 0x15D8: firmware (FUN_00075a74) remaps byte @0xFEBD0460 ->
    raw in [75..100] : (raw-75)*10 ; internal==0 : 0xFE ; else 0xFF.
    This is NOT 'raw - 40 degC' (the earlier assumption).  Show raw + transform."""
    if not raw:
        return "-", ""
    b = raw[0]
    if b == 0xFE:
        note = "sentinel: internal==0"
    elif b == 0xFF:
        note = "sentinel: out-of-range"
    elif b <= 250 and b % 10 == 0:
        note = f"(raw-75)*10 -> internal={b // 10 + 75}"
    else:
        note = "fw-encoded @0xFEBD0460"
    return f"0x{b:02X} ({b})", note


def decode_did_value(did: int, raw: bytes) -> tuple[str, str]:
    """Return (formatted_value, status_note) for a UDS DID payload."""
    if did == 0x0286:
        return format_did_0286(raw)
    if did == 0x15D8:
        return format_did_15d8(raw)
    if did in (0xF187, 0xF189, 0xF191, 0xF197, 0xF19E):
        text = raw.decode("ascii", errors="replace").strip("\x00 ")
        return (text if text else raw.hex(" ")), ""
    return raw.hex(" "), ""


# ---------------------------------------------------------------------------
# CAN frame decoders
# ---------------------------------------------------------------------------
def decode_566(data: bytes) -> str:
    if len(data) < 8:
        return f"short ({len(data)}B)"
    b3 = data[3]
    state = STATE_566_B3.get(b3)
    if state is None:
        pwr = "PWR+" if (b3 & 0x20) else "PWR-"
        state = f"UNK({pwr},ph{b3 & 0x0F})"
    en = data[6]
    en_s = "ACTIVE" if en == 0x19 else ("IDLE" if en == 0x00 else f"0x{en:02X}")
    f07b = get_bits_le(data, 17, 9)
    f07f = get_bits_le(data, 29, 3)
    f09f = get_bits_le(data, 32, 2)
    f09b = get_bits_le(data, 34, 10)
    f08f = get_bits_le(data, 44, 10)
    f069 = get_bits_le(data, 54, 10)
    return (
        f"state=0x{b3:02X}({state}) en=0x{en:02X}({en_s}) "
        f"07B=0x{f07b:03X} 07F={f07f} 09F={f09f} "
        f"09B=0x{f09b:03X} 08F=0x{f08f:03X} 069=0x{f069:03X}"
    )


def decode_564(data: bytes) -> str:
    if len(data) < 8:
        return f"short ({len(data)}B)"
    is_sna = data[2:8] == bytes([0xFF, 0xFE, 0xFB, 0x0F, 0xFF, 0xFE])
    f090 = get_bits_le(data, 24, 7)
    f07e = get_bits_le(data, 31, 1)
    f07a = get_bits_le(data, 54, 10)
    if is_sna:
        return f"SNA/idle (090=0x{f090:02X} 07E={f07e} 07A=0x{f07a:03X})"
    b23 = int.from_bytes(data[2:4], "little")
    b45 = int.from_bytes(data[4:6], "little")
    return (
        f"b2:3=0x{b23:04X} b4:5=0x{b45:04X} b6=0x{data[6]:02X}({data[6]}) "
        f"b7=0x{data[7]:02X} 090=0x{f090:02X} 07E={f07e} 07A=0x{f07a:03X}"
    )


def decode_565(data: bytes) -> str:
    if len(data) < 8:
        return f"short ({len(data)}B)"
    f091 = get_bits_le(data, 12, 9)
    f075 = get_bits_le(data, 30, 9)
    f07c = get_bits_le(data, 56, 5)
    f074 = get_bits_le(data, 61, 1)
    f06d = get_bits_le(data, 62, 1)
    f06f = get_bits_le(data, 63, 1)
    return (
        f"091=0x{f091:03X} 075=0x{f075:03X} 07C=0x{f07c:02X} "
        f"flags[74={f074},6D={f06d},6F={f06f}]"
    )


def decode_vehicle_rx(cid: int, data: bytes) -> str:
    if cid == 0x3A6 and len(data) >= 8:
        req = any(data[2:])
        f0e0 = get_bits_le(data, 32, 2)
        f10f = get_bits_le(data, 24, 8)
        return f"req={'ON' if req else 'OFF'} b2=0x{data[2]:02X} 10F=0x{f10f:02X} 0E0={f0e0}"
    if cid == 0x097 and len(data) >= 8:
        f04e = get_bits_le(data, 12, 12)
        f04d = get_bits_le(data, 24, 12)
        f04c = get_bits_le(data, 36, 3)
        f03d = get_bits_le(data, 42, 7)
        return f"04E=0x{f04e:03X} 04D=0x{f04d:03X} 04C={f04c} 03D=0x{f03d:02X}"
    if cid == 0x124 and len(data) >= 8:
        w0 = get_bits_le(data, 12, 10)
        w1 = get_bits_le(data, 22, 10)
        w2 = get_bits_le(data, 32, 10)
        w3 = get_bits_le(data, 42, 10)
        f05f = get_bits_le(data, 53, 11)
        return f"w=[0x{w0:03X},0x{w1:03X},0x{w2:03X},0x{w3:03X}] 05F=0x{f05f:03X}"
    if cid == 0x3AF and len(data) >= 8:
        f07c = get_bits_le(data, 12, 8)
        f07e = get_bits_le(data, 20, 10)
        f079 = get_bits_le(data, 30, 5)
        f081 = get_bits_le(data, 35, 8)
        return f"07C=0x{f07c:02X} 07E=0x{f07e:03X} 079={f079} 081=0x{f081:02X}"
    if cid == 0x3C0 and len(data) >= 4:
        b2 = data[2]
        b3 = data[3]
        return f"term_b2=0x{b2:02X}({b2:08b}) term_b3=0x{b3:02X}({b3:08b})"
    if cid == 0x0FD and len(data) >= 8:
        f069 = get_bits_le(data, 12, 10)
        f09a = get_bits_le(data, 32, 16)
        return f"069=0x{f069:03X} 09A=0x{f09a:04X}"
    if cid == 0x040 and len(data) >= 8:
        f010 = get_bits_le(data, 12, 4)
        return f"b1hi={f010} b2=0x{data[2]:02X} b3=0x{data[3]:02X}"
    if cid == 0x187 and len(data) >= 8:
        f0ca = get_bits_le(data, 32, 16)
        f0dd = get_bits_le(data, 55, 9)
        return f"0CA=0x{f0ca:04X} 0DD=0x{f0dd:03X}"
    return data.hex(" ")


# ---------------------------------------------------------------------------
# Per-ID tracking state
# ---------------------------------------------------------------------------
@dataclasses.dataclass
class FrameStats:
    cid: int
    ext: bool = False
    count: int = 0
    last_data: bytes = b""
    last_ts: float = 0.0
    first_ts: float = 0.0
    times: collections.deque = dataclasses.field(default_factory=lambda: collections.deque(maxlen=64))
    e2e_ok: int = 0
    e2e_err: int = 0
    last_e2e_ok: Optional[bool] = None
    last_bz: Optional[int] = None
    bz_skips: int = 0
    dlc_mismatch: int = 0

    def rate_hz(self, now: float) -> float:
        if len(self.times) < 2:
            return 0.0
        dt = self.times[-1] - self.times[0]
        if dt <= 0:
            return 0.0
        return (len(self.times) - 1) / dt

    def age_ms(self, now: float) -> float:
        if self.count == 0:
            return float("inf")
        return max(0.0, (now - self.last_ts) * 1000.0)


@dataclasses.dataclass
class DidState:
    did: int
    label: str
    raw: bytes = b""
    prev_raw: bytes = b""
    changed: bool = False
    last_ts: float = 0.0
    err: str = ""


class JsonlLogger:
    def __init__(self, path: Optional[str]):
        self.fp = open(path, "a", encoding="utf-8") if path else None

    def write(self, event: str, **fields: Any) -> None:
        if not self.fp:
            return
        rec = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        self.fp.write(json.dumps(rec) + "\n")
        self.fp.flush()

    def close(self) -> None:
        if self.fp:
            self.fp.close()
            self.fp = None


# ---------------------------------------------------------------------------
# Monitor core (works for both live Slcan and offline capture.json replay)
# ---------------------------------------------------------------------------
class ObcMonitor:
    def __init__(
        self,
        *,
        bus: Any = None,
        send_wake: bool = True,
        uds_enabled: bool = True,
        uds_interval: float = 2.0,
        dtc_mask: int = 0xFF,
        refresh: float = 0.25,
        plain: bool = False,
        logger: Optional[JsonlLogger] = None,
    ):
        self.bus = bus
        self.send_wake = send_wake
        self.uds_enabled = uds_enabled
        self.uds_interval = uds_interval
        self.dtc_mask = dtc_mask
        self.refresh = refresh
        self.plain = plain
        self.logger = logger or JsonlLogger(None)

        self.stats: dict[int, FrameStats] = {}
        self.ecu_ids: dict[int, str] = {}
        self.live_dids: dict[int, DidState] = {d: DidState(d, lbl) for d, lbl in LIVE_DIDS}
        self.dtcs: dict[str, int] = {}
        self.dtc_raw: dict[str, bytes] = {}
        self.dtc_events: collections.deque[str] = collections.deque(maxlen=8)
        self.last_dtc_poll: float = 0.0
        self.last_dtc_err: str = ""
        self.last_uds_round: float = 0.0
        self.uds_polls: int = 0
        self.next_wake: float = 0.0
        self.last_state_566: Optional[int] = None
        self.state_events: collections.deque[str] = collections.deque(maxlen=6)
        self.now_fn: Callable[[], float] = time.monotonic

    def _ts_str(self) -> str:
        return datetime.datetime.now().strftime("%H:%M:%S")

    def process_frame(self, cid: int, data: bytes, ext: bool = False, ts: Optional[float] = None) -> None:
        now = self.now_fn() if ts is None else ts
        st = self.stats.get(cid)
        if st is None:
            st = FrameStats(cid=cid, ext=ext, first_ts=now)
            self.stats[cid] = st
        st.count += 1
        st.last_data = bytes(data)
        st.last_ts = now
        st.ext = ext
        st.times.append(now)

        exp_dlc = EXPECTED_DLC.get(cid)
        if exp_dlc is not None and len(data) != exp_dlc:
            st.dlc_mismatch += 1

        e2e = check_e2e(cid, data)
        if e2e is not None:
            ok, rx_crc, exp_crc, bz = e2e
            st.last_e2e_ok = ok
            if ok:
                st.e2e_ok += 1
            else:
                st.e2e_err += 1
                self.logger.write(
                    "e2e_error",
                    id=f"0x{cid:03X}",
                    data=data.hex(),
                    rx_crc=f"0x{rx_crc:02X}",
                    exp_crc=f"0x{exp_crc:02X}",
                    bz=bz,
                )
            if st.last_bz is not None and bz != st.last_bz:
                delta = (bz - st.last_bz) & 0x0F
                if delta > 1:
                    st.bz_skips += 1
            st.last_bz = bz

        if cid == 0x566 and len(data) >= 8:
            b3 = data[3]
            if b3 != self.last_state_566:
                old_s = f"0x{self.last_state_566:02X}" if self.last_state_566 is not None else "init"
                name = STATE_566_B3.get(b3, "UNK")
                msg = f"[{self._ts_str()}] 0x566 state {old_s} -> 0x{b3:02X} ({name}) en=0x{data[6]:02X}"
                self.state_events.appendleft(msg)
                self.logger.write("state_change", old=old_s, new=f"0x{b3:02X}", name=name, en=f"0x{data[6]:02X}")
                self.last_state_566 = b3

        self.logger.write("frame", id=f"0x{cid:X}", ext=ext, data=data.hex())

    def maybe_wake(self) -> None:
        if not self.bus or not self.send_wake:
            return
        now = self.now_fn()
        if now >= self.next_wake:
            self.bus.send(*WAKE_FRAME)
            self.next_wake = now + 1.0

    def pump_once(self, timeout: float = 0.005) -> Optional[tuple[int, bytes, bool]]:
        self.maybe_wake()
        if not self.bus:
            return None
        f = self.bus.recv(timeout)
        if f:
            cid, data, ext = f
            self.process_frame(cid, data, ext)
            return f
        return None

    # --- ISO-TP / UDS client (pumps monitor frames while waiting) ---
    @staticmethod
    def _single_frame(req: bytes) -> bytes:
        return (bytes([len(req)]) + req).ljust(8, b"\x55")

    def uds_request(
        self,
        req: bytes,
        timeout: float = 0.6,
        tx_id: int = UDS_TX_ID,
        rx_id: int = UDS_RX_ID,
    ) -> Optional[bytes]:
        if not self.bus:
            return None
        self.bus.send(tx_id, self._single_frame(req))
        deadline = self.now_fn() + timeout
        buf = bytearray()
        total: Optional[int] = None
        next_sn = 1

        while self.now_fn() < deadline:
            f = self.pump_once(0.004)
            if not f or f[0] != rx_id or len(f[1]) < 2:
                continue
            d = f[1]
            pci = d[0] >> 4
            if pci == 0:  # Single Frame
                length = d[0] & 0x0F
                payload = bytes(d[1 : 1 + length])
                if len(payload) >= 3 and payload[0] == 0x7F and payload[2] == 0x78:
                    # NRC 0x78 ResponsePending -> extend wait window
                    deadline = self.now_fn() + 3.0
                    continue
                return payload
            if pci == 1:  # First Frame
                total = ((d[0] & 0x0F) << 8) | d[1]
                buf = bytearray(d[2:])
                next_sn = 1
                self.bus.send(tx_id, b"\x30\x00\x00\x55\x55\x55\x55\x55")
                deadline = self.now_fn() + 2.0
            elif pci == 2 and total is not None:  # Consecutive Frame
                sn = d[0] & 0x0F
                if sn != (next_sn & 0x0F):
                    return None
                next_sn = (next_sn + 1) & 0x0F
                buf.extend(d[1:])
                deadline = self.now_fn() + 1.0
                if len(buf) >= total:
                    return bytes(buf[:total])
        return None

    def read_ecu_ids(self) -> None:
        if not self.uds_enabled or not self.bus:
            return
        for did, label in ID_DIDS:
            req = bytes([0x22, did >> 8, did & 0xFF])
            resp = self.uds_request(req, timeout=0.5)
            if resp and len(resp) >= 3 and resp[0] == 0x62 and resp[1:3] == req[1:3]:
                val, _ = decode_did_value(did, resp[3:])
                self.ecu_ids[did] = val
                self.logger.write("ecu_id", did=f"0x{did:04X}", label=label, value=val)
            elif resp and resp[0] == 0x7F and len(resp) >= 3:
                self.ecu_ids[did] = f"NRC 0x{resp[2]:02X}"

    def clear_dtcs(self) -> Optional[str]:
        if not self.bus:
            return "no bus"
        resp = self.uds_request(bytes([0x14, 0xFF, 0xFF, 0xFF]), timeout=2.0)
        if resp and resp[0] == 0x54:
            self.dtcs.clear()
            self.dtc_raw.clear()
            msg = f"[{self._ts_str()}] Cleared DTCs (UDS 14 FF FF FF -> 54)"
            self.dtc_events.appendleft(msg)
            self.logger.write("dtc_clear", ok=True)
            return None
        err = f"NRC 0x{resp[2]:02X}" if resp and len(resp) >= 3 and resp[0] == 0x7F else "no reply"
        self.logger.write("dtc_clear", ok=False, error=err)
        return err

    def update_dtcs(self, dtc_list: list[tuple[str, int, bytes]]) -> None:
        now = self.now_fn()
        self.last_dtc_poll = now
        self.last_dtc_err = ""
        new_map = {code: status for code, status, _ in dtc_list}
        raw_map = {code: raw for code, _, raw in dtc_list}

        for code, status in new_map.items():
            prev = self.dtcs.get(code)
            if prev is None:
                _lbl = dtc_label(code)
                ev = f"[{self._ts_str()}] NEW DTC {code} (0x{status:02X}: {decode_dtc_flags(status)})" + (f" {_lbl}" if _lbl else "")
                self.dtc_events.appendleft(ev)
                self.logger.write("dtc_new", code=code, status=f"0x{status:02X}", flags=decode_dtc_flags(status))
            elif prev != status:
                ev = f"[{self._ts_str()}] CHG DTC {code} 0x{prev:02X}->0x{status:02X} ({decode_dtc_flags(status)})"
                self.dtc_events.appendleft(ev)
                self.logger.write("dtc_change", code=code, old=f"0x{prev:02X}", new=f"0x{status:02X}")
        for code in list(self.dtcs):
            if code not in new_map:
                ev = f"[{self._ts_str()}] CLEARED DTC {code}"
                self.dtc_events.appendleft(ev)
                self.logger.write("dtc_cleared", code=code)
        self.dtcs = new_map
        self.dtc_raw = raw_map

    def poll_uds_cycle(self) -> None:
        if not self.uds_enabled or not self.bus:
            return
        self.uds_polls += 1
        self.last_uds_round = self.now_fn()

        # 1. Read DTCs (UDS 19 02 <mask>)
        req_dtc = bytes([0x19, 0x02, self.dtc_mask & 0xFF])
        resp = self.uds_request(req_dtc, timeout=1.5)
        if resp and resp[0] == 0x59:
            self.update_dtcs(parse_dtc_response(resp))
        elif resp and len(resp) >= 3 and resp[0] == 0x7F:
            self.last_dtc_err = f"NRC 0x{resp[2]:02X}"
        else:
            self.last_dtc_err = "no reply"

        # 2. Poll live DIDs
        for did, _label in LIVE_DIDS:
            ds = self.live_dids[did]
            req = bytes([0x22, did >> 8, did & 0xFF])
            p = self.uds_request(req, timeout=0.25)
            if p and len(p) >= 3 and p[0] == 0x62 and p[1:3] == req[1:3]:
                raw = bytes(p[3:])
                ds.prev_raw = ds.raw
                ds.changed = bool(ds.raw) and (raw != ds.raw)
                ds.raw = raw
                ds.last_ts = self.now_fn()
                ds.err = ""
                if ds.changed:
                    val, note = decode_did_value(did, raw)
                    self.logger.write("did_change", did=f"0x{did:04X}", value=val, note=note, raw=raw.hex())
            elif p and len(p) >= 3 and p[0] == 0x7F:
                ds.err = f"NRC 0x{p[2]:02X}"
            else:
                ds.err = "no reply"

    # --- Dashboard rendering ---
    def render(self, now: Optional[float] = None, header_note: str = "") -> str:
        now = self.now_fn() if now is None else now
        lines: list[str] = []
        title = "Kostal OBC 5QE915682 Live Monitor"
        if header_note:
            title += f"  [{header_note}]"
        lines.append(f"{title}  ({self._ts_str()})")
        if self.ecu_ids:
            id_parts = []
            for did, lbl in ID_DIDS:
                if did in self.ecu_ids:
                    id_parts.append(f"{lbl}: {self.ecu_ids[did]}")
            lines.append("ECU: " + " | ".join(id_parts))
        lines.append("-" * 98)

        # OBC TX frames
        lines.append("OBC TX FRAMES:")
        for cid in OBC_TX_IDS:
            st = self.stats.get(cid)
            if not st:
                lines.append(f"  0x{cid:03X}: (not seen)")
                continue
            hz = st.rate_hz(now)
            age = st.age_ms(now)
            e2e_s = ""
            if cid in E2E_DATA_IDS:
                e2e_s = f"E2E {st.e2e_ok}/{st.e2e_ok + st.e2e_err}"
                if st.bz_skips:
                    e2e_s += f" skip:{st.bz_skips}"
                if st.last_bz is not None:
                    e2e_s += f" bz:{st.last_bz:X}"
            else:
                e2e_s = "E2E -       "
            extra = ""
            if cid == 0x566:
                extra = decode_566(st.last_data)
            elif cid == 0x564:
                extra = decode_564(st.last_data)
            elif cid == 0x565:
                extra = decode_565(st.last_data)
            lines.append(
                f"  0x{cid:03X}  {st.count:5d} {hz:5.1f}Hz {age:6.0f}ms  "
                f"{st.last_data.hex(' '):<23}  {e2e_s:<18} {extra}"
            )

        # Vehicle RX & CanMon timeouts
        seen_rx = [cid for cid in KEY_VEHICLE_RX_IDS if cid in self.stats]
        other_std = sorted(
            cid for cid, st in self.stats.items()
            if not st.ext and cid not in OBC_TX_IDS and cid not in KEY_VEHICLE_RX_IDS and cid != UDS_RX_ID
        )
        other_ext = sorted(cid for cid, st in self.stats.items() if st.ext)

        if seen_rx or self.uds_enabled:
            lines.append("")
            lines.append("VEHICLE RX / CANMON SUPERVISION:")
            for cid in KEY_VEHICLE_RX_IDS:
                st = self.stats.get(cid)
                tmo = CANMON_TIMEOUT_MS.get(cid)
                if not st:
                    if tmo is not None:
                        lines.append(f"  0x{cid:03X}  NEVER RX  (CanMon timeout: {tmo} ms)")
                    continue
                hz = st.rate_hz(now)
                age = st.age_ms(now)
                tmo_s = ""
                if tmo is not None:
                    tmo_s = f"TIMEOUT>{tmo}ms" if age > tmo else f"OK(<{tmo}ms)"
                e2e_s = f"E2E {st.e2e_ok}/{st.e2e_ok + st.e2e_err}" if cid in E2E_DATA_IDS else "E2E -"
                dlc_s = f" DLC_ERR:{st.dlc_mismatch}" if st.dlc_mismatch else ""
                lines.append(
                    f"  0x{cid:03X}  {st.count:5d} {hz:5.1f}Hz {age:6.0f}ms  "
                    f"{st.last_data.hex(' '):<23}  {e2e_s:<12} {tmo_s:<14}{dlc_s} {decode_vehicle_rx(cid, st.last_data)}"
                )

        if other_std or other_ext:
            lines.append("")
            other_parts = []
            for cid in other_std + other_ext:
                st = self.stats[cid]
                fmt = f"0x{cid:08X}" if st.ext else f"0x{cid:03X}"
                tmo = CANMON_TIMEOUT_MS.get(cid)
                tag = "!" if (tmo is not None and st.age_ms(now) > tmo) else ""
                other_parts.append(f"{fmt}{tag}({st.count})")
            lines.append("OTHER FRAMES: " + "  ".join(other_parts))

        # Live UDS DIDs
        if self.uds_enabled:
            lines.append("")
            lines.append(f"UDS LIVE DIDs (polls: {self.uds_polls}):")
            did_items = []
            for did, lbl in LIVE_DIDS:
                ds = self.live_dids[did]
                if not ds.raw and not ds.err:
                    continue
                mark = "*" if ds.changed else " "
                if ds.err and not ds.raw:
                    did_items.append(f"  {mark}{did:04X} {lbl}: {ds.err}")
                else:
                    val, note = decode_did_value(did, ds.raw)
                    suffix = f" [{note}]" if note else ""
                    did_items.append(f"  {mark}{did:04X} {lbl}: {val}{suffix}")
            # Single column: the ediag parameter names are too long to pair up.
            lines.extend(did_items)

            # DTCs
            lines.append("")
            dtc_hdr = f"DTCs (mask 0x{self.dtc_mask:02X}, total {len(self.dtcs)})"
            if self.last_dtc_err:
                dtc_hdr += f"  [ERR: {self.last_dtc_err}]"
            lines.append(dtc_hdr + ":")
            active = [(c, s) for c, s in sorted(self.dtcs.items()) if s & 0x01]
            stored = [(c, s) for c, s in sorted(self.dtcs.items()) if (s & 0x0C) and not (s & 0x01)]
            other = [(c, s) for c, s in sorted(self.dtcs.items()) if not (s & 0x0D)]
            if not self.dtcs:
                lines.append("  (none)")

            def _dtc_lines(tag: str, items: list[tuple[str, int]]) -> None:
                for c, s in items:
                    lbl = dtc_label(c)
                    suffix = f"  {lbl}" if lbl else ""
                    lines.append(f"  {tag} {c} (0x{s:02X}:{decode_dtc_flags(s)}){suffix}")

            _dtc_lines("ACTIVE", active)
            _dtc_lines("STORED", stored)
            _dtc_lines("OTHER ", other)
            if self.dtc_events:
                lines.append("  EVENTS:")
                for ev in list(self.dtc_events)[:5]:
                    lines.append("    " + ev)

        if self.state_events:
            lines.append("")
            lines.append("STATE TRANSITIONS:")
            for ev in list(self.state_events)[:4]:
                lines.append("  " + ev)

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Offline replay helper
# ---------------------------------------------------------------------------
def replay_capture(path: str, plain: bool, logger: JsonlLogger) -> int:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not rows:
        print(f"No frames in {path}")
        return 1

    mon = ObcMonitor(bus=None, send_wake=False, uds_enabled=False, plain=plain, logger=logger)
    last_ts = 0.0
    for row in rows:
        if isinstance(row, dict):
            ts = float(row.get("ts", row.get("t", 0.0)))
            cid_raw = row.get("id", row.get("arb_id", 0))
            data_raw = row.get("data", b"")
            ext = bool(row.get("ext", False))
        else:
            ts = float(row[0])
            cid_raw = row[1]
            data_raw = row[2]
            ext = bool(row[3]) if len(row) > 3 else False

        cid = int(cid_raw, 16) if isinstance(cid_raw, str) else int(cid_raw)
        if cid > 0x7FF:
            ext = True
        if isinstance(data_raw, (bytes, bytearray)):
            data = bytes(data_raw)
        elif isinstance(data_raw, list):
            data = bytes(data_raw)
        else:
            data = bytes.fromhex(str(data_raw).replace(" ", ""))
        mon.process_frame(cid, data, ext=ext, ts=ts)
        last_ts = ts

    print(mon.render(now=last_ts, header_note=f"REPLAY {Path(path).name}"))
    return 0


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
def parse_int(val: str) -> int:
    return int(val, 0)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Live CAN + UDS/DTC monitor for Kostal OBC 5QE915682")
    ap.add_argument("--port", default="/dev/cu.usbmodem31101", help="slcan serial port (default: %(default)s)")
    ap.add_argument("--speed", type=int, default=6, help="slcan bitrate code (default: 6 = 500 kbps)")
    ap.add_argument("--no-single-shot", action="store_true", help="disable slcan A0 single-shot mode")
    ap.add_argument("--no-wake", action="store_true", help="do not transmit 0x570 wake frame")
    ap.add_argument("--no-uds", action="store_true", help="passive CAN-only mode (no UDS 0x744 requests)")
    ap.add_argument("--uds-interval", type=float, default=2.0, help="seconds between UDS/DTC poll cycles")
    ap.add_argument("--dtc-mask", type=parse_int, default=0xFF, help="UDS 19 02 status mask (default: 0xFF)")
    ap.add_argument("--clear-dtcs", action="store_true", help="send UDS 14 FF FF FF once before monitoring")
    ap.add_argument("--refresh", type=float, default=0.25, help="dashboard refresh period in seconds")
    ap.add_argument("--plain", action="store_true", help="plain scrolling output (no ANSI screen clear)")
    ap.add_argument("--log", default=None, help="optional JSONL log file path")
    ap.add_argument("--replay", default=None, help="offline replay of a capture.json file")
    args = ap.parse_args(argv)

    logger = JsonlLogger(args.log)
    try:
        if args.replay:
            return replay_capture(args.replay, plain=args.plain, logger=logger)

        bus = Slcan(port=args.port, speed=args.speed)
        try:
            if not args.no_single_shot:
                bus.cmd("C")
                time.sleep(0.05)
                bus.cmd("A0")
                bus.cmd("O")
                time.sleep(0.3)
                bus.drain()

            mon = ObcMonitor(
                bus=bus,
                send_wake=not args.no_wake,
                uds_enabled=not args.no_uds,
                uds_interval=max(0.2, args.uds_interval),
                dtc_mask=args.dtc_mask,
                refresh=max(0.05, args.refresh),
                plain=args.plain,
                logger=logger,
            )

            # Initial wake settle
            settle_end = time.monotonic() + (0.0 if args.no_wake else 1.5)
            while time.monotonic() < settle_end:
                mon.pump_once(0.004)

            if args.clear_dtcs and not args.no_uds:
                err = mon.clear_dtcs()
                if err:
                    print(f"Clear DTCs warning: {err}", file=sys.stderr)

            if not args.no_uds:
                mon.read_ecu_ids()
                mon.poll_uds_cycle()

            next_uds = time.monotonic() + mon.uds_interval
            next_draw = 0.0
            while True:
                mon.pump_once(0.005)
                now = time.monotonic()
                if mon.uds_enabled and now >= next_uds:
                    mon.poll_uds_cycle()
                    next_uds = time.monotonic() + mon.uds_interval
                if now >= next_draw:
                    out = mon.render(now=now, header_note=args.port)
                    if args.plain:
                        print(out + "\n", flush=True)
                    else:
                        sys.stdout.write("\x1b[2J\x1b[H" + out + "\n")
                        sys.stdout.flush()
                    next_draw = now + mon.refresh
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0
        finally:
            bus.close()
    finally:
        logger.close()


if __name__ == "__main__":
    raise SystemExit(main())
