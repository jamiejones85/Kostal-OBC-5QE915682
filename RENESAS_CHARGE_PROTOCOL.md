# Renesas RH850 Charge Protocol — Start & Remain-in-Charge Conditions (`5QE915682` SW 4531)

Extracted from Ghidra 11.4.2 headless disassembly/decompilation of `obc_pflash.bin` (1,933,312 B, **Renesas RH850** `V850:LE:32:default`, load base `0x00020000`, `LRAM 0xFEBD0000–0xFEBFFFFF`, `.data` ROM `0x137B84` → RAM `0xFEBD0000`, size `0x3620`) and cross-checked against live bench captures ([capture.json](capture.json), [dids.json](dids.json)).

> [!IMPORTANT]
> **Hardware / Firmware Scope**
> - **This document's binary (`obc_pflash.bin`, SW `4531`, `2019-12-16`, `EV_OBCSinglPhaseKLOMQB15P`):** **Renesas RH850**, targeting HW variants `5QE915682BB`, `5QE915682BS`, `5QE915682BT`, `5QE915685A`, `5QE915685B`.
> - **Physical bench unit (`5QE915682AF`, HW `H40`, SW `4013`, built `01.02.18`, `EV_OBCSinglPhaseKLOMQB12P`):** **Infineon TriCore `K-TC1782N-320`** (confirmed by PCB marking and UDS `DID F1AF` showing Infineon MCAL vendor `0x0011` + Vector BSW `0x001E`).
> - **Shared AUTOSAR/CAN/E2E stack (live-verified on the `AF` bench unit):** `0x38B` idle payload, `AUTOSAR CRC8H2F` E2E Profile 2 (including **all 16/16 rolling DataIDs for `0x566`**, fixed `0x24` for `0x564`, fixed `0x25` for `0x67E`), and TX frames `0x566`/`0x564`/`0x565`/`0x67E`/`0x38B` match byte-for-byte. Individual calibration thresholds (timers, temperatures, derating points) are exact for **SW `4531`** and may differ slightly on SW `4013`.

For the outer ECU/SSM architecture, mirrored-RAM checks, XOR safety pairs (`0xFEBDE254`), and companion DSP handshake, see [CHARGE_CROSS_CHECKS.md](CHARGE_CROSS_CHECKS.md).

---

## 1. RX CAN Signal Map, E2E Profile 2 & CanMon Timeouts

- **CanIf RX table:** `0x03B720` (47 entries, stride 12 B) — covers all 34 Vector `COM` RX I-PDUs (`0x00..0x21`).
- **COM RX signal table:** `0x03C2A0` (322 signals, `0x000..0x141`, stride 16 B).
- **E2E Profile 2 (`FUN_000DA11C`):** `AUTOSAR CRC8H2F` (poly `0x2F`, init `0xFF`, xorout `0xFF`) over `frame[1:] + [DataID[frame[1] & 0x0F]]`; `MaxDeltaCounterInit = 14 (0x0E)`, `MaxNoNewOrRepeatedData = 7 (0x07)`, `SyncCounterInit = 1`.
- **CanMon timeout table:** `0x033A34` (39 entries `[0x00..0x26]`, stride 6 B: `{u16 timeout_ticks, u16 dem_id, u16 channel}`). `tDiagStart = 0x32` (50 ticks). At the 10 ms `CanMon`/CCW task period, `51/101/201/501` ticks correspond to **510 / 1,010 / 2,010 / 5,010 ms** (standard MQB 0.5 / 1 / 2 / 5 s + 1 tick margin).

### 1.1 E2E-Protected Charging & Vehicle RX Frames

| CAN ID | DLC | SG | Timeout (ticks) | DEM ID | E2E DataID List (`0x0..0xF`) | Key Signal Layout (LE bit start : len, init) |
|--------|-----|----|----------------|--------|------------------------------|----------------------------------------------|
| `0x040` | 8 | 0 | — | — | `40` (fixed) | CRC `0:8`, BZ `8:4`, 28 status/crash bits (`12:4` init `0x8`, `24:1` init `1`, `26:1` init `1`, `38:1` init `1`, `57:7` init `0x7F`) |
| `0x097` | 8 | 1 | — | — | `3c 54 cf a3 81 93 0b c7 3e df 1c b0 a7 25 d3 d8` | CRC `0:8`, BZ `8:4`, **`0x04E` `12:12` (init `0xFFE`), `0x04D` `24:12` (init `0xFFE`)**, `0x04C` `36:3` (init `7`), `0x03D` `42:7`, 16 flag bits |
| `0x3AA` | 8 | 2 | `101` (CM `0x13`) | `0x000` | `6b 3e 4d 9d f2 b9 be e8 2d 20 38 36 61 17 78 a1` | CRC `0:8`, BZ `8:4`, four 10-bit words `12:10`, `22:10`, `32:10`, `42:10` (all init `0x3FF`), `52:4` (init `0xE`), `56:8` (init `0xFE`) |
| `0x124` | 8 | 3 | `51` (CM `0x14`) | `0x161` | `12 7e 34 16 25 8f 8e 35 ba 7f ea 59 4c f0 88 15` | CRC `0:8`, BZ `8:4`, four 10-bit words `12:10`, `22:10`, `32:10`, `42:10` (init `0x3FF`), `52:1`, `53:11` (init `0x7FE`) |
| `0x6A3` | 8 | 4 | `501` (CM `0x15`) | `0x000` | `c1 8b 38 a8 a4 27 eb c8 ef 05 9a bb 39 f7 80 a7` | Network/vehicle info (E2E SG 4 wrapper `0x04B8D4`) |
| `0x489` | 8 | 5 | `101` (CM `0x17`) | `0x000` | `7a 13 f4 e5 c9 07 21 dd 6f 94 63 9b d2 93 42 33` | Vehicle info (E2E SG 5 wrapper `0x04B9AA`) |
| `0x09C` | 8 | 6 | `51` (CM `0x18`) | `0x03A` | `04 4c 86 ac 03 0d b9 b3 bd 13 62 ab 26 36 23 eb` | CRC `0:8`, BZ `8:4`, `12:12` (`0xFFE`), `24:10` (`0x3FE`), `34:3` (`7`), `42:10`, `53:11`, 5 flag bits |
| `0x3AF` | 8 | 7 | `101` (CM `0x19`) | `0x017` | `94 6a b5 38 8a b4 ab 27 cb 22 88 ef a3 e1 d0 bb` | CRC `0:8`, BZ `8:4`, **`0x07C` `12:8` (init `0xFE`), `0x07E` `20:10` (init `0x3FE`), `0x079` `30:5`, `0x081` `35:8` (init `0xFE`)**, `43:8`, 5 flag bits (`51..55`), `56:8` |
| `0x0FD` | 8 | 8 | `201` (CM `0x04`) | `0x00D` | `b4 ef f8 49 1e e5 c2 c0 97 19 3c c9 f1 98 d6 61` | CRC `0:8`, BZ `8:4`, `12:10` (`0x3FE`), `25:3` (`6`), `32:16` (`0xFFFE`), 22 status bits (ESP/vehicle speed) |
| `0x3C0` | **4** | 9 | `201` (CM `0x05`) | `0x00B` | `c3` (fixed) | CRC `0:8`, BZ `8:4`, `12:4`, 16 terminal/ignition bits (`16..31`, incl. KL15/KL50) |
| `0x3A6` | 8 | 10 | — | — | `b6 1c c1 23 6d 8b 0c 51 38 32 24 a8 3f 3a a4 02` | CRC `0:8`, BZ `8:4`, charge flags (`12..15`, `19`, `23`, `40`), `16:3` (`7`), `20:3` (`7`), `24:8`, `32:2`, `34:3` (`7`), `37:3`, `41:23` |
| `0x0A8` | 8 | 11 | — | — | `52 8c 50 ee 4f a6 cc cf 7d 2f 98 6b 27 41 9f 93` | CRC `0:8`, BZ `8:4`, `12:9` (`0x1FE`), `21:9` (`0x1FE`), `30:10` (`0x3FE`), `40:7`, `47:1` (`1`), `48:16` |
| `0x3BE` | 8 | 12 | `201` (CM `0x08`) | `0x00C` | `1f 28 c6 85 e6 f8 b0 19 5b 64 35 21 e4 f7 9c 24` | Vehicle/charging config (41 signals, E2E SG 12 wrapper `0x04BF30`) |
| `0x641` | 8 | 13 | `501` (CM `0x0A`) | `0x160` | `47` (fixed) | Vehicle status (E2E SG 13 wrapper `0x04C156`) |
| `0x187` | 8 | 14 | `201` (CM `0x25`) | `0x11E` | `7f ed 17 c2 7c eb 44 21 01 fa db 15 4a 6b 23 05` | CRC `0:8`, BZ `8:4`, `12:3`, `15:1`, `16:3`, `24:3`, `27:5`, `32:16`, `49:3`, `52:2`, `55:9` (`0x1FE`) |

### 1.2 Additional Non-E2E Supervised RX Frames (`0x033A34`)

| CanMon Index | CAN ID | Timeout (ticks) | DEM ID | Ch |
|--------------|--------|----------------|--------|----|
| `0x02` | `0x5F0` | `201` | — | 255 |
| `0x03` | `0x643` | `501` | `0x00E` | 1 |
| `0x06` | `0x6B7` | `501` | — | 255 |
| `0x0B` | `0x131` | `501` | — | 255 |
| `0x0C` | `0x391` | `201` | `0x11F` | 1 |
| `0x0F` | `0x521` | `201` | — | 255 |
| `0x10` | `0x585` | `501` | — | 255 |
| `0x11` | `0x365` | `201` | `0x117` | 1 |
| `0x16` | `0x6BB` | `501` | — | 255 |
| `0x1A` | `0x3DB` | `101` | — | 255 |
| `0x1B` | `0x3DD` | `101` | — | 255 |
| `0x1C` | `0x3DE` | `101` | — | 255 |
| `0x1D` | `0x569` | `501` | — | 255 |
| `0x21` | `0x5E7` | `501` | `0x11B` | 1 |
| `0x22` | `0x5EA` | `501` | — | 255 |
| `0x23` | `0x1A55552B` | `501` | — | 255 |
| `0x24` | `0x3D6` | `101` | — | 255 |

*(CanMon indices `0x00`, `0x01`, `0x07`, `0x09`, `0x12`, `0x26` carry DEM IDs `0x169`, `0x012`, `0x0F5`, `0x11D`, `0x169`, `0x169` with timeouts `201/501/51/501/501/101` ticks.)*

---

## 2. Hardware, Sensor & Interface Inputs

| Subsystem | Function / Table VA | Decoded Processing & Thresholds |
|-----------|---------------------|---------------------------------|
| **HW Part-Number Whitelist** | `FUN_000D1EE6` @ `0x043144` | Compares 11-byte ECU HW PN against: `'5QE915685A '`, `'5QE915685B '`, `'5QE915682BB'`, `'5QE915682BT'`, `'5QE915682BS'`. Match returns `0x173E`; mismatch returns `0x5AC6`, **blocking LMSF** from `0x08 → 0x04 → 0x12`. |
| **KL30 Supply (B+)** | `0x054684` (CanCust UV) / `0x0DD0CA` (LMSF) | **CanCust silent-comm UV:** enter `≤ 6,000 mV` (`0x1771`), exit `≥ 6,500 mV` (`0x1963`). **LMSF operating window:** **`[8,000, 16,000] mV` (8.0–16.0 V)** (`0x04540A`–`0x04540C`); out-of-range `> 5,000 ms` (`0x045408`) latches fault `0xFEBE8446 = 0xA4B5`. |
| **Control Pilot (CP)** | `0x0D43F8` (`CpVS_cntCpVltgGlitches_m`), `FUN_000ED87A` | `1,000 mV` glitch threshold, `20`-tick (`0x14`) debounce; readings `< 450 mV` (`0x1C2`) clamped to `0`. Requires `1.0 kΩ` series EVSE output impedance for S2 B2↔C2 handshake (see **Section 8.2**). |
| **Proximity Pilot (PP) / Cable Current** | `0x06AD18`, `0x06ACD4`, `FUN_0010506E`, table `0x045720` | PP raw `/ 100` quantized into 4 bands (`<12 → 0`, `13..37 → 1`, `38..62 → 2`, `≥63 → 3`). `0x06ACD4` remaps via `0x034DC0` (`[3,3,0,1,0]`). Current limit table **`DAT_00045720` = `[6, 10, 13, 16, 32] A`** (indexed in `FUN_000F7C4C`, fallback `0x3F` = 63 A/SNA if index ≥ 5). Constant resistor bands in **Section 8.1**. |
| **Plug Lock H-Bridge & Feedback** | `0x0D26E0`, `0x0D27BE`, `FUN_0010E9C6`, `FUN_000FEC98`/`FUN_000FD70A` | Actuator drive pulse timed to `20` ticks (`0x14`). Primary 4-band & secondary 2-band feedback thresholds and bench resistor values in **Section 8.3**. |
| **HV Interlock (`OSEM`)** | `0x07026E..0x0722B4`, `0x0354FC..0x035548` | Open-load threshold `200`, short-circuit threshold `20`; open-load & PP qualification `30` ticks (`0x1E`), DEM pre-fail `2`, actuation timeout `500` ticks. |
| **Temperatures (`ISEM`)** | `0x084712`, `0x068484`, `0x068AE8` | Offset `+40 °C` (`+0x28`), range `-40..+215 °C`, SNA `0x7FFE`/`0x7FFF`. Sensor defect latches after `100` ticks (`debounce > 99`). |
| **AC Input V / I** | `0x06ABFA`, `0x06AC30` | Valid when `_DAT_febd0420 < _DAT_febd03be` and `DAT_febd0490 > 1`; AC V scaled `/ 10` (invalid/SNA = `0xFFFE`). |
| **DC Output V / I** | `0x06AC9E`, `0x06AC60`, `0x06AE04` | Valid when `_DAT_febd0420 < _DAT_febd03c0` and `DAT_febd0478 > 1`; DC I clamped at `0x7FFF` (`0x7FFE` invalid), DC V scaled `/ 10`. Live limit check in `0x06AE04` runs when `DAT_febd042e == 1`. |
| **Charge-Port LEDs (`Ill`)** | `0x06627A`, `0x0661A2`, `FUN_0010B7EA` | Driven by `_DAT_febea454` / `_DAT_febea450` (cal `+0x200 = 2000`, `+0x448 = 100`). |

---

## 3. Conditions Required to Start Charge Mode

Charging starts only when **all five layers** below pass in sequence.

### Layer 1 — System / Boot / Comms Preconditions
1. **Supply & Terminals:** KL30 within **`8.0–16.0 V`** (and `> 6.5 V` to clear `CanCust_silentCommUvCl30_m`). `KL50` starter cranking inactive.
2. **ECU Mode:** `CCW_executeCustomerSwcInit_m == 0`, `CCW_{Bap,Hvlm,Lmsf}FirstRun_m == 1`, `SSM_hasDsdlHvlmOpStopped_m == 0`, `SSM_paramChangeModeActive_m == 0` (neither `0xFEBD0838` nor `0xFEBD083A` == `0xB00B`).
3. **HW & Integrity:** HW PN in 5-entry whitelist (`0x043144` → `0x173E`); `ROMCheck` / `RAMCheck` / `SSM_fsmCrc32_m` / `SSM_intEvCrc32_m` OK; watchdog self-test passed (`SSM_watchdogTestFailed_m == 0`).
4. **Network & E2E:** `CanCust_sleepReadyCanByChaM_m == 0`, at least one active slot in `CanCust_commRequests_m[0..6]`, E2E Profile 2 OK/INITIAL (`0x00`/`0x04`) and no CanMon timeout on required vehicle/charge frames (`0x040`, `0x097`, `0x124`, `0x3A6`, `0x3AF`, `0x3C0`, `0x0FD`, `0x3AA`, `0x3BE`, `0x187`).

### Layer 2 — LMSF Safety Gate (`0x0DC5E2`, 10 ms tick)
1. **State `0x08` (INIT) → `0x04` (READY):**
   - `0xFEBE8454 != 0xFC67` (`0xDC4D8 == 0xA4B5`) and `!= 0x5AC6` (`0xDC592 == 0xD3C2`)
   - `0xDC5BE == 0xD3C2`, `0xDC566 == 0xD3C2`, AND `_DAT_febe83d6 == 0x173E` (HW PN OK)
2. **State `0x04` (READY) → `0x12` (ACTIVE / CHARGING):**
   - `0xDC5BE == 0xD3C2`, `_DAT_febe83d6 == 0x173E`, AND mode request `_DAT_febe83d2 == 0x12` (`0xDC4AC == 0xA4B5`)
   - Safety inputs valid: `_DAT_febe8408` (`0xFEBDE9A0`), `_DAT_febe83fc` (`0xFEBDE998`), `_DAT_febe8402` (`0xFEBDE9A8`) not latched to `0xA4B5`, `_DAT_febe840e != 6`, status `== 0x173E` (and not `0x89CC` for `> 2,000 ms`).

### Layer 3 — HVLM Calibration & Current Arbitration
- **HVLM default calibration struct:** `0x638` bytes loaded from **RAM `0xFEBD1A78` / ROM `0x001395FC`** (`FUN_0011D042`, header `u16[2] = 0x0038`).
- **Pre-check / DC-enable timer (`FUN_000F42EC`):** Voltage delta between `*in_stack_00000034` and `*in_stack_00000038 * 4` within **`±cal[0x412]` (`±1`)**; timer `_DAT_febe9aec` must exceed **`cal[0x1AA] + cal[0x204]` = `50 + 500 = 550 ms`** before enabling downstream latch.
- **Current limit arbitration (`FUN_000F7C4C`):** Takes minimum of PP cable limit (`DAT_00045720 = [6, 10, 13, 16, 32] A`), CP/EVSE PWM limit, vehicle/CAN limit, and thermal derating limit (`FUN_00119C1C`).
- **Plug-lock / HV-enable FSM (`FUN_000F5BD6`, `_DAT_febe9b80`):** Transitions `0 → 2 → 3 → 8 → 10/11 → 4` with debounce timers (`cal[0x4AA] = 20` → 2 s, `cal[0x4A1] = 10` → 1 s, `cal[0x515] = 1`, `cal[0x4F5] = 2` → 2 s) and mode gate `cal[0x57E] = 1` / `cal[0x580] = 2`.

### Layer 4 — HVLM Main Charging Sequence FSM (`FUN_000F8822`, `_DAT_febe9c34`, 10 ms tick)

Progression from idle to active charging (with exact **reason codes** stored in `DAT_febe9c6b`):

| Step | State | Required Condition to Advance | Timeout | Reason Code (`9c6b`) |
|------|-------|-------------------------------|---------|----------------------|
| 1 | `0x13` (Startup Wait) | `iVar14 == 0` (no stop/inhibit), `bVar23 == false` (no fault), `*param_23 == 1`, `DAT_febe9c80 == 0`, `cVar17 == 1` | `cal[0x4B7]` = **15 s** (1,500 ticks) | OK → `0x02` (`0x0D`) |
| 2 | `0x0D` (Prep / Lock) | `iVar14 == 0`, `bVar23 == false`, `*param_23 == 1`, NOT `(9c80==1 && cVar17==1)`, `*param_12 == 1` | — | OK → `0x03` (`0x14`), sets `9c5c=1, 9c5d=1, 9c5f=1` |
| 3 | `0x14` (HV Ready) | `iVar14 == 0`, `bVar23 == false`, `*param_23 == 1`, `*param_8 == 1 && *param_12 == 1` | — | OK → `0x04` (`0x0E`) |
| 4 | `0x0E` (Power Stage Handshake) | `iVar14 == 0`, `bVar23 == false`, `*param_23 == 1`, `9c80==0 && cVar17==1`, `*param_8 == 1 && *param_13 == 1` | `cal[0x4B8]` = **20 s** (2,000 ticks) | OK → `0x05` (`0x0A`), sets `9c61=1` |
| 5 | `0x0A` (Ramp Init) | `iVar14 == 0`, `bVar23 == false`, `9c80==0 && cVar17==1` | — | OK → `0x06` (`0x16`), seeds `9c54 = cal[0x3E6]` (`1`) |
| 6 | `0x16` (Pre-Charge / Enable) | `iVar14 == 0`, `bVar23 == false`, `9c80==0 && cVar17==1` | — | OK → `0x06` (`0x08`), clears `9c65=0` |
| 7 | `0x08` (Confirm Active) | `iVar14 == 0`, `bVar23 == false`, `9c80==0 && cVar17==1`, **`*param_6 == 1 && *param_23 == 3`** | `250` ticks = **2.5 s** | OK → **`0x07` (State `0x07` = ACTIVE CHARGING)** |

### Layer 5 — Power-Stage & `0x566` Output Cross-Checks (`FUN_000D0B60`)
Before transmitting `0x566` (every 10 ticks) and enabling the DSP:
- `(param_2[0x0E] ^ param_2[0x12]) == 0xFFFF` → `0x566` power-stage active bit
- `(param_2[0x14] ^ param_2[0x18]) == 0xFFFF` → `0x566` field_0c
- `(param_2[0x24] ^ param_2[0x28]) == 0xFFFF` → `0x566` field_06
- `param_2[0x1A] == 0xA4B5` → charge enable `1` (`0xD3C2` = `0`; anything else latches **DEM `0x135`** and calls `Fault(0xA3, 2)`).
- DSP setpoint offset = `0x3FC` (`1020`, `0x045400`).

---

## 4. Conditions Required to Remain in Charge Mode & Abort / Derating Matrix

### 4.1 Continuous Invariants in Active Charge State (`0x07` in `FUN_000F8822`)

Every **10 ms tick** in state `0x07`, **all** of the following must remain true or the FSM exits immediately:

| Condition Checked | If Violated → Action | `DAT_febe9c6b` Code | Flags Set |
|-------------------|---------------------|---------------------|-----------|
| `iVar14 == 0` *(no external stop/inhibit: `*param_7 != 0 \|\| *param_9 != 0 \|\| *param_10 == 0`)* | **Graceful stop** (`FUN_000F8730`) | `0x7E` (`'~'`) | `9c57 = 1` |
| `bVar23 == false` *(`*param_26 == 0 && in_70 == 0 && in_74 == 0`)* | **Hard abort** (`FUN_000F8730`) | `0x7F` | `9c5a = 1`, `9c58 = 1` |
| NOT `(*param_23 == 4 && in_78 == 1)` | **Hard abort** (`FUN_000F8730`) | `0x7F` | `9c5a = 1`, `9c58 = 1` |
| `DAT_febe9c80 == 0` *(all 6 latched fault bytes `9c59` & `9c59 && *param_26` are 0)* | **Hard abort** (`FUN_000F8730`) | `0x80` | `9c58 = 1` |
| `cVar17 == 1` *(enable debounce timer `cal[0x4C2]` held)* | **Hard abort** (`FUN_000F8730`) | `0x80` | `9c58 = 1` |
| NOT `((*param_23 == 4 && in_78 == 0) \|\| *param_11 == 1)` | **Pause / ramp-down** → state `0x06` (`2.5 s` timeout → `0x81`) | `0x0A` | `9c63 = 1`, `9c5c = 0` |

### 4.2 Startup / Handshake Abort & Timeout Reason Codes (`FUN_000F8822`)

- **State `0x13` (15 s timeout):** timeout → `0x64 ('d')`, stop `iVar14` → `0x65 ('e')`, fault `bVar23` → `0x66 ('f')`, `*param_23 != 1` → `0x67 ('g')`, `9c80` → `0x68 ('h')`, `cVar17==0` → `0x32 ('2')`.
- **State `0x0D`:** stop → `0x69 ('i')`, fault → `0x6A ('j')`, `*param_23 != 1` → `0x6B ('k')`, `9c80 && cVar17` → `0x6C ('l')`, wait `*param_12` → `'3'`/`'4'`.
- **State `0x14`:** stop → `0x6D ('m')`, fault → `0x6E ('n')`, `*param_23 != 1` → `0x6F ('o')`, `9c80 && cVar17` → `0x70 ('p')`, wait `*param_8/*param_12` → `0x37 ('7')`.
- **State `0x0E` (20 s timeout):** timeout → `0x71 ('q')` + `9c62=1`, stop → `0x72 ('r')`, fault → `0x73 ('s')`, `*param_23 != 1` → `0x74 ('t')` + `9c62=1`, `9c80 || !cVar17` → `0x75 ('u')`.
- **State `0x0A`:** stop → `0x76 ('v')`, fault → `0x77 ('w')`, `9c80 || !cVar17` → `0x78 ('x')`.
- **State `0x16` / `0x08` (2.5 s timeout in `0x08`):** stop → `0x79 ('y')`, fault → `0x7A ('z')`, `*param_23==4 && in_78==1` → `0x7B ('{')`, `9c80 || !cVar17` → `0x7C ('|')`, timeout → `0x7D ('}')`.
- **State `0x06` (2.5 s timeout):** timeout → `0x81` (`-0x7F`), `9c5a=1, 9c58=1`.
- **Sub-FSM `0x0F` / `0x12` / `0x0C` (retry/wait states):** hold `9c5d=0` with codes `'8'`, `'<'`, `'B'`.
- **Auxiliary shutdown sub-FSM (`_DAT_febe9c38`):** timeout `cal[0x4EA] = 2` → **2.0 s** (200 ticks); `2 → 3` when `*param_23 == 4 && *param_24 == 2`, `3 → 4` when `*param_11 == 1 || DAT_febe9c7b == 1`.

### 4.3 Continuous Safety / Fault Cutoffs (`LMSF`, `SSM`, `CanMon`, `OSEM`, `ISEM`)

- **LMSF active-state watchdog (`0x0DC47A`):** In LMSF state `0x12`, if timer `_DAT_febe8384 >= 2,950 ms` (`0x045420`), drops to **`0x02` (SAFE-OFF)**.
- **LMSF delayed shutdown (`0x04 → 0x10`):** `_DAT_febe83d2 == 0x14` for `> 10,000 ms` (`0x045426`).
- **LMSF fault latch (`_DAT_febe847a = 0xA4B5`):** Immediately triggers `0x0DD7AA` (zeroes DSP setpoint `0xFEBE8434`, sets DSP enable token `0xFEBE843A = 0xD3C2`) and `0x0DD30C → 0x0DD602` (clears `0x566` power-stage-active bit `0xFEBE8424 = 0`). Latched on:
  - Any `0xA4B5` fault on `_DAT_febe8408` (`0xFEBDE9A0`), `_DAT_febe83fc` (`0xFEBDE998`), `_DAT_febe8402` (`0xFEBDE9A8`), or `_DAT_febe840e == 6` (`0xFEBDE8EE`)
  - Status `!= 0x173E` (immediate) or `== 0x89CC` (`-0x7634`) for **`> 2,000 ms`** (`0x045422`)
  - KL30 outside `[8,000, 16,000] mV` for **`> 5,000 ms`** (`0x045408`)
  - Cross-measurement drift `|meas_83c0 - meas_83d8|` or `|meas_83c0 - meas_83ba|` `> 2,000` (`0x04540E`) for **`> 10,000 ms`** (`0x045406`)
- **`SSM_hasDsdlHvlmOpStopped_m == 1` (`0x05971E`):** Immediately forces `0xFEBDE262 = 0` and `0xFEBDE278 = 2`.
- **Thermal Derating (`FUN_00119C1C`):**
  - **Nominal DC voltage divisors (`cal[0x05C/5E/60]`):** `336 V`, `342 V`, `347 V` (`P_in / V_dc → I_dc`, `0x640 = 1600` factor for power input).
  - **Temperature breakpoints (`cal[0x3F2..0x3F7]` minus `0x37`):** `[25, 30, 45, 55, 105, 110] - 55` = **`[-30, -25, -10, 0, +50, +55] °C`** (compared against `(T_raw - 80) * 0.5 °C`).
  - **Derating current curves (`cal[0x39D..0x3D9]`):** e.g. `3 A`, `10–11 A`, `34–35 A` breakpoints interpolated linearly between temperature zones; output capped at `0x3FC0` with `0x7FC` zero-offset bias.
  - **Additional high-temp cutoff:** `cal[0x471] + 0x2B = 77 + 43 = 120` in `FUN_000F8822`.

---

## 5. LMSF Safety Calibration Summary (`0x045400–0x045432`)

| ROM Addr | Value | Meaning / Usage |
|----------|-------|-----------------|
| `0x045400` | `1020` (`0x3FC`) | DSP current/power setpoint zero-offset |
| `0x045406` | `10000` ms | Cross-measurement delta fault debounce |
| `0x045408` | `5000` ms | KL30 out-of-range fault latch timer |
| `0x04540A` | `8000` mV | KL30 minimum valid voltage (**8.0 V**) |
| `0x04540C` | `16000` mV | KL30 maximum valid voltage (**16.0 V**) |
| `0x04540E` | `2000` mV | Max allowed `|meas_83c0 - meas_83d8/83ba|` |
| `0x045410` | `500` ms | Startup mode-selection timeout (`0x0DC946`/`0x0DC9A6`) |
| `0x045412` | `500` | Lower check on `_DAT_febe83de` (`0x0DCBC8`) |
| `0x045414` | `1500` | Lower check on `_DAT_febe83e4` (`0x0DCBC8`) |
| `0x045416` | `10500` | Upper check on `_DAT_febe83e4` (`0x0DCBC8`) |
| `0x04541C` | `550` ms | Debounce gating `_DAT_febe842a` (`0x0DD4DE`/`0x0DD570`) |
| `0x04541E` | `500` ms | Timeout when `_DAT_febe83d2 == 8` (`0x0DC802`) |
| `0x045420` | `2950` ms | Max duration in LMSF state `0x12` before dropping to `0x02` |
| `0x045422` | `2000` ms | Invalid-status (`0x89CC`) timeout |
| `0x045424` | `5000` | Initial reference `_DAT_febe844e` (compared against `_DAT_febe83cc` by profile: `0x173E` = **75–90%**, `0x74FA` = **52–72%**, `0x3E4F` = **82–96%**) |
| `0x045426` | `10000` ms | `0x04 → 0x10` shutdown delay (`_DAT_febe83d2 == 0x14`) |

**LMSF State Signatures (`_DAT_febe8498`):** `0x02 ↔ 0xA348`, `0x04 ↔ 0x9F6F`, `0x08 ↔ 0x3A4F`, `0x10 ↔ 0x286F`, `0x12 ↔ 0xD40A`.

---

## 6. TX Telemetry Reference (Verified Against `capture.json`)

From `CanIf` TX table (`0x03BF24–0x03BF60`) and `COM` TX signal table (`0x03EB54`, stride 16 B):

| CAN ID | COM PDU | E2E DataID (`CRC8H2F`) | Idle Sample (`capture.json`) | Verified Bitfields (LE startBit:len) |
|--------|---------|------------------------|------------------------------|--------------------------------------|
| **`0x566`** | `0x63` (14 sigs) | Rolling **@`0x04504E`**: `13 e5 07 dd 94 9b 93 33 70 1a 9a b5 ea 04 7e d4` *(16/16 live-verified)* | `dc 1e fe 01 fa 07 00 a0` | `CRC` `0:8`, `BZ` `8:4`, `0x070` `12:1` (`1`), `0x071` `13:1`, `0x09A` `14:1`, `0x068` `15:2`, `0x07B` `17:9` (`0xFF`), `0x079` `26:2`, `0x07D` `28:1`, `0x07F` `29:3`, `0x09F` `32:2` (`2`), `0x09B` `34:10` (`0x1FE`), `0x08F` `44:10` (`0`), `0x069` `54:10` (`0x280`) |
| **`0x564`** | `0x64` (13 sigs) | Fixed **`0x24`** (@`0x03FF0C`, *live-verified*) | `d1 04 ff fe fb 0f ff fe` | `CRC` `0:8`, `BZ` `8:4` *(E2E)*, `0x0A4` `12:4`, `0x090` `24:7` (`0x7E`), `0x07E` `31:1` (`1`), `0x073` `32:2` (`3`), `0x0A0` `34:2` (`2`), `0x09D` `36:2` (`3`), `0x08A` `38:2` (`3`), `0x072` `42:2` (`3`), `0x08D` `49:3` (`7`), `0x06E` `52:1` (`1`), `0x078` `53:1` (`1`), `0x07A` `54:10` (`0x3FB`) |
| **`0x565`** | `0x65` (21 sigs) | None | `00 00 00 00 0e 08 80 ff` | `0x091` `12:9`, `0x08B` `21:2`, `0x0A3` `23:3`, `0x06C` `26:3`, `0x000` `29:1`, `0x075` `30:9` (`0x38`), `0x09C` `39:1`, `0x001` `40:1`, `0x002` `41:1`, `0x003` `42:2` (`2`), `0x09E` `44:1`, `0x077` `45:2`, `0x0A1` `47:1`, `0x08C` `48:2`, `0x0A2` `50:2`, `0x004` `52:2`, `0x08E` `54:2` (`2`), `0x07C` `56:5` (`0x1F`), `0x074` `61:1` (`1`), `0x06D` `62:1` (`1`), `0x06F` `63:1` (`1`) |
| **`0x67E`** | `0x66`/`0x67` (paired) | Fixed **`0x25`** (@`0x03FF24`, *live-verified*) | `86 14 ff 01 3b 00 00 f0` | `CRC` `0:8`, `BZ` `8:4` *(E2E)*; remaining fields carry charge-state/diag flags (PDUs `0x66`/`0x67` define 9 identical signals at `31:3..57:7`). |
| **`0x38B`** | `0x6C` (CanIf `0x016C`) | None | `fe 01 fe bc f2 ca ab 7f` | Static idle vector matching `capture.json` across 150/150 frames. |

---

## 7. DC Output Voltage, Current & Power Limits (SW `4531`)

Extracted from the DSP interface layer (`0x06AE04`, `0x06B94E`, `0x06B96C`, `0x06BAF2`, `0x06DC02`, `0x06DCD8`, `0x06DF24`, `0x06DF52`, `0x06DFD0`, `0x06E3BE`), `.data` ROM defaults (`0x137B84` → `0xFEBD0000`), and the HVLM default calibration struct (`0x001395FC`). Internal PFC/LLC analog protection thresholds inside the companion **DSP** binary are outside `obc_pflash.bin`; calibration values on `5QE915682AF` (TriCore SW `4013`) may differ slightly.

### 7.1 DC Output Voltage & Current Bounds

| Parameter | Value | Raw (`.data` / ROM) | Function(s) | Behavior / Fault |
|-----------|-------|---------------------|-------------|------------------|
| **DC Output Voltage — Hard Min (UV Fault)** | **`220.0 V DC`** | `0x0898` (`2200`, `0.1 V/bit`) | `FUN_0006DFD0`, `FUN_0006E3BE` | `< 220.0 V` for `1,000` ticks latches `DAT_febdf51e = 1` + **DEM `0x31`**; clears above `220.0 V`. |
| **DC Output Voltage — Operating Min** | **`275.0 V DC`** | `_DAT_febd0428 = 2750` (HVLM `cal[+0x03A] = 2750`) | `FUN_0006AE04` | Live under-voltage check during active charging (`DAT_febd042e == 1`). |
| **DC Output Voltage — Operating Max** | **`450.0 V DC`** | `_DAT_febd0426 = 4500` (`0x1194`) | `FUN_0006AE04`, `FUN_0006DCD8` | Live over-voltage check; blocks active state above `450.0 V`. |
| **DC Output Voltage — Hard Max (OV Fault)** | **`450.0 V DC`** (`> 450.0 V`) | `0x1195` (`4501`, `0.1 V/bit`) | `FUN_0006DFD0` | `>= 450.1 V` for `200` ticks (`DAT_febd043e`) forces fault cutoff. |
| **DC Output Voltage — Setpoint Window** | `0–1,021 V` (`1,022` = SNA) | `0x03FE` (scaled `×10` → `0.1 V`) | `FUN_0006B94E` | Stored at `_DAT_febd0456`; `FUN_0006DC02` latches `DAT_febdf511 = 1` if `V_dc > V_set` for `3,000` ticks (`_DAT_febd03f0`). |
| **DC Output Voltage — Presence Hysteresis** | `20.0 / 25.0 V` | `_DAT_febd03ec = 200`, `_DAT_febd03ee = 250` | `FUN_0006BF7E` | Low-voltage detection hysteresis (shared with AC voltage). |
| **DC Output Current — Min Command / Floor** | **`1.0 A DC`** | `DAT_febd0441 = 10`, `_DAT_febd0408 = 10` (`0.1 A/bit`) | `FUN_0006B96C`, `FUN_0006BAF2`, `FUN_0006DE20` | Commands `< 1.0 A` are forced to `0.0 A` (`0.1–0.9 A` trips **DEM `0x35`**); `FUN_0006BAF2` floors computed `I_dc_max` at `1.0 A`. |
| **DC Output Current — Max** | **`12.0 A DC`** | `_DAT_febd03f2 = 120` (HVLM `cal[+0x03C] = 120`) | `FUN_0006B96C`, `FUN_0006AE04` | Commands `> 12.0 A` are clamped to `12.0 A`, set `DAT_febdf514 = 1`, and trip **DEM `0x34`**; live overcurrent check in `FUN_0006AE04`. |
| **DC Output Current — Active Logging Floor** | `1.0 A DC` | `_DAT_febd0422 = 10` | `FUN_0006DE42` | Increments persistent counter every `100` ticks while `I_dc >= 1.0 A`. |

### 7.2 Max Power & AC Input Bounds (Derating Corner)

| Parameter | Value | Raw (`.data` / ROM) | Function(s) | Notes |
|-----------|-------|---------------------|-------------|-------|
| **Max DC Output Power** | **`3,300 W` (3.30 kW)** | `_DAT_febd0406 = 3300` | `FUN_0006BAF2` | `P_dc = min(3300 W, I_ac_lim × V_ac × 0.93)` (93% efficiency constant `0x5D / 100`). |
| **AC Input Voltage — Min (UV)** | **`90.0 V AC`** | `_DAT_febd0410 = 900`, `_DAT_febd0414 = 900` | `FUN_0006DCD8`, `FUN_0006DC86`, `FUN_0006DF24`, `FUN_0006C098` | Trips **DEM `0x11A`** below `90.0 V` (clears above `_DAT_febd0416 = 10.0 V` when valid). |
| **AC Input Voltage — Max (OV)** | **`264.0 V AC`** | `_DAT_febd0412 = 2640`, `_DAT_febd0418 = 2640` | `FUN_0006DCD8`, `FUN_0006DF52`, `FUN_0006C104` | Trips **DEM `0x39`** above `264.0 V` after `_DAT_febd041a = 200` ticks. |
| **AC Input Current Coding (PP)** | `[6, 10, 13, 16, 32] A` | `DAT_00045720` | `FUN_000F7C4C` | Cable current limit; arbitrated with CP PWM and thermal derating (`FUN_00119C1C`). |

### 7.3 Resulting DC Output Current vs. Pack Voltage (`min(12.0 A, 3300 W / V_dc)`)

| DC Pack Voltage | Max DC Output Current | Limiting Factor |
|-----------------|-----------------------|-----------------|
| `275.0 V` | **`12.0 A`** | Both current cap (`12.0 A`) & power cap (`3300 W / 275 V = 12.0 A`) |
| `336.0 V` | `9.8 A` | Power cap (`3300 W`) |
| `400.0 V` | `8.25 A` | Power cap (`3300 W`) |
| `450.0 V` | `7.3 A` | Power cap (`3300 W`) |

---

## 8. Charge-Port Signals — CP, PP & Port Lock Bench Requirements (`SW 4531`)

Extracted from the HVLM default calibration struct (`0x001395FC`) and handlers `FUN_0010506E` (PP), `FUN_000ED87A` (CP / IEC 61851-1 FSM), `FUN_0010E9C6` (primary 4-band lock feedback), and `FUN_000FEC98` / `FUN_000FD70A` (secondary 2-band switch feedback).

### 8.1 Proximity Pilot (PP) — Constant Resistance & Exact Bands (`FUN_0010506E`)

- **Constant signal allowed:** **Yes.** PP decoding is purely level-based; the firmware does not require seeing an unplugged → plugged transition from boot.
- **Implied internal circuit (`cal[0x08E..0x102]`):** `V_mV = cal × (0x1E800 / 0x3D09) × 1000 / 16384`. The calibration assumes a **`5.00 V` pull-up through `R_pu,int = 1.0 kΩ`** connected to a Type 2 vehicle inlet that has a permanent **`4.7 kΩ`** resistor from `PP` to `PE/GND` in parallel with the cable coding resistor (`R_c`).

| Decoded PP State | Cal Offsets (lo..hi) | Voltage Window @ 5.00 V | Effective `R_eff` to GND | `R_c \|\| 4.7 kΩ` | Bare `R_c` (no `4.7 kΩ`) |
|------------------|----------------------|-------------------------|--------------------------|-------------------|--------------------------|
| **Open (no inlet / wire break)** | `0x0EE..0x0A2` | `4,980 – 5,200 mV` | `> 250 kΩ` | Open | Open fault |
| **Unplugged (inlet `4.7 kΩ` only)** | `0x0F8..0x0AC` | `3,921 – 4,317 mV` | `3,634 – 6,319 Ω` | `4.7 kΩ` (`4,123 mV`, OK) | Unplugged |
| **13 A cable (`1,500 Ω \|\| 4.7 kΩ`)** | `0x0DC..0x08E` | `2,491 – 2,818 mV` | `993 – 1,292 Ω` | `1,137 Ω` (`2,660 mV`, OK) | `3,000 mV` (**FAULT**) |
| **20 A cable (`680 Ω \|\| 4.7 kΩ`)** | `0x0E0..0x092` | `1,731 – 1,986 mV` | `530 – 659 Ω` | `594 Ω` (`1,863 mV`, OK) | `2,024 mV` (**FAULT**) |
| **32 A cable (`220 Ω \|\| 4.7 kΩ`)** | `0x0E4..0x096` | `798 – 933 mV` | `190 – 229 Ω` | `210 Ω` (`868 mV`, OK) | `902 mV` (OK) |
| **63 A cable (`100 Ω \|\| 4.7 kΩ`)** | `0x0E8..0x09C` | `408 – 481 mV` | `89 – 107 Ω` | `98 Ω` (`446 mV`, OK) | `455 mV` (OK) |
| **Short to GND** | `0x100..0x0B4` | `0 – 242 mV` | `< 51 Ω` | Short | Short fault |

- **Practical bench recommendation:**
  - Without a Type 2 inlet's built-in `4.7 kΩ` resistor, bare **`1,500 Ω`** (13 A) and **`680 Ω`** (20 A) resistors land outside the firmware's voltage windows and trigger a PP fault.
  - Easiest single resistor from `PP` to `GND`: **`200 Ω` or `220 Ω`** (codes **32 A**, lands cleanly inside `190–229 Ω` even without `4.7 kΩ`, and never bottlenecks the 3.3 kW / 16 A single-phase OBC).
  - For lower current limits without a `4.7 kΩ` inlet resistor, use **`1.1 kΩ`** (13 A), **`560–620 Ω`** (20 A), or **`100 Ω`** (63 A) — or wire a permanent **`4.7 kΩ`** resistor across `PP–GND` in parallel with standard IEC 61851-1 cable resistors.

### 8.2 Control Pilot (CP) — Constant 1 kHz PWM Requirement (`FUN_000ED87A`)

- **Constant 1 kHz PWM allowed:** **Yes.** A steady 1 kHz `±12 V` square wave (10–96% duty, e.g., `26.7%` ≈ 16 A, `53.3%` ≈ 32 A) can run continuously **provided it is fed through a `1.0 kΩ` series resistor** (standard IEC 61851-1 EVSE output impedance).
- **Why the `1.0 kΩ` series resistor is mandatory:** `FUN_000ED87A` enters State B2 at **`+9 V`** (OBC's internal `2.74 kΩ` load) and closes internal switch **S2** (parallel `1.3 kΩ` → `882 Ω` combined) to pull the positive peak down to **`+6 V`** (State C2). Driving the CP pin from a stiff `+9 V` or stiff `+6 V` source without the `1.0 kΩ` series resistor breaks the B2 ↔ C2 handshake.

### 8.3 Port Lock Feedback — Constant Behavior, Voltage Bands & Resistance

The HVLM application implements **two** KL30-referenced (ratiometric) lock-feedback paths.

#### Primary 4-Band Ratiometric Lock Feedback (`FUN_0010E9C6`, ADC `FUN_0008CF5C` → `0xfebe9118`)

Thresholds scale ratiometrically with KL30 (shown at **12.0 V**). Debounce is `20 ms` (`cal[0x20C] × 20` / `cal[0x20E]`); staying between bands for **`> 2.13 s`** (`cal[0x212]`) latches an implausibility fault.

| Band | Cal Offsets (lo..hi) | Voltage @ 12.0 V KL30 | % of KL30 (center) | `R_ext / R_pu,int` (center) | Flags / Effect on Charging |
|------|----------------------|-----------------------|--------------------|-----------------------------|----------------------------|
| **Band 1 — Open / Fault** | `0x116..0x0C8` | `10.94 – 12.00 V` | `91.2 – 100.0%` | `> 10.3×` | `DAT_febea566 = 1` (**blocks S2 / aborts charging**) |
| **Band 2 — Locked** | `0x118..0x0CA` | **`8.88 – 10.23 V`** | **`74.0 – 85.3%`** (`79.7%` / `9.56 V`) | **`2.85 – 5.79×`** (**`3.91×`**) | `DAT_febea56a = 1`, `DAT_febea566 = 0` (**allows S2 / charging**) |
| **Band 3 — Unlocked** | `0x11C..0x0CE` | **`3.09 – 4.37 V`** | **`25.7 – 36.4%`** (`31.1%` / `3.73 V`) | **`0.35 – 0.57×`** (**`0.45×`**) | `DAT_febea566 = 0` (allows S2 only if `cal[0x600] == 0`) |
| **Band 4 — Short to GND** | `0x11A..0x0CC` | `0.00 – 0.07 V` | `0.0 – 0.6%` | `< 0.01×` | `DAT_febea566 = 1` (**blocks S2 / aborts charging**) |
| **Between bands `> 2.13 s`** | `cal[0x212]` | — | — | — | Implausibility fault: `DAT_febea566 = 1` (**blocks S2 / aborts charging**) |

- **Charging gate & constant-level behavior:**
  - `FUN_000ED87A` (State B2 → C2 and active State C2) checks `*param_15 == 0` (`DAT_febea566 == 0`, no sensor fault). No edge/transition is required by `FUN_000ED87A`.
  - In `SW 4531`, the stricter lock-confirm gates in `FUN_000F5BD6` are disabled by calibration (`cal[0x62E] = 1`, `cal[0x600] = 0`, `cal[0x614] = 0`), and `FUN_000E6984` writes `0` (ROM `0x045689..0x045696`) to the hardware H-bridge driver bytes (`0xFEBDE2C2..0xFEBDE2CD`).
  - **Holding Band 2 (Locked, ~79.7% KL30 / ~9.56 V @ 12 V)** satisfies `FUN_000ED87A` **and** any variant where `cal[0x600] == 1` (such as potentially `SW 4013`). At boot (`Case 0 → Case 9 → Case 4`), `FUN_0010E9C6` attempts to unlock/home it (up to 5 retries) and sets a stuck-lock status via `FUN_0010E46E`, but keeps `DAT_febea566 = 0` and reports locked (`0xfebea53b = 1`).
  - **Holding Band 3 (Unlocked, ~31.1% KL30 / ~3.73 V @ 12 V)** passes `FUN_000ED87A` in `SW 4531` (`cal[0x600] = 0`) while triggering 3 lock-drive retries (`cal[0x5A7] = 1`, `cal[0x588] = 3`), but would **block** charging on any variant with `cal[0x600] == 1`.

- **Resistance needed for Locked & Unlocked (depends on on-PCB KL30 pull-up `R_pu,int`):**
  - The firmware only measures ADC voltage, so the exact external resistor `R_ext` to GND depends on the OBC PCB's internal KL30 pull-up `R_pu,int`.
  - **Quick bench measurement:** with KL30 powered and lock-sense open, measure `V_open` (~KL30). Connect a known test resistor `R_test` (e.g., `1 kΩ`) from the lock-sense pin to GND, measure `V_pin`, and compute:
    $$R_{\text{pu,int}} = R_{\text{test}} \times \left(\frac{V_{\text{open}}}{V_{\text{pin}}} - 1\right)$$

| Internal Pull-Up `R_pu,int` | **Locked** `R_ext` Range (center E24) | **Unlocked** `R_ext` Range (center E24) |
|-----------------------------|----------------------------------------|------------------------------------------|
| `470 Ω` | `1.34 – 2.72 kΩ` (**`1.8 kΩ`**) | `163 – 269 Ω` (**`220 Ω`**) |
| `1.0 kΩ` | `2.85 – 5.79 kΩ` (**`3.9 kΩ`**) | `346 – 573 Ω` (**`470 Ω`**) |
| `1.2 kΩ` | `3.42 – 6.95 kΩ` (**`4.7 kΩ`**) | `415 – 688 Ω` (**`560 Ω`**) |
| `1.5 kΩ` | `4.28 – 8.69 kΩ` (**`5.6 kΩ`**) | `519 – 859 Ω` (**`680 Ω`**) |
| `2.2 kΩ` | `6.27 – 12.7 kΩ` (**`8.2 kΩ`**) | `761 – 1,260 Ω` (**`1.0 kΩ`**) |
| `3.3 kΩ` | `9.41 – 19.1 kΩ` (**`12 kΩ`**) | `1.14 – 1.89 kΩ` (**`1.5 kΩ`**) |
| `4.7 kΩ` | `13.4 – 27.2 kΩ` (**`18 kΩ`**) | `1.63 – 2.69 kΩ` (**`2.2 kΩ`**) |

- If `R_pu,int` is very high impedance (weak sense input), drive the pin with a **ratiometric KL30-to-GND resistor divider** set to **~79.7% of KL30** (`~9.56 V` @ 12 V) so it tracks KL30 automatically.
- **`SW 4013` (`5QE915682AF`) bench caveat:** If boot-time unlock retries log a stuck-lock DTC or prevent charging on TriCore `SW 4013`, toggle the divider/resistor **Unlocked → Locked** once after plug-in or connect an OEM VW charge-port lock actuator.

#### Secondary 2-Band Switch Feedback (`FUN_000FEC98` + `FUN_000FD70A`, wrapper `0x000FD2CE`, ADC `FUN_0008CFB2` → `0xfebe90fc`)

| State | Voltage @ 12.0 V KL30 | Mode 3 Window | Bench Wiring |
|-------|-----------------------|---------------|--------------|
| **High (unlocked / open)** | `10.94 – 11.82 V` | `10.59 – 12.16 V` | Leave open (internal pull-up) |
| **Low (locked)** | **`0.00 – 0.50 V`** | `0.00 – 2.50 V` | Tie directly to **GND (`0 Ω` / `< 50 Ω`)** |
| **Between bands `> 2.13 s`** | `cal[0x1F2]` | — | Sets sensor fault |

- Holding the 2-band input at **constant GND** requires no transition; both motor-drive flags (`DAT_febe95b5`, `DAT_febe95b7`) remain `0`.

