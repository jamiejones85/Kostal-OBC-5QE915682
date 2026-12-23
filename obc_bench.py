#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
obc_bench.py - Kostal OBC 5QE915682 bench control console (curses TUI).

Drives the vehicle-side CAN so you can exercise the OBC's state machine and
output setpoints on the bench, with a live display of state / measurements / DTCs.

-------------------------------- HV bench notes ----------------------------------
With the power stage + HV connected, a successful charge request makes the OBC
generate real HV DC. Interlocks built in (good practice, not gating):
 * Sends only the normal vehicle CAN frames - does NOT bypass any OBC interlock,
   precharge, insulation, or fault handling; the OBC can still refuse.
 * SPACEBAR = EMERGENCY STOP: withdraws request + zeroes setpoints -> OBC shuts down.
 * ARM + typed confirm before a charge request can go out.
 * Setpoint scaling (0x097 0x04E/0x04D) is unverified in firmware, so raw counts are
   always shown next to the 0x564 readback - calibrate against readback.
 * Raw-count caps default permissive (full field range); lower at launch if wanted.
----------------------------------------------------------------------------------

Reuses the proven slcan driver + AUTOSAR E2E (CRC8H2F) framing and decoders from
obc_monitor.py. Read-side is identical to the monitor; this adds TX.
"""
from __future__ import annotations

import argparse
import collections
import curses
import threading
import time

from slcan import Slcan
from obc_monitor import (
    crc8h2f, get_bits_le,
    E2E_DATA_IDS, EXPECTED_DLC, CANMON_TIMEOUT_MS, STATE_566_B3, WAKE_FRAME,
    LIVE_DIDS, ID_DIDS,
    parse_dtc_response, decode_dtc_flags, decode_did_value,
    dtc_label,
)

UDS_TX_ID = 0x744
UDS_RX_ID = 0x7AE

# Raw-count caps: permissive by default (full field range). Lower them at the
# top of a session if you want a soft ceiling with typed override.
CAP_V_RAW = 0xFFF     # 0x097/0x04E is 12-bit
CAP_I_RAW = 0xFFF     # 0x097/0x04D is 12-bit
CAP_DEM_RAW = 0x3FF   # 0x3AF/0x07E is 10-bit

SNA_V = 0xFFE
SNA_I = 0xFFE
SNA_DEM = 0x3FE

# Idle ("signal not available" / no-command) defaults for each TX frame, from
# RENESAS_CHARGE_PROTOCOL.md section 1.1.  {(start_bit, length): value}
IDLE_SIGNALS = {
    0x040: {(12, 4): 0x8, (24, 1): 1, (26, 1): 1, (38, 1): 1, (57, 7): 0x7F},
    0x097: {(12, 12): SNA_V, (24, 12): SNA_I, (36, 3): 7},
    0x3AA: {(12, 10): 0x3FF, (22, 10): 0x3FF, (32, 10): 0x3FF, (42, 10): 0x3FF,
            (52, 4): 0xE, (56, 8): 0xFE},
    0x124: {(12, 10): 0x3FF, (22, 10): 0x3FF, (32, 10): 0x3FF, (42, 10): 0x3FF,
            (53, 11): 0x7FE},
    0x09C: {(12, 12): 0xFFE, (24, 10): 0x3FE, (34, 3): 7},
    0x3AF: {(12, 8): 0xFE, (20, 10): SNA_DEM, (35, 8): 0xFE},
    0x0FD: {(12, 10): 0x3FE, (25, 3): 6, (32, 16): 0xFFFE},
    0x3C0: {(16, 16): 0x0000},
    0x3A6: {(16, 3): 7, (20, 3): 7, (34, 3): 7},
    0x0A8: {(12, 9): 0x1FE, (21, 9): 0x1FE, (30, 10): 0x3FE, (47, 1): 1},
    0x187: {(55, 9): 0x1FE},
    0x489: {}, 0x6A3: {}, 0x3BE: {}, 0x641: {},
}

# TX schedule: cid -> period in seconds.  Command frames first.
TX_PERIODS = {
    0x097: 0.02, 0x3AF: 0.05, 0x3A6: 0.05, 0x3C0: 0.10,
    0x040: 0.10, 0x124: 0.10, 0x09C: 0.10,
    0x3AA: 0.20, 0x0FD: 0.20, 0x187: 0.20, 0x3BE: 0.20, 0x0A8: 0.20,
    0x489: 0.50, 0x6A3: 0.50, 0x641: 0.50,
}
# Frames that carry live commands (editable); the rest are idle keep-alive.
COMMAND_FRAMES = {0x097, 0x3AF, 0x3A6, 0x3C0}
# Default "charge request ON" flag bits for 0x3A6 (empirical: non-zero starts).
# Exact encoding unverified - tune while watching the 0x566 enable flag go 0x00->0x19.
REQ_ON_SIGNALS = {(12, 1): 1, (13, 1): 1, (24, 8): 1}
# Terminals preset "KL15+KL50 on" for 0x3C0 bits 16..31 (assumed; tune live).
TERM_ON_RAW = 0x0005   # bits 16 and 18 within the 16-bit terminal word


def set_bits_le(data: bytearray, start: int, length: int, value: int) -> None:
    """Set an Intel/little-endian bitfield (inverse of get_bits_le)."""
    total = int.from_bytes(bytes(data), "little")
    mask = ((1 << length) - 1) << start
    total = (total & ~mask) | ((value & ((1 << length) - 1)) << start)
    data[:] = total.to_bytes(len(data), "little")


class Worker(threading.Thread):
    """Owns the slcan bus: pumps RX, polls UDS, and transmits scheduled frames."""

    def __init__(self, port: str, speed: int, uds: bool):
        super().__init__(daemon=True)
        self.port, self.speed, self.uds = port, speed, uds
        self.lock = threading.Lock()
        self.running = True
        self.err = None
        # --- shared live state (read by UI) ---
        self.rx = {}                 # cid -> (bytes, ts)
        self.state566 = None         # byte3
        self.enable566 = None        # byte6
        self.raw566 = b""
        self.raw564 = b""
        self.dids = {}               # did -> raw bytes
        self.ecu = {}                # id did -> str
        self.dtcs = {}               # code -> status
        self.dtc_total = 0
        self.tx_count = 0
        self.e2e_ok566 = 0
        self.last_state_change = ""
        self.trace = collections.deque(maxlen=400)   # (ts, text) events
        self._last_txsig = {}                        # cid -> signal bytes (dedupe)
        # --- control state (written by UI) ---
        self.comms = False           # send idle keep-alive vehicle frames
        self.armed = False
        self.request_on = False
        self.v_raw = 0
        self.i_raw = 0
        self.dem_raw = 0
        self.term_raw = 0x0000
        self.estop_ts = 0.0
        # internal TX bookkeeping
        self._counters = {cid: 0 for cid in TX_PERIODS}
        self._next = {cid: 0.0 for cid in TX_PERIODS}
        self._next_wake = 0.0

    def log(self, msg):
        """Append a trace event (deque.append is atomic in CPython)."""
        self.trace.append((time.strftime("%H:%M:%S"), msg))

    # ---- frame construction ----
    def _build(self, cid):
        dlc = EXPECTED_DLC.get(cid, 8)
        data = bytearray(dlc)
        sig = dict(IDLE_SIGNALS.get(cid, {}))
        with self.lock:
            armed, req = self.armed, self.request_on
            v, i, dem, term = self.v_raw, self.i_raw, self.dem_raw, self.term_raw
        commanding = armed and req
        if cid == 0x097:
            sig[(12, 12)] = v if commanding else SNA_V
            sig[(24, 12)] = i if commanding else SNA_I
        elif cid == 0x3AF:
            sig[(20, 10)] = dem if commanding else SNA_DEM
        elif cid == 0x3A6 and req:
            sig.update(REQ_ON_SIGNALS)
        elif cid == 0x3C0:
            sig[(16, 16)] = term
        for (s, ln), val in sig.items():
            set_bits_le(data, s, ln, val)
        bz = self._counters[cid] & 0x0F
        set_bits_le(data, 8, 4, bz)
        did_list = E2E_DATA_IDS[cid]
        data[0] = crc8h2f(bytes(data[1:]) + bytes([did_list[bz]]))
        self._counters[cid] = (self._counters[cid] + 1) & 0xFF
        return bytes(data)

    def _service_tx(self, bus, now):
        if now >= self._next_wake:
            bus.send(*WAKE_FRAME)
            self._next_wake = now + 1.0
        with self.lock:
            comms = self.comms
        if not comms:
            return
        for cid, period in TX_PERIODS.items():
            if now >= self._next[cid]:
                try:
                    data = self._build(cid)
                    bus.send(cid, data)
                    self.tx_count += 1
                    if cid in COMMAND_FRAMES:
                        # dedupe on signal content: ignore CRC(byte0) & counter(byte1 low nibble)
                        sig = bytes([data[1] & 0xF0]) + data[2:]
                        if self._last_txsig.get(cid) != sig:
                            self._last_txsig[cid] = sig
                            self.log("TX 0x%03X %s" % (cid, data.hex(" ")))
                except Exception:
                    pass
                self._next[cid] = now + period

    # ---- ISO-TP UDS client that keeps TX alive during the wait ----
    def _uds(self, bus, req, timeout=0.5):
        bus.send(UDS_TX_ID, (bytes([len(req)]) + req).ljust(8, b"\x55"))
        deadline = time.monotonic() + timeout
        buf = bytearray(); total = None; sn = 1
        while time.monotonic() < deadline:
            self._service_tx(bus, time.monotonic())
            f = bus.recv(0.004)
            if not f:
                continue
            cid, d, ext = f
            self._ingest(cid, d, ext)
            if cid != UDS_RX_ID or len(d) < 2:
                continue
            pci = d[0] >> 4
            if pci == 0:
                ln = d[0] & 0x0F
                pl = bytes(d[1:1 + ln])
                if len(pl) >= 3 and pl[0] == 0x7F and pl[2] == 0x78:
                    deadline = time.monotonic() + 3.0
                    continue
                return pl
            if pci == 1:
                total = ((d[0] & 0x0F) << 8) | d[1]
                buf = bytearray(d[2:]); sn = 1
                bus.send(UDS_TX_ID, b"\x30\x00\x00\x55\x55\x55\x55\x55")
                deadline = time.monotonic() + 2.0
            elif pci == 2 and total is not None:
                if (d[0] & 0x0F) != (sn & 0x0F):
                    return None
                sn = (sn + 1) & 0x0F
                buf.extend(d[1:])
                if len(buf) >= total:
                    return bytes(buf[:total])
        return None

    def _ingest(self, cid, data, ext):
        now = time.monotonic()
        with self.lock:
            self.rx[cid] = (bytes(data), now)
            if cid == 0x566 and len(data) >= 7:
                if self.state566 is not None and self.state566 != data[3]:
                    nm = STATE_566_B3.get(data[3], "?")
                    self.last_state_change = "%s 0x%02X(%s)" % (
                        time.strftime("%H:%M:%S"), data[3], nm)
                    self.log("RX 0x566 STATE 0x%02X(%s) -> 0x%02X(%s)" % (
                        self.state566, STATE_566_B3.get(self.state566, "?"), data[3], nm))
                if self.enable566 is not None and self.enable566 != data[6]:
                    self.log("RX 0x566 enable 0x%02X -> 0x%02X" % (self.enable566, data[6]))
                self.state566, self.enable566, self.raw566 = data[3], data[6], bytes(data)
                e2e = E2E_DATA_IDS.get(0x566)
                if e2e and data[0] == crc8h2f(bytes(data[1:]) + bytes([e2e[data[1] & 0xF]])):
                    self.e2e_ok566 += 1
            elif cid == 0x564:
                self.raw564 = bytes(data)

    def _poll_uds(self, bus):
        for did, _ in ID_DIDS:
            if not self.ecu.get(did):
                r = self._uds(bus, bytes([0x22, did >> 8, did & 0xFF]), 0.4)
                if r and len(r) >= 3 and r[0] == 0x62:
                    val, _n = decode_did_value(did, bytes(r[3:]))
                    with self.lock:
                        self.ecu[did] = val
        for did, _ in LIVE_DIDS:
            r = self._uds(bus, bytes([0x22, did >> 8, did & 0xFF]), 0.2)
            if r and len(r) >= 3 and r[0] == 0x62 and r[1] == (did >> 8) and r[2] == (did & 0xFF):
                with self.lock:
                    self.dids[did] = bytes(r[3:])
        r = self._uds(bus, bytes([0x19, 0x02, 0xFF]), 1.5)
        if r and r[0] == 0x59:
            lst = parse_dtc_response(r)
            with self.lock:
                self.dtcs = {c: s for c, s, _ in lst}
                self.dtc_total = len(lst)

    def run(self):
        try:
            bus = Slcan(port=self.port, speed=self.speed)
            bus.cmd("C"); time.sleep(0.05); bus.cmd("A0"); bus.cmd("O")
            time.sleep(0.3); bus.drain()
        except Exception as e:
            self.err = str(e); self.running = False; return
        next_uds = time.monotonic() + 1.0
        try:
            while self.running:
                now = time.monotonic()
                self._service_tx(bus, now)
                f = bus.recv(0.004)
                if f:
                    self._ingest(*f)
                if self.uds and now >= next_uds:
                    self._poll_uds(bus)
                    next_uds = time.monotonic() + 2.0
        finally:
            # safe shutdown: stop commanding, let OBC see request withdrawn
            with self.lock:
                self.comms = self.armed = self.request_on = False
            try:
                bus.cmd("C"); bus.close()
            except Exception:
                pass

    # ---- control helpers (UI thread) ----
    def estop(self):
        with self.lock:
            self.request_on = False
            self.armed = False
            self.v_raw = 0; self.i_raw = 0; self.dem_raw = 0
            self.estop_ts = time.monotonic()
        self.log("*** EMERGENCY STOP ***")


# ---------------------------------------------------------------------------
# curses UI
# ---------------------------------------------------------------------------
def prompt(stdscr, msg):
    h, w = stdscr.getmaxyx()
    curses.echo(); curses.curs_set(1)
    stdscr.move(h - 1, 0); stdscr.clrtoeol()
    stdscr.addstr(h - 1, 0, msg[:w - 1], curses.A_BOLD)
    stdscr.refresh()
    try:
        s = stdscr.getstr(h - 1, min(len(msg) + 1, w - 2), 16).decode(errors="ignore")
    except Exception:
        s = ""
    curses.noecho(); curses.curs_set(0)
    return s.strip()


def getint(stdscr, msg, cap, hard_max):
    s = prompt(stdscr, msg)
    if not s:
        return None
    try:
        v = int(s, 0)
    except ValueError:
        return None
    v = max(0, min(v, hard_max))
    if v > cap:
        c = prompt(stdscr, "raw 0x%X exceeds safe cap 0x%X - type OVERRIDE to allow: " % (v, cap))
        if c != "OVERRIDE":
            return None
    return v


def draw(stdscr, wk: Worker, v_cap, i_cap, dem_cap):
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    with wk.lock:
        s = dict(state566=wk.state566, en=wk.enable566, raw566=wk.raw566, raw564=wk.raw564,
                 comms=wk.comms, armed=wk.armed, req=wk.request_on,
                 v=wk.v_raw, i=wk.i_raw, dem=wk.dem_raw, term=wk.term_raw,
                 dids=dict(wk.dids), ecu=dict(wk.ecu), dtcs=dict(wk.dtcs),
                 dtot=wk.dtc_total, tx=wk.tx_count, e2e=wk.e2e_ok566,
                 chg=wk.last_state_change, estop=wk.estop_ts, err=wk.err)
    tr = list(wk.trace)
    A = curses.A_BOLD
    RED = curses.color_pair(1) | A
    GRN = curses.color_pair(2) | A
    YEL = curses.color_pair(3) | A
    CYN = curses.color_pair(4)
    r = 0
    trace_h = min(12, max(4, h // 3))
    trace_top = h - 1 - trace_h          # main content must stop above this

    def line(txt, attr=0):
        nonlocal r
        if r < trace_top:
            stdscr.addnstr(r, 0, txt.ljust(w - 1), w - 1, attr)
            r += 1

    stname = STATE_566_B3.get(s["state566"], "---") if s["state566"] is not None else "no RX"
    active = s["state566"] in (0x21, 0x25, 0x26) if s["state566"] is not None else False
    line(" KOSTAL OBC 5QE915682  BENCH CONSOLE   !!! HV CAN BE LETHAL !!! ", RED)
    # status row
    txmode = "TX:COMMS+" if s["comms"] else "TX:passive"
    arm = "ARMED" if s["armed"] else "disarmed"
    req = "REQUEST-ON" if s["req"] else "request-off"
    line(" %-11s  %-9s  %-12s  frames_tx=%d  0x566E2E=%d" %
         (txmode, arm, req, s["tx"], s["e2e"]),
         RED if (s["armed"] or s["req"]) else 0)
    if s["err"]:
        line(" BUS ERROR: %s" % s["err"], RED); stdscr.refresh(); return
    line("-" * (w - 1))

    # OBC state
    line(" OBC STATE", CYN)
    attr = RED if active else (GRN if s["state566"] == 0x01 else 0)
    line("   0x566 state = 0x%s (%s)   enable=0x%s   %s" % (
        ("%02X" % s["state566"]) if s["state566"] is not None else "--", stname,
        ("%02X" % s["en"]) if s["en"] is not None else "--",
        "POWER STAGE ACTIVE" if active else ""), attr)
    line("     0x566 raw: %s" % (s["raw566"].hex(" ") if s["raw566"] else "-"))
    line("     0x564 raw: %s   (DC/AC V,I + temp readback during charge)" %
         (s["raw564"].hex(" ") if s["raw564"] else "-"))
    if s["chg"]:
        line("     last state change: %s" % s["chg"], YEL)
    line("")

    # commanded setpoints
    line(" COMMANDED SETPOINTS  (RAW counts; scaling UNVERIFIED - verify vs 0x564)", CYN)
    cmdattr = RED if (s["armed"] and s["req"]) else 0
    line("   V setpoint 0x097/0x04E = 0x%03X (%d)   cap 0x%X" % (s["v"], s["v"], v_cap), cmdattr)
    line("   I setpoint 0x097/0x04D = 0x%03X (%d)   cap 0x%X" % (s["i"], s["i"], i_cap), cmdattr)
    line("   I demand   0x3AF/0x07E = 0x%03X (%d)   cap 0x%X" % (s["dem"], s["dem"], dem_cap), cmdattr)
    line("   terminals  0x3C0 16bit = 0x%04X   (KL15/KL50 etc.)" % s["term"])
    if not (s["armed"] and s["req"]):
        line("   -> setpoints transmit as SNA (no command) until ARMED and REQUEST-ON", 0)
    line("")

    # DIDs
    line(" LIVE DATA (UDS DIDs)", CYN)
    ids = s["dids"]
    row = "   "
    for did, lbl in LIVE_DIDS:
        if did in ids:
            row += "%04X=%s  " % (did, ids[did].hex())
            if len(row) > w - 18:
                line(row); row = "   "
    if row.strip():
        line(row)
    line("")

    # DTCs  (one per line with decoded label)
    line(" DTCs  total=%d  active(TF):" % s["dtot"], CYN)
    act = [c for c, st in s["dtcs"].items() if st & 0x01]
    for c in act:
        lbl = dtc_label(c)
        txt = ("   %s  %s" % (c, lbl)) if lbl else ("   %s" % c)
        line(txt[: w - 1], YEL)
    if not act:
        line("   (none active)")

    # trace pane (fixed bottom region)
    stdscr.addnstr(trace_top, 0, (" TRACE  (cmd TX on change / 0x566 RX changes / actions)"
                                  ).ljust(w - 1), w - 1, CYN | A)
    shown = tr[-(trace_h - 1):]
    for idx, (ts, msg) in enumerate(shown):
        rr = trace_top + 1 + idx
        if rr >= h - 1:
            break
        at = 0
        if msg.startswith("TX"):
            at = GRN
        elif "STATE" in msg or "enable" in msg:
            at = YEL
        elif "STOP" in msg:
            at = RED
        stdscr.addnstr(rr, 0, ("  %s %s" % (ts, msg)).ljust(w - 1), w - 1, at)

    if s["estop"] and time.monotonic() - s["estop"] < 3:
        banner = " *** EMERGENCY STOP APPLIED ***"
        stdscr.addnstr(trace_top, max(0, w - 1 - len(banner)), banner, len(banner), RED)
    foot = (" [SPACE]=E-STOP  c=comms  v/i/d=setpoints  t=terminals  "
            "a=ARM  r=REQUEST-ON  s=stop  u=UDS  q=quit")
    stdscr.addnstr(h - 1, 0, foot.ljust(w - 1), w - 1, A | curses.color_pair(4))
    stdscr.refresh()


def ui(stdscr, wk: Worker):
    curses.start_color(); curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_RED, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_CYAN, -1)
    curses.curs_set(0)
    stdscr.nodelay(True); stdscr.timeout(200)
    v_cap, i_cap, dem_cap = CAP_V_RAW, CAP_I_RAW, CAP_DEM_RAW
    HARD = 0xFFF
    while True:
        draw(stdscr, wk, v_cap, i_cap, dem_cap)
        try:
            k = stdscr.getch()
        except KeyboardInterrupt:
            break
        if k == -1:
            continue
        ch = chr(k) if 0 <= k < 256 else ""
        if ch == " ":
            wk.estop()
        elif ch == "q":
            if prompt(stdscr, "Quit? request will be withdrawn. type y: ") == "y":
                break
        elif ch == "c":
            with wk.lock:
                wk.comms = not wk.comms
                st = wk.comms
            wk.log("comms keep-alive %s" % ("ON" if st else "OFF"))
        elif ch == "u":
            wk.uds = not wk.uds
        elif ch == "v":
            x = getint(stdscr, "V setpoint raw (0x097/0x04E) hex/dec: ", v_cap, HARD)
            if x is not None:
                if x > v_cap:
                    v_cap = x
                with wk.lock:
                    wk.v_raw = x
                wk.log("set V setpoint 0x04E = 0x%03X" % x)
        elif ch == "i":
            x = getint(stdscr, "I setpoint raw (0x097/0x04D) hex/dec: ", i_cap, HARD)
            if x is not None:
                if x > i_cap:
                    i_cap = x
                with wk.lock:
                    wk.i_raw = x
                wk.log("set I setpoint 0x04D = 0x%03X" % x)
        elif ch == "d":
            x = getint(stdscr, "I demand raw (0x3AF/0x07E) hex/dec: ", dem_cap, 0x3FF)
            if x is not None:
                if x > dem_cap:
                    dem_cap = x
                with wk.lock:
                    wk.dem_raw = x
                wk.log("set I demand 0x07E = 0x%03X" % x)
        elif ch == "t":
            s = prompt(stdscr, "terminals 0x3C0 16-bit (hex, or 'on'/'off'): ").lower()
            with wk.lock:
                if s == "on":
                    wk.term_raw = TERM_ON_RAW
                elif s == "off":
                    wk.term_raw = 0
                elif s:
                    try:
                        wk.term_raw = int(s, 16) & 0xFFFF
                    except ValueError:
                        pass
                tv = wk.term_raw
            wk.log("set terminals 0x3C0 = 0x%04X" % tv)
        elif ch == "a":
            with wk.lock:
                armed = wk.armed
            if armed:
                with wk.lock:
                    wk.armed = False
                wk.log("DISARMED")
            else:
                if prompt(stdscr, "ARM setpoints for HV command? type ARM: ") == "ARM":
                    with wk.lock:
                        wk.armed = True
                    wk.log("ARMED")
        elif ch == "r":
            with wk.lock:
                ok = wk.armed and wk.comms
            if not ok:
                prompt(stdscr, "Must enable comms (c) and ARM (a) first. [enter]")
            elif prompt(stdscr, "COMMAND CHARGE - HV WILL BE REQUESTED. type START: ") == "START":
                with wk.lock:
                    wk.request_on = True
                wk.log(">>> CHARGE REQUEST ON")
        elif ch == "s":
            with wk.lock:
                was = wk.request_on
                wk.request_on = False
            if was:
                wk.log("request OFF")


def main():
    ap = argparse.ArgumentParser(description="Kostal OBC bench control console (HV).")
    ap.add_argument("--port", default="/dev/cu.usbmodem31101")
    ap.add_argument("--speed", type=int, default=6)
    ap.add_argument("--no-uds", action="store_true", help="disable UDS DID/DTC polling")
    args = ap.parse_args()
    print("Connecting to", args.port, "...")
    wk = Worker(args.port, args.speed, uds=not args.no_uds)
    wk.start()
    time.sleep(0.6)
    if wk.err:
        print("Bus error:", wk.err); return
    try:
        curses.wrapper(ui, wk)
    finally:
        wk.running = False
        time.sleep(0.4)
        print("stopped - request withdrawn, bus closed.")


if __name__ == "__main__":
    main()
