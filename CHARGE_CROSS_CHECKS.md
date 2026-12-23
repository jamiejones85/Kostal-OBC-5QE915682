# Charge-Initiation Cross-Checks — `5QE915682` SW 4531 (Decompiled RH850 Analysis)

Derived directly from Ghidra 11.4.2 headless disassembly/decompilation of
`obc_pflash.bin`
(**7,477 functions** analyzed) and verified against live bench captures
([capture.json](capture.json)) and
[EMPIRICAL_FSM.md](EMPIRICAL_FSM.md).

> [!IMPORTANT]
> **Architecture Correction:** Earlier docs assumed Infineon TriCore TC1782 at `0x80000000`.
> Direct inspection and full Ghidra decompilation proved the firmware is **Renesas RH850**
> (decoded cleanly with `V850:LE:32:default`), loaded at **`0x00020000`** (after a 128 KB
> bootloader), with:
> - Exception vectors: `0x00020000–0x000200F0` (reset `jr 0x000DB8A8`)
> - Interrupt vector table (`INTBP`): `0x00020200`
> - `gp` (`r4`) = `0xFEBEB0F0`, `tp` (`r5`) = `0x00028A34`, `sp` (`r3`) = `0xFEBEB948`
> - Local RAM (`LRAM`): **`0xFEBD0000–0xFEBFFFFF`** (192 KB)
> - Peripheral I/O: **`0xFF000000–0xFFFFFFFF`**
> - Software stack: **Vector AUTOSAR** (`CanIf`, `CanNm`/`CanSM`, `Com`, `PduR`, `E2E P2`, `Rte`) +
>   MATLAB/Simulink-generated customer SWCs (`BAP`, `HVLM`, `LMSF` in `0x0DBA46–0x11E7B4`)

---

## 1. Control Hierarchy (Outer → Inner)

Charging does not flip a single bit — it passes through **five layered gates** in sequence:

```mermaid
flowchart TD
    A["SSM (0x083BD0 / 0x0D7EC0)<br/>Outer ECU Lifecycle FSM"] --> B["CCW Wrapper (0x060932 / 0x059910)<br/>Init & Cyclic Gate for BAP, HVLM, LMSF"]
    B --> C["Hardware & Bus Supervision<br/>Cl30Meas, CanCust, CanMon, OSEM, ISEM"]
    C --> D["E2E Profile 2 + Aggregator<br/>15 RX SignalGroups (0x0CFC08) & Safety Struct 0xFEBDE254"]
    D --> E["LMSF Safety FSM (0x0DC5E2)<br/>& HVLM Simulink Core (0x0DEBAA–0x119C1C)"]
    E --> F["TX 0x566 Packer (0x0D0B60 / 0x0DA5DC)<br/>& Companion DSP Power-Stage Cmd (0x06B96C / 0x06BA88)"]
```

- **Outer ECU FSM (`SSM`, `0x083BD0` / `0x0D7EC0`):** Publishes `SSM_applicationState_m`
  (`0xFEBD083C`), manages `SSM_isHvlmInitialized_m` (`0xFEBD0840`), `SSM_isHvlmActive_m`
  (`0xFEBD0841`), and `SSM_hasDsdlHvlmOpStopped_m` (`0xFEBD0846`). Steps via a 16-entry `jr`
  jump table at `0x000D7EE4` (active distinct state handlers: `1, 3, 6, 7, 9, 10, 12, 13, 14, 15`;
  default/inactive: `0, 2, 4, 5, 8, 11`).
- **Customer Code Wrapper (`CCW`, `0x060932`):** Calls `FUN_00059910()` **only when** all four hold:
  `CCW_executeCustomerSwcInit_m == 0` AND `CCW_BapFirstRun_m == 1` AND `CCW_HvlmFirstRun_m == 1`
  AND `CCW_LmsfFirstRun_m == 1`.
  Init calls (`0x05FDF4`): `BAP` (`0x11E702`), `HVLM` (`0x0DE9B6`), `LMSF` (`0x0DBA46`).
  Shutdown calls (`0x06085E`): `BAP` (`0x11E7B4`), `HVLM` (`0x0E443E`), `LMSF` (`0x0DBB06`).
- **LMSF Safety FSM (`0x0DC5E2`, called by `0x0DBA8E`):** Five-state safety machine
  (`0x02`, `0x04`, `0x08` init, `0x10`, `0x12`) that directly owns the redundant `0x566`
  power-stage-active field (`0xFEBDE262` via `0x0DC104`), `0x566` byte-4 field (`0xFEBDE278` via
  `0x0DC088`), and the `0xA4B5`/`0xD3C2` enable token (`0xFEBDE26E` via `0x0DC1B0`).
- **TX `0x566` Publisher (`0x0D0B60` → `0x0DA276` → `0x0477F0`):** Runs every **10 ticks**
  (`DAT_febd1630 == 10`), validates XOR-inverted safety pairs in `0xFEBDE254`, computes E2E CRC-8,
  and transmits CAN `0x566`.

---

## 2. All Cross-Checks Required to Initiate Charge

### A. CAN RX Integrity, E2E Profile 2 & Timeout Supervision

All normal vehicle RX frames (`0x040`, `0x097`, `0x09C`, `0x0FD`, `0x124`, `0x131`, `0x187`, `0x365`,
`0x391`, `0x3A6`, `0x3AA`, `0x3AF`, `0x3C0`, `0x3D6`, `0x3DB`, `0x3DD`, `0x3DE`, `0x489`, `0x521`,
`0x556`, `0x569`, `0x585`) enter `CanIf_RxIndication` (`0x0B67BC`) → `PduR_CanIfRx` (`0x0C5F20`) →
Vector `COM` (34 RX I-PDUs in table `0x03DBF4`).

**15 of those frames are E2E Profile 2 protected** (`FUN_000DA11C`), using:
- **CRC-8:** **`AUTOSAR CRC8H2F`** (polynomial **`0x2F`**, init **`0xFF`**, xorout **`0xFF`**)
  computed over `frame[1:] + [DataID[frame[1] & 0x0F]]` *(cryptographically verified 3/3 against
  live `capture.json` frames for `0x566`, `0x564`, `0x67E`)*.
- **E2E parameters (all 15 RX + 3 TX):** `MaxDeltaCounterInit = 0x0E` (14),
  `MaxNoNewOrRepeatedData = 0x07`, `SyncCounterInit = 0x01`.
- **E2E return status (`state[5]`):** `0x00` / `0x04` = OK/INITIAL, `0x01` = NO_NEW_DATA,
  `0x02` = CRC mismatch / error (each RX frame also feeds two DEM monitor IDs via
  `FUN_00055A38` / `FUN_00055A64`).

| CAN ID | DLC | Com RX SG | E2E Cfg VA | DataID List (indexed by alive counter `0x0–0xF`) | Role / Notes |
|--------|-----|-----------|------------|--------------------------------------------------|--------------|
| `0x040` | 8 | SG 0 | `0x03FEC4` | `40` (fixed) | Airbag / crash signal |
| `0x097` | 8 | SG 1 | `0x03FEDC` | `3c 54 cf a3 81 93 0b c7 3e df 1c b0 a7 25 d3 d8` | Live charge control / setpoint |
| `0x3AA` | 8 | SG 2 | `0x03FDA4` | `6b 3e 4d 9d f2 b9 be e8 2d 20 38 36 61 17 78 a1` | Vehicle status |
| `0x124` | 8 | SG 3 | `0x03FDBC` | `12 7e 34 16 25 8f 8e 35 ba 7f ea 59 4c f0 88 15` | Charge/HV control |
| `0x6A3` | 8 | SG 4 | `0x03FDD4` | `c1 8b 38 a8 a4 27 eb c8 ef 05 9a bb 39 f7 80 a7` | Network/vehicle info |
| `0x489` | 8 | SG 5 | `0x03FDEC` | `7a 13 f4 e5 c9 07 21 dd 6f 94 63 9b d2 93 42 33` | Vehicle info |
| `0x09C` | 8 | SG 6 | `0x03FE04` | `04 4c 86 ac 03 0d b9 b3 bd 13 62 ab 26 36 23 eb` | Vehicle/powertrain control |
| `0x3AF` | 8 | SG 7 | `0x03FE1C` | `94 6a b5 38 8a b4 ab 27 cb 22 88 ef a3 e1 d0 bb` | Current demand |
| `0x0FD` | 8 | SG 8 | `0x03FE34` | `b4 ef f8 49 1e e5 c2 c0 97 19 3c c9 f1 98 d6 61` | ESP / vehicle speed |
| `0x3C0` | **4** | SG 9 | `0x03FE4C` | `c3` (fixed) | **ZAS / KL15 & KL50** terminal status |
| `0x3A6` | 8 | SG 10 | `0x03FEF4` | `b6 1c c1 23 6d 8b 0c 51 38 32 24 a8 3f 3a a4 02` | **Charge request on/off** |
| `0x0A8` | 8 | SG 11 | `0x03FE64` | `52 8c 50 ee 4f a6 cc cf 7d 2f 98 6b 27 41 9f 93` | Vehicle status |
| `0x3BE` | 8 | SG 12 | `0x03FE7C` | `1f 28 c6 85 e6 f8 b0 19 5b 64 35 21 e4 f7 9c 24` | Vehicle/charging config (41 signals) |
| `0x641` | 8 | SG 13 | `0x03FE94` | `47` (fixed) | Vehicle status |
| `0x187` | 8 | SG 14 | `0x03FEAC` | `7f ed 17 c2 7c eb 44 21 01 fa db 15 4a 6b 23 05` | HV/BMS counter-stamped frame |

**Network/Timeout Gate (`CanMon` & `CanCust`):**
- `CanMon` (`0x056950`, `0x056DA2`, `0x056EAC`, `0x0571D6`, `0x05810C`) tracks per-message
  `everReceived`, `timeoutActive`, `timeoutCounter`, `reportTimeout2Dem`, plus channel-level
  `relevantMessageReceived` and `busOffActive`. Start-up diagnostic mask timer `tDiagStart = 0x32`
  (50 ticks); exit-bus-sleep timer = `0x32` (50 ticks).
- `CanCust_commRequests_m` (`0xFEBDE0A0–0xFEBDE0A6`) is a **7-slot array** of communication
  requests (e.g., slot 2 = KL15, slot 3 = active diagnostics, slot 4 = ChaM sleep-ready).
  Communication is released (`CanCust_wasCommReleased_m = 1`) only when **all 7 slots are 0**
  (`0x05340C`).
- `CanCust_sleepReadyCanByChaM_m` (`0xFEBD00C7`) must be `0` to keep full communication alive
  (`0x055184`).

---

### B. Hardware, Supply, Terminal, Interlock & Thermal Cross-Checks

| Gate | Function VA | RAM Variable(s) | Exact Recovered Condition / Threshold |
|------|-------------|-----------------|---------------------------------------|
| **KL30 12 V supply (UV silent-comm)** | `0x054684` | `Cl30Meas_clamp30_mV_m.smoothedValue` (`0xFEBDEBF8`), `CanCust_silentCommUvCl30_m` (`0xFEBD00C4`) | **Enter silent/UV:** `smoothed_mV < 0x1771` (**≤ 6,000 mV / 6.0 V**). **Exit silent/UV:** `smoothed_mV > 0x1963` (**≥ 6,500 mV / 6.5 V**). Filtered by 5-sample smoother seeded at `0x30D4` (12,500 mV = 12.5 V, `0x05F6E0`). |
| **KL15 ignition valid** | `0x0542D4` | `CanCust_presentKl15Status_l` (`0xFEBD00C8`), `CanCust_presentKl15Timeout_l` (`0xFEBD00C9`) | KL15 signal (`0x07A49E`) = `1` AND timeout flag (`0x05582C`) = `0`. If timeout = `1`, clears comm request slot 2. |
| **KL50 starter cranking inhibit** | `0x054534` | `CanCust_presentKl50Status_l` (`0xFEBD00CA`) | Active only when KL50 signal (`0x07A4AC`) = `1` AND timeout (`0x055880`) = `0`; notifies `0x0660C0(0)` / `0x0660A4(0)` during cranking. |
| **HV interlock loop (open-load / short)** | `0x07026E`, `0x070400`, `0x072106`, `0x0721D6`, `0x0722B4` | `OSEM_cfgILockErrThres_m` (`0xFEBD066C`), `OSEM_cntIlockOlQual_m` (`0xFEBDF6FE`), `OSEM_cntIlockOlQualPP_m` (`0xFEBDF6FF`), `OSEM_cntIlockActuation_m` (`0xFEBDF6FC`), `OSEM_cntIlockDemPreFail_m` (`0xFEBDF700`) | Thresholds loaded from `0x0354FC`/`0x035500` (**`ol = 200` / `cs = 20`** packed `u16` pairs) plus debounce/timing table at `0x03552C–0x035548` (`1000, 5, 1000, 1000, 5, 1000, 2000, 20, 2000`). Open-load qualification = **`0x1E` (30 ticks)**, PP qualification = **`0x1E` (30 ticks)**, DEM pre-fail = **2**, actuation timeout = **500 ticks**. |
| **Coolant & board temp sensors** | `0x068484`, `0x068AE8` | `ISEM_coolWaterTempSensDefect_m` (`0xFEBD038B`), `ISEM_sysBoardTempSensDefect_m` (`0xFEBD038C`), `ISEM_intTempErrStates_m` (`0xFEBDF2A8–AC`) | Each temp error state initialized to `2` (OK/untested); fault state `3` increments `sysBoardTempSensorDefectDebounce_l` (`0xFEBD03A0`). Defect latches after **100 ticks** (`99 < debounce`). |
| **Plug detect / change latch** | `0x0813A2`, `0x083298` | `SSM_wakeupPlugMonState_m` (`0xFEBDF7A8`), `SSM_latestPlugMonState_m` (`0xFEBDF7B8`), `SSM_isPlugChanged_m` (`0xFEBD0848`) | Redundant mirrored comparison between wakeup and latest plug monitor state; change sets `SSM_isPlugChanged_m = 1` and notifies `0x047180(0x800)`. |
| **Internal HW/safety flags fed to `0xCFC08`** | `0x064E6E`–`0x06512E` | `DAT_febdf11b` (`0x064E6E`), `DAT_febdf0b1` (`0x0650BC`), plus 9 sibling getters | Each returns `(value, 0xA4B5/0xD3C2, ~token, status)` into `param_2` (`0xFEBDE254`) and `param_3` (`0xFEBDE280`) before the Simulink charging logic runs. |

---

### C. Safety Redundancy, Integrity & Mode Cross-Checks

The firmware enforces **aggressive AUTOSAR / ISO 26262-style cross-checking** on every charge-critical variable:

1. **Mirrored RAM Variable Checks (all modules):**
   Every safety-critical variable (`SSM_*`, `CCW_*`, `OSEM_*`, `ISEM_*`, `Cl30Meas_*`, `CanCust_*`,
   `CanMon_*`) stores a redundant copy in a separate RAM bank (`0xFEBD0000–0xFEBD0047` or
   `0xFEBDD7xx–0xFEBDD9xx`). Before use, code disables IRQs (`di`), compares primary vs mirror,
   and on mismatch writes the variable pointer to `0xFEBD06B8`, its ASCII name pointer to
   `0xFEBD06BC`, and calls the fault handler `FUN_0007344C(module_id)` (e.g., `0x9D` = SSM,
   `0x17` = OSEM, `0xA4` = CanMon, `0xA5` = CanCust, `0xA9` = CCW).

2. **Hamming-Distance Boolean Tokens (`0xA4B5` = TRUE, `0xD3C2` = FALSE):**
   Used across `LMSF` (`0x0DC2C4–0x0DC5E2`), `0x064E6E`/`0x0650BC`, and the `0x566` enable gate
   (`0xFEBDE26E` → `0x047A0A`). Verified by `FUN_000DDBD4`: any value other than `0xA4B5` or
   `0xD3C2` triggers fault `FUN_000DE7DA()`.

3. **XOR-Inverted Output Cross-Check Before TX `0x566` (`FUN_000D0B60`, lines 188–249):**
   ```c
   // 0x566 byte 3 bits 7:5 (power-stage active bit 0x20):
   if ((param_2[0x0e] ^ param_2[0x12]) == 0xFFFF)
       tx_566.b3_power_active = (uint8_t)param_2[0x0e];
   else { tx_566.b3_power_active = 0; Dem_Set(0x135, FAIL); Fault(0xA3, 2); }

   // 0x566 byte 4/5 field:
   if ((param_2[0x14] ^ param_2[0x18]) == 0xFFFF)
       tx_566.field_0c = param_2[0x14] >> 1;
   else { tx_566.field_0c = 0; Dem_Set(0x135, FAIL); Fault(0xA3, 2); }

   // 0x566 charge-enable flag (0x047A0A):
   if      (param_2[0x1a] == 0xA4B5) enable = 1;
   else if (param_2[0x1a] == 0xD3C2) enable = 0;
   else { Dem_Set(0x135, FAIL); Fault(0xA3, 2); /* hold previous */ }

   // 0x566 byte 4 bits 1:0:
   if ((param_2[0x24] ^ param_2[0x28]) == 0xFFFF)
       tx_566.field_06 = (uint8_t)param_2[0x24];
   else { tx_566.field_06 = 0; Dem_Set(0x135, FAIL); Fault(0xA3, 2); }
   ```
   Any single-bit corruption in `0xFEBDE254` forces the power-stage-active command to `0` and
   latches **DEM event `0x135`**.

4. **LMSF State-Machine Guard & Integrity Check (`FUN_000DC5E2` + `FUN_000DC73E`):**
   - Each LMSF state has a unique 16-bit signature checked against `_DAT_febe8498`:
     `0x02 ↔ 0xA348`, `0x04 ↔ 0x9F6F`, `0x08 ↔ 0x3A4F`, `0x10 ↔ 0x286F`, `0x12 ↔ 0xD40A`.
   - From init state `0x08` → `0x04`: requires `0xF8454 != 0xFC67` (`0xDC4D8 == 0xA4B5`),
     `0xDC5BE == 0xD3C2`, `0xDC592 == 0xD3C2` (`0xFEBE8454 != 0x5AC6`), `0xDC566 == 0xD3C2`,
     AND `_DAT_febe83d6 == 0x173E`.
   - From `0x04` → `0x12`: requires `0xDC5BE == 0xD3C2`, `_DAT_febe83d6 == 0x173E`, AND
     `_DAT_febe83d2 == 0x12` (`0xDC4AC == 0xA4B5`).
   - From `0x04` → `0x10`: requires `_DAT_febe83d2 == 0x14` AND timer `_DAT_febe837c > DAT_00045426`.
   - Stay in `0x12` (else drop to `0x02`): requires `_DAT_febe8384 >= DAT_00045420` (**`2950`**).
   - Background fault latch (`0xDD0CA`): trips `_DAT_febe8446 = 0xA4B5` if `_DAT_febe83c0` stays
     outside `[DAT_0004540A, DAT_0004540C]` (**`[8000, 16000]`** mV, i.e. **8.0–16.0 V** KL30) for `> 5000` ticks (`DAT_00045408`).
   - 12 redundant 10 ms timers ticked by `FUN_000DBB3A` (overflow sentinel `0x2491`).

5. **FSM / ROM / RAM / Watchdog / Diagnostic Mode Inhibits:**
   - `SSM_fsmCrc32_m` (`0xFEBD0830`) & `SSM_intEvCrc32_m` (`0xFEBD0834`): CRC-32 computed via
     `FUN_000CE71E` over `0x15C` bytes of FSM state (`0xFEBDF810`) and `0x10` bytes of internal
     event data (`0xFEBDF7C8`).
   - `ROMCheck_data_m` (`0xFEBDF78C`) & `RAMCheck_sdata_m` (`0xFEBDF784`): continuous memory tests.
   - `SSM_wasWdtrsOnStartup_m` (`0xFEBD083E`) / `SSM_watchdogTestFailed_m` (`0xFEBD083F`):
     checks watchdog signature `0x12345678` (WDTRS) / `0x87654321` (test failed) via `0x061C00`.
   - `SSM_paramChangeModeActive_m` (`0xFEBD084B`): active when both `0xFEBD0838` and `0xFEBD083A`
     equal **`0xB00B`** (`-0x4FF5`, `0x082DB4`).
   - `CanCust_bIsDiagnosisActive_m` (`0xFEBD00C2`): blocks/manages comm request slot 3 (`0x053990`).
   - `SSM_hasDsdlHvlmOpStopped_m == 1` (`0x05971E`): **immediately forces** `0xFEBDE262 = 0`
     (clears `0x566` power-stage-active bit) and `0xFEBDE278 = 2`.

---

### D. Companion DSP Power-Stage Handshake

`FUN_000D2B70` (called inside `0x059910`) passes the safety-checked command down to the
power-stage / DSP driver layer:
- `FUN_0006B96C((short)(param_2[0x14] - 0x3FC))` — clamps/forwards the current/power setpoint
  (offset `0x3FC = 1020`), updates DEM events `0x34` / `0x35`, and compares against limit
  `_DAT_febd03f2`.
- `FUN_0006BA88(enable)` — forwards the `0xA4B5`/`0xD3C2` boolean (`1` or `0`, requires
  `DAT_febd042f == 0` and `< 4`) to `DAT_febd042e`.
- `FUN_0006B94E(param_3[0x1C])` — scales setpoint × 10 if `< 0x3FE` (1022 = SNA).
- **Important scope note:** Internal PFC/LLC switching control, AC mains synchronization, and
  fine-grained analog protection thresholds executed on the companion **DSP** (`SSM_dspFlashCpuReq_m`)
  are not contained in `obc_pflash.bin`.

---

## 3. Verified `0x566` TX Bit Layout & E2E Configs

### TX Frame Map (verified byte-for-byte against `capture.json`)

| CAN ID | COM RAM Buf | ROM Init Bytes | `capture.json` Sample | E2E Cfg VA | DataID List |
|--------|-------------|----------------|-----------------------|------------|-------------|
| **`0x566`** | `0xFEBE489C` (`buf[99]`) | `00 00 fc cb f8 ef 3f 00` | `dc 1e fe 01 fa 07 00 a0` | `0x04504C` | `13 e5 07 dd 94 9b 93 33 70 1a 9a b5 ea 04 7e d4` |
| `0x565` | `0xFEBE48A4` (`buf[100]`) | `fe e0 00 7e 0a 08 80 ff` | `00 00 00 00 0e 08 80 ff` | — | — |
| `0x17F00044` | `0xFEBE48C4` (`buf[104]`) | `20 44 00 00 00 00 00 00` | `20 44 00 00 00 00 00 00 80` | — | — |
| **`0x564`** | `0xFEBE48CC` (`buf[105]`) | `00 70 ff fe fb 0f fe fe` | `d1 04 ff fe fb 0f ff fe` | `0x03FF0C` | `24` (fixed) |
| **`0x67E`** | `0xFEBE48D4` (`buf[106]`) | `00 00 fe 01 06 00 00 38` | `86 14 ff 01 3b 00 00 f0` | `0x03FF24` | `25` (fixed) |
| `0x38B` | `0xFEBE48DC` (`buf[107]`) | `fe 01 fe bc f2 ca ab 7f` | `fe 01 fe bc f2 ca ab 7f` | — | — |

### `0x566` Exact Byte/Bit Packing (from `FUN_000DA5DC` + `FUN_000D0B60`)

| Byte | Bits | Source Field (`param_1` of `0x0477F0`) | Meaning / Source |
|------|------|----------------------------------------|------------------|
| 0 | 7:0 | `param_1[1]` | E2E Profile 2 CRC-8 (`CRC8H2F`, poly `0x2F`, init/xor `0xFF`) |
| 1 | 3:0 | `param_1[0x12]` | E2E alive counter (`0x0–0xF`) |
| 1 | 4 | `param_1[4]` | Status bit |
| 1 | 5 | `param_1[0x10]` | Status bit |
| 1 | 6 | `param_1[2]` | Status bit (`param_3 + 0x10`) |
| 1 | 7 | `param_1[3] & 1` | Low bit of `param_1[3]` |
| 2 | 0 | `(param_1[3] >> 1) & 1` | High bit of `param_1[3]` |
| 2 | 7:1 | `param_1[0x0E] & 0x7F` | 7 bits of measurement/phase |
| 3 | 0 | `param_1[0x0E] >> 7` | Bit 0 of state byte (`0x01` STANDBY/STARTUP) |
| 3 | 1 | `param_1[0x0F] & 1` | Bit 1 of state byte (`0x02` SHUTDOWN/STEADY) |
| 3 | 3:2 | `param_1[5] & 3` | Bits 3:2 of state byte (`0x04` CHARGING phase) |
| 3 | 4 | `param_1[0x11] & 1` | Bit 4 of state byte |
| **3** | **7:5** | **`param_1[0]`** | **Power-stage active (`0x20` when `param_2[0x0E]==1`, XOR-checked vs `param_2[0x12]`)** |
| 4 | 1:0 | `param_1[6] & 3` | XOR-checked vs `param_2[0x28]` |
| 4 | 7:2 | `param_1[0x0C] & 0x3F` | `param_2[0x14] >> 1` (XOR-checked vs `param_2[0x18]`) |
| 5 | 1:0 | `param_1[0x0C] >> 6` | Top 2 bits of `param_1[0x0C]` |
| 5 | 3:2 | `param_1[0x0D] & 3` | Status/setpoint bits |
| 5 | 7:4 | `param_1[0x0A] & 0x0F` | Status/enable nibble |
| 6 | 3:0 | `param_1[0x0A] >> 4` | Low nibble of enable/status byte |
| 6 | 5:4 | `param_1[0x0B] & 3` | Bits 5:4 of byte 6 |
| 6 | 7:6 | `param_1[8] & 3` | Top 2 bits of byte 6 |
| 7 | 5:0 | `param_1[8] >> 2` | Status bits |
| 7 | 7:6 | `param_1[9] & 3` | Top 2 bits of byte 7 |

---

## 4. Practical Implications for Bench Charge-Start

To get the OBC past **STANDBY (`0x01`) → STARTUP (`0x21`) → RAMP-UP (`0x25`) → STEADY (`0x26`)**
on a bench, **every** layer below must be satisfied simultaneously:
1. **Valid E2E Profile 2 CRCs + rolling alive counters** (`AUTOSAR CRC8H2F`, poly `0x2F`,
   init/xor `0xFF`, exact DataID lists above) on all required vehicle RX messages — especially
   `0x040` (no crash), `0x3C0` (KL15 on, KL50 off), `0x097`, `0x124`, `0x187`, `0x3A6` (charge
   request), and `0x3AF` (current demand). Static replays without incrementing alive counters and
   recomputed CRCs fail `FUN_000DA11C` within 7 repeated frames (`MaxNoNewOrRepeatedData = 7`).
2. **All hardware safety loops clean:** 12 V KL30 comfortably above **6.5 V** (no UV silent mode),
   HV interlock loop closed (not open-load > 200 / short < 20 for 30 ticks), valid plug/CP/PP state,
   and coolant/board temp sensors connected & in range.
3. **No diagnostic / parameter-change inhibit** and **no active fault / DEM `0x135` / watchdog
   recovery** holding `SSM_hasDsdlHvlmOpStopped_m = 1`.
4. **Companion DSP power stage healthy** and able to execute the `FUN_0006B96C`/`FUN_0006BA88`
   command during the ~19 s STARTUP precharge/handshake phase.
