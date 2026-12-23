# Kostal `5QE915682` Single-Phase MQB On-Board Charger

Cleanroom interoperability documentation, CAN/E2E/UDS protocol findings, anonymized bench captures, and a live Python monitor for the VW/Kostal single-phase MQB On-Board Charger (`5QE915682`).

## Hardware & Firmware Scope

| Target | Part Number / Variant | Hardware | Software | MCU | ASAM / ODX Dataset |
|--------|----------------------|----------|----------|-----|--------------------|
| Bench unit (live CAN captures) | `5QE915682AF` | `H40` | `4013` | Infineon TriCore `K-TC1782N-320` | `EV_OBCSinglPhaseKLOMQB12P` |
| Analyzed firmware | `5QE915682BB/BS/BT`, `5QE915685A/B` | — | `4531` | Renesas RH850 | `EV_OBCSinglPhaseKLOMQB15P` |

Both revisions share the same Vector AUTOSAR CAN/E2E Profile 2 stack (`AUTOSAR CRC8H2F`, poly `0x2F`, init `0xFF`, xorout `0xFF`, live-verified against bench captures including all 16/16 rolling DataIDs on `0x566`, fixed `0x24` on `0x564`, and fixed `0x25` on `0x67E`). Individual calibration constants in the protocol docs are exact for SW `4531` and may differ slightly on SW `4013`.

## Key Electrical Limits (SW `4531`)

- **DC output voltage (operating):** `275–450 V`
- **DC output hard faults:** undervoltage `220 V`, overvoltage `> 450 V`
- **DC output current:** `1.0–12.0 A`
- **Max DC output power:** `3,300 W`
- **AC input voltage:** `90–264 V AC`

See [RENESAS_CHARGE_PROTOCOL.md](RENESAS_CHARGE_PROTOCOL.md) for full details and source context.

## Documentation Index

- [RENESAS_CHARGE_PROTOCOL.md](RENESAS_CHARGE_PROTOCOL.md) — Complete start- and remain-in-charge protocol, RX/TX CAN maps, E2E Profile 2 DataIDs, CanMon timeouts, DC output V/I/P limits, and CP/PP/port-lock bench signal and resistor tables.
- [CHARGE_CROSS_CHECKS.md](CHARGE_CROSS_CHECKS.md) — Layered charge-initiation cross-checks, `SSM`/`CCW`/`LMSF`/`HVLM` hierarchy, mirrored-RAM & XOR safety structures, and companion DSP handshake.
- [CHARGE_ENABLE_LOGIC.md](CHARGE_ENABLE_LOGIC.md) — Concise summary of the distributed charge-enable gates (HV interlock, KL30 UV hysteresis, temperature-sensor defect debouncing).
- [EMPIRICAL_FSM.md](EMPIRICAL_FSM.md) — Empirical state machine observed on CAN across an active charge session and idle bench capture.
- [ANALYSIS.md](ANALYSIS.md) — High-level memory map, AUTOSAR module overview, and `CanIf` RX/TX interface summary.

## Tools & Bench Data

### Python Monitor (`obc_monitor.py` & `slcan.py`)

Standard-library-only Python 3 script for live CAN decoding, E2E validation, timeout tracking, and UDS/DTC polling over SLCAN, plus offline capture replay:

```bash
# Offline replay demo using the included idle bench capture
python3 obc_monitor.py --replay capture.json --plain

# Live SLCAN monitoring (replace serial port with your adapter)
python3 obc_monitor.py --port /dev/cu.usbmodemXXXX
```

### Bench Captures

- `capture.json` — Raw idle-bench CAN capture from `5QE915682AF` (SW `4013`), usable directly with `obc_monitor.py --replay`.
- `poll.json` — Repeated UDS DID polling capture from the bench unit.
- `dids.json` — UDS DID scan results with unit-specific serial/traceability DIDs (`F179`, `F17C`, `F17D`, `F18C`) redacted.

## Copyright & Cleanroom Notice

All documentation and Python tools in this repository are original interoperability findings and self-authored code. **No copyrighted OEM firmware binaries, ODX/FRF flash containers, raw machine-code dumps, or security-access keys are included in this repository.**
