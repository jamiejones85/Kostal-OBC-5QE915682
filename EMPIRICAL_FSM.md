# OBC charging state machine — empirical (from CAN behaviour)

Derived by observing the OBC's own broadcasts through a real **6 A charge session**
(`full6Acapture_onebus.csv`, 10,356 frames, ~63 s) plus the idle-bench capture
(`capture.json`). This is the state machine *as the hardware actually runs it* — complementary
to the firmware architecture in [ANALYSIS.md](ANALYSIS.md) (module `SSM`, `SSM_applicationState_m`).

## The state signal
The OBC's main status frame **`0x566`** carries the state:

| byte | meaning |
|------|---------|
| 0 | E2E CRC (changes every frame) |
| 1 | alive counter, `0x10–0x1F` (low nibble rolls 0–F) |
| 2 | measurement / setpoint (ramps during charge) |
| **3** | **STATE enum** (see below) |
| 4–5 | 16-bit measurement/setpoint (ramps during charge) |
| 6 | **enable flag**: `0x00` = no charge request, `0x19` = enabled/active window |
| 7 | status bits |

### State enum (byte 3)
Bit `0x20` = **power stage active**; low nibble = phase.

| value | bits | state | meaning |
|-------|------|-------|---------|
| `0x01` | —, phase 1 | **STANDBY** | awake, no power stage; idle/ready |
| `0x02` | —, phase 2 | **SHUTDOWN** | ramp-down / stopping (power bit cleared) |
| `0x21` | active+1 | **STARTUP** | precharge / mains-sync / handshake / self-check |
| `0x25` | active+5 | **CHARGING: ramp-up** | output ramping toward setpoint |
| `0x26` | active+6 | **CHARGING: steady** | energy transfer at setpoint |

## Observed sequence (6 A session)
```
t=0.00s   STANDBY (0x01), enable=0  ── idle
t=4.30s   STANDBY (0x01), enable=0x19   ← vehicle request arrives (0x097/0x124/0x187/0x3A6/0x3AF start ~t=3.97)
t=4.60s   STARTUP (0x21)            ── 19.3 s: precharge / handshake, no current yet (0x564 = SNA)
t=23.91s  RAMP-UP (0x25)           ── 2.8 s: 0x566 b4 ramps 0F→83 (~1 s), output coming up
t=26.71s  STEADY  (0x26)           ── 16.1 s: energy transfer; 0x564 shows live V/I, temp rises 36→39 °C
t=42.82s  SHUTDOWN (0x02)          ── 0.2 s: vehicle request dropped (0x3A6→0 at t=39.2)
t=43.02s  STANDBY (0x01), enable=0x19 ── 7.8 s: post-charge hold
t=50.82s  STANDBY (0x01), enable=0  ── enable cleared, back to idle
```

### Transition diagram
```mermaid
stateDiagram-v2
    [*] --> STANDBY
    STANDBY --> STARTUP: charge request\n(enable=0x19, vehicle cmds active)
    STARTUP --> RAMPUP: precharge/handshake OK (~19s)
    RAMPUP --> STEADY: output reached setpoint (~3s)
    STEADY --> SHUTDOWN: request withdrawn / complete
    SHUTDOWN --> STANDBY: power stage down
    STANDBY --> [*]: enable cleared
    STARTUP --> SHUTDOWN: fault/abort (expected; not seen this run)
    STEADY --> STARTUP: re-sync (expected; not seen this run)
```

## Correlated signals during the active window
- **`0x564`** (charging data): idle bytes are `FF/FE` = signal-not-available; during `0x25/0x26`
  byte2:3 and byte4:5 become live measurements (DC/AC V and I), byte6 = temperature
  (`0x24→0x27` = 36→39 °C rising under load), byte7 = phase/status (`00→03→04`).
- **Vehicle → OBC commands** that drive it: `0x097` (fast, ~2800 updates — the live
  control/setpoint), `0x187` (counter-stamped), `0x124`, `0x3A6` (request on/off: non-zero to
  start at t≈4, back to `0x00` at t≈39 to stop), `0x3AF` (current demand).
- **`0x38B`, `0x594`** stayed constant = static config/ID broadcasts, not state.

## Confidence & what would complete it
- **Solid:** the `0x566` byte3 enum, the enable flag, and the full STANDBY→STARTUP→RAMPUP→STEADY
  →SHUTDOWN→STANDBY cycle with timings — observed end-to-end in a real session, and the idle-bench
  capture independently shows byte3=`0x01` (STANDBY), consistent.
- **Inferred (not yet observed):** fault/abort transitions, behaviour at other power levels or AC
  vs DC, and the exact engineering scaling of the `0x564` measurement bytes.
- **To complete/validate:** a **PT-CAN capture of the OBC through additional scenarios** —
  a fault/abort (e.g. unplug mid-charge), a different current, and a full plug→charge→unplug —
  logged on the OBC's own bus. That would confirm the remaining transitions and let us calibrate
  the `0x564` V/I/temperature channels against known inputs.
