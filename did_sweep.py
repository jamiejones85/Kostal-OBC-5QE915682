#!/usr/bin/env python3
"""
Read-only UDS DataByIdentifier sweep for the Kostal OBC 5QE915682.

Sends ONLY service 0x22 (ReadDataByIdentifier) requests across the given DID
ranges and records which identifiers the live ECU actually serves. No writes,
no SecurityAccess, no routine/IO control -- strictly read-only enumeration.

Reuses obc_monitor's proven ISO-TP/UDS transport (TX 0x744 / RX 0x7AE), so the
framing/flow-control/NRC-0x78 handling is identical to the dashboard.

Classification per DID:
  0x62 + echoed DID  -> SERVED   (records payload length + raw bytes)
  0x7F + NRC         -> refused  (grouped by NRC; 0x31=requestOutOfRange=unknown)
  (nothing)          -> no reply (timeout)
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from slcan import Slcan
from obc_monitor import ObcMonitor, JsonlLogger

NRC_NAMES = {
    0x10: "generalReject",
    0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLengthOrInvalidFormat",
    0x14: "responseTooLong",
    0x22: "conditionsNotCorrect",
    0x24: "requestSequenceError",
    0x31: "requestOutOfRange",
    0x33: "securityAccessDenied",
    0x35: "invalidKey",
    0x7E: "subFunctionNotSupportedInActiveSession",
    0x7F: "serviceNotSupportedInActiveSession",
}


def parse_ranges(spec: str):
    dids = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            lo, hi = int(a, 16), int(b, 16)
            dids.extend(range(lo, hi + 1))
        else:
            dids.append(int(part, 16))
    # dedup, keep order
    seen = set()
    out = []
    for d in dids:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read-only UDS 0x22 DID sweep for Kostal OBC")
    ap.add_argument("--port", default="/dev/cu.usbmodem31101")
    ap.add_argument("--speed", type=int, default=6)
    ap.add_argument("--timeout", type=float, default=0.15, help="per-DID response timeout (s)")
    ap.add_argument("--ranges", default="F180-F1FF,0200-06FF,1000-1FFF",
                    help="comma list of hex DID ranges, e.g. F180-F1FF,0200-02FF,1511")
    ap.add_argument("--no-wake", action="store_true", help="do not send 0x570 wake frames")
    ap.add_argument("--no-single-shot", action="store_true")
    ap.add_argument("--out", default="did_sweep_4013.json")
    args = ap.parse_args(argv)

    dids = parse_ranges(args.ranges)
    print("Sweeping %d DIDs across ranges: %s" % (len(dids), args.ranges), file=sys.stderr)

    bus = Slcan(port=args.port, speed=args.speed)
    if not args.no_single_shot:
        bus.cmd("C"); time.sleep(0.05)
        bus.cmd("A0"); bus.cmd("O"); time.sleep(0.3)
        bus.drain()

    mon = ObcMonitor(bus=bus, send_wake=not args.no_wake, uds_enabled=True,
                     logger=JsonlLogger(None))

    # settle / wake the ECU
    settle = time.monotonic() + (0.0 if args.no_wake else 1.5)
    while time.monotonic() < settle:
        mon.pump_once(0.004)

    served = {}     # did -> hex payload
    nrc = {}        # nrc_code -> [dids]
    noresp = []
    t0 = time.monotonic()
    try:
        for i, did in enumerate(dids):
            req = bytes([0x22, (did >> 8) & 0xFF, did & 0xFF])
            r = mon.uds_request(req, timeout=args.timeout)
            if r and len(r) >= 3 and r[0] == 0x62 and r[1] == req[1] and r[2] == req[2]:
                served[did] = bytes(r[3:]).hex()
            elif r and len(r) >= 3 and r[0] == 0x7F:
                nrc.setdefault(r[2], []).append(did)
            else:
                noresp.append(did)
            if i % 64 == 0 or i == len(dids) - 1:
                el = time.monotonic() - t0
                sys.stderr.write("\r  %5d/%d  served=%d  elapsed=%.0fs   "
                                 % (i + 1, len(dids), len(served), el))
                sys.stderr.flush()
    except KeyboardInterrupt:
        print("\n[interrupted - partial results]", file=sys.stderr)
    finally:
        bus.close()
    print("", file=sys.stderr)

    result = {
        "ranges": args.ranges,
        "total_requested": len(dids),
        "served": {("0x%04X" % d): served[d] for d in sorted(served)},
        "nrc": {("0x%02X %s" % (k, NRC_NAMES.get(k, "?"))):
                ["0x%04X" % d for d in sorted(v)] for k, v in nrc.items()},
        "no_reply_count": len(noresp),
    }
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)

    # human summary
    print("\n==== DID SWEEP SUMMARY ====")
    print("requested: %d   served: %d   no-reply: %d"
          % (len(dids), len(served), len(noresp)))
    for k in sorted(nrc):
        print("  NRC 0x%02X %-34s : %d DIDs" % (k, NRC_NAMES.get(k, "?"), len(nrc[k])))
    print("\nSERVED DIDs (%d):" % len(served))
    for d in sorted(served):
        pay = served[d]
        print("  0x%04X  len=%2d  %s" % (d, len(pay) // 2, pay))
    print("\nfull results -> %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
