# OBC Charge-Enable Logic (firmware-decompiled, RH850)

Source: `obc_pflash.bin` decompiled as **Renesas RH850** (G3 core) in Ghidra with the
`V850:LE:32:default` module (which covers the RH850 / V850E2M instruction set), base `0x20000`,
project `ghidra_proj/OBC_V850` (7,478 functions). ISA confirmed RH850 by `eiret` interrupt
returns (no `reti`) + `syncm`/`synce`/`syncp`. Addresses below are in the firmware's own space;

> The Ghidra project is named `OBC_V850` only because the `V850` module was used to load it; the
> **ISA is RH850**, not plain V850. The project name is a label, not an architecture statement.

file offset = address − 0x20000. RAM = `0xFEBDxxxx`.

> NOTE: the .frf firmware is for the **previous (Renesas RH850) hardware revision**. The current
> bench unit is a TriCore TC1782 — same family/behaviour, different core.

## Architecture: distributed gate model (not one master `if`)

There is **no single "can I charge?" function**. Charge-enable is distributed:

1. Each subsystem monitor samples its signal every cycle, **debounces** it with a counter,
   and writes a 1-byte status flag into the **charge-readiness struct at `0xFEBD0000–0x0047`**.
2. The **SSM** (System State Machine) advances `STANDBY → STARTUP → CHARGING` only while the
   relevant flags are satisfied; the measured FSM timing (STARTUP ≈ 19 s) is the HVLM precharge.

### Charge-readiness struct (`0xFEBD0000–0x0047`)

| Addr | Flag | Set by |
|---|---|---|
| `FEBD0000` | `bIsDiagnosisActive` (block charge while in diagnosis) | CanCust |
| `FEBD0002` | `silentCommUvCl30` (clamp-30 undervoltage inhibit) | CanCust |
| `FEBD0006/07` | `presentKl15Status` (terminal 15) | CanCust |
| `FEBD0008` | `presentKl50Status` (terminal 50 / crank) | CanCust |
| `FEBD0024` | `coolWaterTempSensDefect` | ISEM |
| `FEBD0025` | `sysBoardTempSensDefect` | ISEM |
| `FEBD002B–2D` | `errDetState` (error-detection state) | OSEM |
| `FEBD0030` | `fsmCrc32` (FSM integrity) | SSM |
| `FEBD0040` | `isPlugChanged` | SSM |
| `FEBD0044` | `isHvlmActive` (HV precharge complete) | SSM |
| `FEBD0039` | `isWdtrs` (watchdog-reset flag) | SSM |
| `FEBD0047` | `paramChangeModeActive` (block while re-parameterizing) | SSM |

## Fully decoded gate: HV interlock (`FUN_000722B4`)

The interlock is the clearest example of the per-gate pattern:

```c
if (measured_interlock[channel] < cfgILockOlThres) {   // open-load / broken
    if (++cntIlockOlQual >= 30) latch_interlock_open_fault();   // debounce
} else {                                                // interlock OK
    if (++cntIlockOkCounter >= 30) clear_interlock_fault();
}
```

Concrete constants (read from flash cal table):

| Parameter | RAM | Flash src | **Value** |
|---|---|---|---|
| `OSEM_cfgILockErrThres_m.olThresValue` (open-load) | `FEBD066C` | `0x354FC` | **200** (`0x00C8`) |
| `OSEM_cfgILockErrThres_m.csThresValue` (short-circuit) | `FEBD066E` | `0x354FE` | **20** (`0x0014`) |
| `OSEM_cntIlockOlQual_m` qualify count | `FEBDF6FE` | — | debounce **30** (`0x1E`) samples |

So: an interlock channel reading **< 200 counts for 30 consecutive samples** latches
"interlock open" and inhibits charging; it must then read ≥ 200 for 30 samples to clear.

Adjacent cfg block (`0x3552C` → RAM `FEBD0680–069C`) holds repeating `1000 / 5 / 1000`
triplets (per-channel limit / hysteresis) and a `2000 / 20` pair — further sensor-window cal.

## Clamp-30 (12 V supply) undervoltage lockout (`FUN_00054684`)

Reads the smoothed clamp-30 voltage (`FUN_0005f62e` → `Cl30Meas_clamp30_mV_m`, in mV) with hysteresis:

| Condition | Threshold | Effect |
|---|---|---|
| clamp30 **< 6001 mV (6.0 V)** | `0x1771` | set `silentCommUvCl30 = 1` → ECU goes silent / inhibits charging |
| clamp30 **> 6499 mV (6.5 V)** (while tripped) | `0x1963` | clear `silentCommUvCl30 = 0` → recover |

Clamp-30 smoothed value inits to `0x30D4` = **12500 mV (12.5 V)** nominal.
There's also a start-sequence check gated on `CanCust_startSequenceTime_l`.

## Temperature gates (`FUN_00068AE8`, ISEM)

These guard **sensor validity**, not the thermal-derating limit:
- 4 board-temp sensor channels vote (`FEBDF2A8–AB`); a channel in defect state `3` that persists
  **> 99 samples** (`sysBoardTempSensorDefectDebounce`) latches `sysBoardTempSensDefect = 1`.
- Same debounce pattern for `coolWaterTempSensDefect`.
- The actual over-temperature / derating limits are in the temp→state classifier (not yet pulled).

## Summary of charge-enable thresholds found

| Gate | Threshold | Debounce |
|---|---|---|
| HV interlock open-load | **< 200** counts | 30 samples |
| HV interlock short-circuit | **< 20** counts | 30 samples |
| Clamp-30 undervoltage trip / recover | **6.0 V / 6.5 V** | — |
| Temp-sensor defect (board, coolant) | sensor state = 3 | **100 samples** |

## Confirmed gate variables → RAM (via measurement recorders)

`OSEM_cntIlockOlQual_m@FEBDF6FE`, `Cl30Meas_clamp30_mV_m.smoothedValue@FEBDEBF8`,
`SSM_wakeupPlugMonState@FEBDF7A0 / FEBDDA5C`. Measurement-framework scratch globals
(`FEBD06B8/06BC/06C0/06C4` = data-ptr / name-ptr / irq-save / mode) appear in every
recorder function — ignore them as noise.

## Still open (same method, reachable on request)
- Numeric clamp-30 undervoltage cutoff and temperature limits (read each gate's flash cal like the interlock).
- The exact SSM state enum + the `STANDBY→STARTUP` request trigger (large dispatcher `FUN_00080DFE`).
