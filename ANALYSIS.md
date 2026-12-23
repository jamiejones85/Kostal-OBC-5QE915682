# OBC firmware analysis — `5QE915682` SW 4531 (Kostal single-phase MQB OBC)

> [!IMPORTANT]
> **Architecture & hardware note (updated from full Ghidra decompilation):** This image (`FL_5QE915682_4531_OBC.odx`, SW `4531`, `EV_OBCSinglPhaseKLOMQB15P`, HW `5QE915682BB/BS/BT` & `5QE915685A/B`) is
> **Renesas RH850** (`V850:LE:32:default`), **load base `0x00020000`** (`LRAM 0xFEBD0000–0xFEBFFFFF`,
> `IO 0xFF000000–0xFFFFFFFF`, reset `0x000DB8A8`, `gp=0xFEBEB0F0`, `tp=0x00028A34`) — **not**
> Infineon TriCore TC1782 at `0x80000000`. Note that the physical bench unit (`5QE915682AF`, HW `H40`,
> SW `4013`, `EV_OBCSinglPhaseKLOMQB12P`) *does* use an **Infineon TriCore `K-TC1782N-320`**, sharing the
> same Vector AUTOSAR CAN/E2E/application stack. See
> [RENESAS_CHARGE_PROTOCOL.md](RENESAS_CHARGE_PROTOCOL.md) for the complete start/remain-in-charge
> specification and [CHARGE_CROSS_CHECKS.md](CHARGE_CROSS_CHECKS.md) for the layered cross-checks,
> E2E Profile 2 DataIDs, and safety structures.

Analyzed binary (not included): `obc_pflash.bin`, 1,933,312 B, RH850 PFLASH, load base **`0x00020000`**
(previously misidentified as TC1782 `0x80000000`).

## Memory / content map (file offsets; VA = file offset + `0x00020000`)
| range | entropy | content |
|-------|---------|---------|
| `0x000000–0x000100` | — | boot/descriptor header / exception vectors (reset `jr 0x000DB8A8`) |
| `0x000100–~0x120000` | 6.2–6.8 | **Renesas RH850 code** |
| `0x008000–0x02C000` | — | interrupt/trap vector tables + **symbol/measurement name pool** (`0x010000–0x020000`) |
| `0x01B720–0x01BF68` | — | **Vector CanIf RX/TX config tables** (VA **`0x03B720–0x03BF68`**, see below) |
| `0x117B84–0x11B1A4` | — | `.data` ROM init image (VA `0x137B84` → RAM `0xFEBD0000`, size `0x3620`, incl. HVLM cal `0x638` B @ `0x1395FC`) |
| `0x140000–0x1C0000` | ≈1.5 | calibration / lookup tables |
| `0x1C0000–0x1D8000` | 4.6 | identification/dataset block (`5QE915682`, `OBC KOSTAL`, `EV_OBCSinglPhaseKLOMQB15P`) |

## CAN interface map (from the CanIf config table @ `0x03B720`)
Records are 12 bytes: `{CAN-ID, acceptance-mask, MO#/flags, list}`. 11-bit mask `0x07FF` = standard,
`0x9FFFFFFF`/`0xDFFFFFFF` = 29-bit extended.

**RX — IDs the OBC listens for (standard):**
`0x7DF` (OBD functional), **`0x744`** (UDS physical req), `0x703`, `0x700`, `0x6BB`, `0x6B7`,
`0x6B2`, `0x6A3`, `0x643`, `0x641`, `0x5F0`, `0x5EA`, `0x5E7`, `0x585`, `0x569`, `0x556`, `0x521`,
`0x489`, `0x3DE`, `0x3DD`, `0x3DB`, `0x3D6`, `0x3C0`, `0x3BE`, `0x3AF`, `0x3AA`, `0x3A6`, `0x391`,
`0x365`, `0x187`, `0x131`, `0x124`, `0x0FD`, `0x0A8`, `0x09C`, `0x097`, `0x040`.
Extended RX: `0x244`, `0x552B`-masked, `0xFF20`, `0x2501`, `0x2500`, `0x1110`, `0x2E00`, `0x2600`, `0x2200`.

**TX — IDs the OBC sends:** `0x7AE` (UDS resp, DLC8), `0x044`, `0x244`, `0x594`, and the
**status/state broadcast block** (`0x03BF24–0x03BF60`): **`0x67E`, `0x566`, `0x565`, `0x564`, `0x38B`**
(+ one extended `0x92DD5472`). These carry the OBC state bytes seen on the bench.

A ~153-entry 12-byte sub-table at `0x03BA38–0x03BF24` is the per-PDU TX descriptor list.

## Control architecture (recovered from embedded symbol names)
The firmware is AUTOSAR-style with named RAM measurement variables. Key modules:

- **SSM — System State Machine (the master FSM).** Main variable **`SSM_applicationState_m`**.
  Supporting state: `SSM_stateOnWakeup_m`, `SSM_stateBeforeComputation_m`, `SSM_wakeupPlugMonState_m`,
  `SSM_latestPlugMonState_m`, `SSM_isPlugChanged_m` (plug detect), `SSM_timer_m.{time_ms,evid,periodic}`
  (state timer), `SSM_fsmCrc32_m` (FSM integrity), `SSM_isWdtrs_m`/`SSM_watchdogTestFailed_m`/
  `SSM_wasWdtrsOnStartup_m` (watchdog-reset handling), `SSM_rstReq*` (reset requests),
  `SSM_dspFlashCpuReq_m` (→ there is a companion **DSP** for the PFC/LLC power stage).
- **HVLM — High-Voltage Line Manager** (DC/contactor side): `SSM_isHvlmActive_m`,
  `SSM_isHvlmInitialized_m`, `SSM_hasDsdlHvlmOpStopped_m`, `SSM_rstReqHvLgState_m`; wrapped by
  **CCW** (Customer Code Wrapper): `CCW_{Hvlm,Bap,Lmsf}FirstRun_m`, `CCW_deactivate*`, `CCW_testmode*`,
  `CCW_executeCustomerSwc{Init,Shutdown,ReInitLmsf}_m`. (LMSF = mains/line-side function, BAP = cluster display protocol.)
- **OSEM — interlock & error supervision:** `OSEM_moduleState_m`, `OSEM_errDetState_m`,
  HV **interlock** loop monitoring `OSEM_cntIlock*`, `OSEM_cfgILockErrThres_m.{ol,cs}ThresValue`,
  and charge-LED error state `OSEM_ledErrStateDbnc_m.*`.
- **ISEM — thermal/sensor supervision (water-cooled OBC):** `ISEM_coolWaterTempSensDefect_m`,
  `ISEM_sysBoardTempSensDefect_m`, `ISEM_intTempErrStates_m`, `ISEM_adcValues_m`.
- **Cl30Meas — KL30 (+12V battery) supply monitor:** `Cl30Meas_clamp30_mV_m.*` (filtered mV),
  `Cl30Meas_clamp30Unfilterd_mV_m`.
- **CanCust / CanMon — CAN network management:** KL15/KL50 ignition status
  (`CanCust_presentKl15Status_l`, `CanCust_presentKl50Status_l`), wake/sleep
  (`CanCust_sleepReadyCanByChaM_m`, `CanCust_silentCommUvCl30_m`), per-message timeout supervision
  (`CanMon_msgState_m.{timeoutActive,timeoutCounter,everReceived,reportTimeout2Dem}`), bus-off handling.
- **Ill — charge-indicator LED:** `Ill_ledState_m`, `Ill_ledMode_m`, PWM brightness
  (`Ill_maximumBrightnessDutyCycle_m`, `Ill_phaseLenght_cycles_m`, `Ill_seqPhase_m`).
- **ROMCheck / RAMCheck — memory self-tests:** `ROMCheck_data_m.{romState,checksum,hardcodedChecksum,romAddress}`.

## State machine — where it lives
The charging state machine is **SSM**, keyed on `SSM_applicationState_m`, computed each cycle from
`SSM_stateBeforeComputation_m` + plug/wake inputs + HVLM/OSEM/ISEM status, timed by `SSM_timer_m`.
The resulting state is published on CAN via the `0x564/0x565/0x566/0x67E` TX buffers.

## Next step to trace transitions (needs seeded disassembly)
Ghidra auto-analysis found 0 functions because a raw binary has no seeded entry point. To get the
FSM: re-run headless disassembling the code region (and the vector-table targets), create functions,
then locate the routine that writes `SSM_applicationState_m` — its `switch` on the state enum is the
transition table. Tie names→RAM addresses via the code xrefs (there is no inline name↔address table;
names are a packed pool consumed by the measurement/XCP layer).
