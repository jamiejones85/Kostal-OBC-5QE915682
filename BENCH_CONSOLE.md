# obc_bench.py — OBC bench control console

Curses TUI that drives the **vehicle side** of the CAN bus so you can exercise the
OBC's state machine and output setpoints, with a live display of state / DIDs / DTCs.
Reuses `obc_monitor.py`'s slcan driver, AUTOSAR E2E (CRC8H2F) framing and decoders.
Every TX frame was validated by round-tripping through `obc_monitor.check_e2e` across
all 16 rolling counters — the OBC will accept the framing.

## Run
```bash
python3 obc_bench.py --port /dev/cu.usbmodem31101
```
`--no-uds` disables DID/DTC polling (faster TX cadence). `--speed 6` = 500 kbps.

## What it transmits
- **Wake** `0x570` @1 Hz (always, to keep the OBC awake for UDS).
- **Idle keep-alive** vehicle frames (only when `comms` is enabled): `0x040 0x124
  0x09C 0x3AA 0x0FD 0x187 0x3BE 0x0A8 0x489 0x6A3 0x641` — sent at their CanMon
  periods with SNA/idle signal values so supervision timeouts clear and the OBC sees
  a present-but-idle vehicle.
- **Command frames**: `0x097` (V/I setpoints), `0x3AF` (I demand), `0x3A6` (charge
  request), `0x3C0` (KL15/KL50 terminals).

Setpoints transmit as **SNA (no command)** until you are **ARMED and REQUEST-ON**.

## Keys
| key | action |
|-----|--------|
| `SPACE` | **EMERGENCY STOP** — withdraw request, zero setpoints |
| `c` | toggle idle keep-alive comms frames |
| `v` / `i` | set `0x097` voltage (`0x04E`) / current (`0x04D`) raw setpoint |
| `d` | set `0x3AF` current demand (`0x07E`) raw |
| `t` | terminals `0x3C0` (`on`/`off`/hex) |
| `a` | ARM / disarm (typed `ARM` to arm) |
| `r` | REQUEST-ON (needs comms + ARM; typed `START`) |
| `s` | request off |
| `u` | toggle UDS polling |
| `q` | quit (withdraws request, closes bus) |

## Typical sequence to attempt a charge
1. `c` — start idle comms; watch the monitor's supervised frames stop timing out.
2. `t` → `on` — assert terminals (KL15/KL50).
3. `v` / `i` / `d` — dial in setpoints (start low).
4. `a` → `ARM`, then `r` → `START` — request charge.
5. Watch `0x566`: enable flag `0x00→0x19` = request accepted; state may advance
   `STANDBY→STARTUP`. On a full HV bench it can proceed to `RAMP-UP/STEADY`.
6. `SPACE` any time to stop.

## Trace pane
The bottom pane logs a timeline for calibration:
- **Command TX** (`0x097/0x3AF/0x3A6/0x3C0`) only when the **signal content changes**
  (the rolling counter/CRC are ignored, so the 50 Hz stream doesn't spam it).
- **`0x566` RX** state and enable transitions (e.g. `enable 0x00 -> 0x19`).
- **Control actions** (comms, ARM, request on/off, E-stop).

So dialing in the `0x3A6`/`0x3C0` encodings shows cause→effect directly: a changed
command frame line followed (or not) by the OBC's enable/state response.

## Unverified assumptions — calibrate live
These are grounded in `RENESAS_CHARGE_PROTOCOL.md` bit positions but the **values**
are not confirmed for SW 4013; tune while watching the OBC respond:
- **Setpoint scaling** of `0x097` `0x04E`/`0x04D` is unknown. Raw counts are shown;
  compare against the `0x564` readback to derive the scale.
- **Charge-request encoding** `0x3A6` (`REQ_ON_SIGNALS` in the script): the exact bits
  that latch a request aren't pinned — if enable stays `0x00`, adjust these bits.
- **Terminal bits** `0x3C0` (`TERM_ON_RAW`): which bits are KL15/KL50 is assumed.

The firmware image we have is **SW 4531**; the bench unit is **SW 4013**, so gating
constants may differ. The tool never bypasses OBC interlocks — the OBC is the authority.
