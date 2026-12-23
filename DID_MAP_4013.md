# Live UDS DID Map — Kostal OBC 5QE915682, SW 4013 (bench unit)

Captured from the physical bench unit (logic board only, no HV, no power stage)
via read-only UDS service 0x22 sweep (`did_sweep.py`), TX 0x744 / RX 0x7AE.
Raw results: `did_sweep_4013.json`.

> **Important:** this is the **4013** firmware's live DID set. The reverse-engineered
> firmware image is **4531** and its DID map differs (see divergence note below).
> Values here are a single STANDBY-state snapshot on a bench with no vehicle bus.

Sweep: ranges `F180-F1FF, 0200-06FF, 1000-1FFF` (5504 DIDs).
Result: **100 served**, 5335 `NRC 0x31` (requestOutOfRange / unknown),
1 `NRC 0x22` (conditionsNotCorrect = 0x1525), 68 no-reply (see below).

## Identification block (decoded)
| DID | Field | ASCII / value | Raw |
|-----|-------|---------------|-----|
| F186 | Active session | 01 (default) | `01` |
| F187 | VW spare part no | `5QE915682AF` | 3551453931353638324146 |
| F189 | SW version | `4013` | 34303133 |
| F18A | Supplier | `Kostal` | 4b6f7374616c |
| F18B | HW/build date | 2018-02-01 | `180201` |
| F18C | ECU serial | `0102180AT0001C` | 3031303231383041543030303143 |
| F191 | VW HW part no | `5QE915682AF` | 3551453931353638324146 |
| F192 | Supplier HW ver | `------` | 2d x6 |
| F193 | Supplier SW ver | `------` | 2d x6 |
| F195 | SW version (bin) | 13 94 13 93 | 13941393 |
| F197 | ECU name | `OBC KOSTAL` | 4f4243204b4f5354414c202020 |
| F19E | ODX name | `EV_OBCSinglPhaseKLOMQB12P` | … |
| F1A0 | VW system name/ver | `V03935260RR` | 5630333933353236305252 |
| F1A3 | HW variant | `H40` | 483430 |
| F1AA | Supplier id | `J1050` | 4a31303530 |
| F1AB | ASAM/cal | `01094013` | 3031303934303133 |
| F1AF | Structured table (203 B) | DTC/event config map | see JSON |

## Coding / config candidates
The DIDs the 4531 **WriteDataByIdentifier (0x2E)** handler (`FUN_0008561a`)
special-cases — `0x0409`, `0x040A`, `0x0600`, `F182`, `F1AF` — are all present
and readable live. These are the realistic coding targets; writing needs the
extended session + SecurityAccess unlock.

| DID | Snapshot | Notes |
|-----|----------|-------|
| 0x0401 | `00` | write-handler range |
| 0x0407 | `00010001` | |
| 0x0409 | `0001` | **write-handler special-cased** |
| 0x040A | `0001` | **write-handler special-cased** |
| 0x040F | `00010000` | |
| 0x0410 | `0f` | |
| 0x04FC / 0x04FE | `000000` | |
| 0x0600 | `11 50 60 00 20 00` | 4531 reader = status/counter sum; verify on 4013 |
| 0x1500–0x150C | mostly `00`; 150B/150C=`ff` | config block |
| 0x02B3 | `00` | |
| 0x02BD | `63ffffff000000000000` | |

## Gated DID — 0x1525 (RESOLVED: state-gated, not session-gated)
Probed with `poke_1525.py` (read-only + session control, no security):
- DEFAULT session read 0x1525 → `NRC 0x22 conditionsNotCorrect`
- Extended session granted (`10 03` → `50 03 00 32 01 F4`, P2=50ms/P2*=5000ms)
- EXTENDED session read 0x1525 → **still `NRC 0x22`** — session level makes no difference
- Neighbours 0x1520-0x1524, 0x1526-0x1529 all `NRC 0x31` (unknown); 0x1525 is a lone island
- Returned to default (`10 01` → `50 01 …`)

**Conclusion:** 0x1525 has a real handler but an unmet *operating-state* precondition
(`conditionsNotCorrect`, not `securityAccessDenied`). Raising the session did not
satisfy it, so it is not session-gated. The most likely gate is an active power/charge
state — unreachable on this logic-board-only bench (no HV, no power stage). Security
access would not change a `0x22` response.

## Live measurement/status DIDs (served, STANDBY snapshot)
0x0286, 0x15D1–0x15EC (status/sensors), 0x1DA0–0x1DAC, 0x1DB2,
0x1DD0–0x1DDD, 0x1DE0–0x1DEA, 0x1DF1, 0x1DF8, 0x1DFA. Full list + raw in JSON.
Notable multi-byte:
- 0x1DE0 / 0x1DE1 = `00000000 646464 0007d0 07d0 07d0 0000` (limit/config, 16 B each)
- 0x1DE6 = `0ffe 0ffe 0307 03ff 03fe fe` (11 B limits) — **NOT served on 4531**
- 0x1DDA = `0400 01f3 0226`, 0x1DDB = `0000 01f3`

## Block decode (firmware-grounded, 2026-12-23)
Readers traced via descriptor table (0x0442D0) → reader-pointer table at
**abs 0x043AB0, indexed by cfgIndex** (`readFn = *(u32*)(0x043AB0 + cfgIndex*4)`).
Decompiles in `ghidra_out/{coding2,coding3,stubdec,codedec}.txt`.

### Decoded from 4531 firmware (reliable)
| DID | len | 4531 reader behaviour | live 4013 | meaning |
|-----|-----|-----------------------|-----------|---------|
| 0x0600 | 6 | byte0 = Σ of 6 sub-counters (`FUN_0006214c`), clamped 0xFE; bytes1-5 left stale | `11 50 60 00 20 00` | **diagnostic event counter** (b0=0x11=17). NOT coding |
| 0x0508 | 2+ | NVM coding mirror 0xFEBD01C0/C5/C6/C7… packed bitfields (`thunk_FUN_00060d12`) | `0000` | **NVM coding mirror — unit is un-coded** (no dataset/VIN), expected standalone |
| 0x02D1 | 1 | = 0xFEBD01C5 (same NVM mirror) | — | NVM coding mirror |
| 0x1DD1 | 2 | byte0 = *(byte*)0xFEBDE462 | `1e 00` | b0 = 0x1E = 30 (counter/index) |
| 0x0407 | 4 | b0 = clamp((getter − 10)…) via `FUN_00063294` | `00010001` | **live measurement** (temp-style), not coding |
| 0x040A | 6 | b0 = clamp((getter − 10)…) via `FUN_00063048` | `0001` | **live measurement**, not coding |
| 0x0410 | 2 | 16-bit measurement, >5000 → 0xFFFF | `0f` | **live measurement** (capped), not coding |
| 0x0401, 0x0409, 0x040F, 0x02BD | — | reader writes constant `0` | varies | **placeholder/reserved** in 4531 (not real storage) |

**Correction to earlier note:** the 0x04xx DIDs the 0x2E write-handler special-cases
are NOT NVM coding — in 4531 they are constant-zero placeholders or live
measurements. The real coding/config surface is the **0xFEBD01C0 NVM mirror**
exposed by 0x0508 / 0x02D1, which reads all-zero here = **un-coded unit**.

### 4013-only blocks (4531 reader = `return 1` E_NOT_OK stub → structure from live bytes only)
These are unimplemented stubs in 4531, so their layout/scaling CANNOT be taken
from the firmware we have. Live-byte structure only (UNCONFIRMED scaling):
| DID | len | live 4013 | structural guess |
|-----|-----|-----------|------------------|
| 0x1DE0 / 0x1DE1 | 16 | `00000000 646464 00 07d0 07d0 07d0 0000` | 3×`0x64`(=100, %?) + 3×`0x07D0`(=2000) → 3-channel limit set |
| 0x1DE6 | 11 | `0ffe 0ffe 0307 03ff 03fe fe` | `0x0FFE`≈12-bit max, `0x3FF`=10-bit max → ADC clamp limits |
| 0x1DDA | 6 | `04 00 01f3 0226` | `0x01F3`=499, `0x0226`=550 |
| 0x1DF1 | 1 | `40` | status bits |
| 0x15D1 | 1 | `00` | status |
| 0x1508 | 8 | `0000000000000000` | (stub in 4531) |

## 4531 vs 4013 divergence (confirmed)
DIDs that were `NRC 0x31` not-served stubs in the 4531 firmware image but ARE
served on the live 4013 unit: **0x15D1** (`00`), **0x1DE6** (11-byte block),
**0x1DF1** (`40`). Do not prune the monitor's DID list based on 4531 analysis.

## No-reply DIDs (68) — RESOLVED: all unsupported (NRC 0x31)
Re-probed with a 0.5 s per-DID timeout (`did_reprobe.json`): all 68 returned
`NRC 0x31 requestOutOfRange`, 0 served, 0 silent. The original "no-reply" was
the ECU's rejection frame being lost to a collision with the 8.6 Hz broadcast
traffic under single-shot TX — not hidden DIDs. **Served count is firmly 100.**
Affected clusters were: `0x02E0-02E5, 0x04CC-04D1, 0x06B9-06BE, 0x11A5-11AA,
0x1391-1397, 0x1580-1585, 0x176D-1772, 0x195A-195F, 0x1B47-1B4C, 0x1D34-1D3A,
0x1F23-1F28`.
