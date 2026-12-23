#!/usr/bin/env python3
"""
Targeted read-only poke of DID 0x1525 on the Kostal OBC (SW 4013).

0x1525 is the only DID in the full sweep that returned NRC 0x22
(conditionsNotCorrect) instead of being served or rejected as unknown.
This probes WHAT precondition it wants: session vs. ECU state.

Sequence (no writes, no SecurityAccess):
  1. Read 0x1525 in DEFAULT session            (expect NRC 0x22, baseline)
  2. DiagnosticSessionControl -> EXTENDED (10 03)
  3. Read 0x1525 in EXTENDED session (TesterPresent kept alive)
  4. Also read a few neighbours (0x1520-0x1529) in extended for context
  5. Return to DEFAULT session (10 01) to leave the unit clean
Transport reused from obc_monitor (TX 0x744 / RX 0x7AE).
"""
from __future__ import annotations
import sys, time
from slcan import Slcan
from obc_monitor import ObcMonitor, JsonlLogger

NRC = {0x10:"generalReject",0x11:"serviceNotSupported",0x12:"subFuncNotSupported",
       0x13:"incorrectLength",0x22:"conditionsNotCorrect",0x24:"requestSequenceError",
       0x31:"requestOutOfRange",0x33:"securityAccessDenied",0x7E:"subFuncNotSupInSession",
       0x7F:"serviceNotSupInSession"}

def describe(req, r):
    if r is None:
        return "no reply"
    if r and r[0] == 0x7F and len(r) >= 3:
        return "NRC 0x%02X (%s)" % (r[2], NRC.get(r[2], "?"))
    if r[0] == (req[0] | 0x40):
        return "POSITIVE: " + bytes(r).hex()
    return "unexpected: " + bytes(r).hex()

def rdid(mon, did, timeout=0.6):
    req = bytes([0x22, (did >> 8) & 0xFF, did & 0xFF])
    r = mon.uds_request(req, timeout=timeout)
    return req, r

def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "/dev/cu.usbmodem31101"
    bus = Slcan(port=port, speed=6)
    bus.cmd("C"); time.sleep(0.05); bus.cmd("A0"); bus.cmd("O"); time.sleep(0.3); bus.drain()
    mon = ObcMonitor(bus=bus, send_wake=True, uds_enabled=True, logger=JsonlLogger(None))
    settle = time.monotonic() + 1.5
    while time.monotonic() < settle:
        mon.pump_once(0.004)

    try:
        print("1) DEFAULT session read 0x1525:")
        req, r = rdid(mon, 0x1525)
        print("     %s" % describe(req, r))

        print("2) Enter EXTENDED session (10 03):")
        r = mon.uds_request(bytes([0x10, 0x03]), timeout=1.0)
        print("     %s" % describe(bytes([0x10, 0x03]), r))
        ext_ok = bool(r and r[0] == 0x50)

        if ext_ok:
            # keep session alive
            mon.uds_request(bytes([0x3E, 0x00]), timeout=0.4)
            print("3) EXTENDED session read 0x1525:")
            req, r = rdid(mon, 0x1525)
            print("     %s" % describe(req, r))

            print("4) EXTENDED neighbours 0x1520-0x1529:")
            for did in range(0x1520, 0x152A):
                mon.uds_request(bytes([0x3E, 0x00]), timeout=0.2)  # keep-alive
                req, r = rdid(mon, did, timeout=0.4)
                print("     0x%04X : %s" % (did, describe(req, r)))
        else:
            print("   (extended session not granted - skipping extended reads)")

        print("5) Return to DEFAULT session (10 01):")
        r = mon.uds_request(bytes([0x10, 0x01]), timeout=1.0)
        print("     %s" % describe(bytes([0x10, 0x01]), r))
    finally:
        bus.close()

if __name__ == "__main__":
    main()
