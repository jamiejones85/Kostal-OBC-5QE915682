# VAG/VW DTC label table

Human-readable fault-code labels for cross-referencing DTCs read from the
Kostal OBC (and any VAG module) on the bench.

## Files

| File | What |
|------|------|
| `vag_dtc_labels.tsv` | Clean table, `CODE<TAB>description`, one row per variant, sorted. 52,554 pairs / 43,139 unique codes. |
| `vag_dtc_labels.json` | Same data as `{ "CODE": ["label", ...] }` for programmatic use. |
| `vag_dtc_labels_raw.tsv` | Faithful raw dump of every TCODE record (62,227), including internal `n/a` debug entries and base strings. |
| `dtc_status_table_raw.tsv` | The 535-entry status/symptom descriptor table (`TCODES_EN.GAG`): "Static Malfunction", "Test Complete - Stored", etc. |
| `dtc_labels.py` | Loader + lookup helper (see below). |

## Code format

Key = VW/ODIS display form **without the hyphen**:

```
letter + 4 hex (DTC base) + 2 hex (symptom/failure byte)
C11B8   49            ->  C11B849
```

The letter comes from the top two bits of DTC byte0 (`P C B U`). This matches
`obc_monitor.decode_dtc_code()` exactly, which emits `C11B8-49` — drop the `-`
to get the key. Base-only codes (`letter + 4 hex`, e.g. `C11B8`) are generic
fallbacks used when a specific symptom variant is absent.

## Usage

```python
from dtc import dtc_labels               # or: import dtc_labels (from dtc/)
dtc_labels.label("C11B8-49")             # obc_monitor form
# 'High-Voltage Battery Charger-Internal Electrical Malfunction'
dtc_labels.label_for_raw(bytes([0x51,0xB8,0x49]))   # raw 3-byte DTC
dtc_labels.labels("U1A4B00")             # all variants as a list
dtc_labels.label_info("P1000-02")        # (text, quality) for styling
# ('Fuel Injector Cyl. 9:Electrical Error In Circuit [base] [generic]', 'generic')
```

CLI smoke test: `python3 dtc/dtc_labels.py`

### Module-aware labelling (OBC)

VW reuses DTC numbers across ECUs, so one number can carry several unrelated
meanings. `label()` resolves them for the High-Voltage Battery Charger and
tags anything it cannot confirm, so a reused engine code is never asserted as
an OBC fault. `label_info()` returns a `quality`:

| quality | meaning | shown as |
|---|---|---|
| `charger` | a charger-specific meaning was selected | plain |
| `exact` / `base` | one unambiguous meaning (base = symptom byte not separately defined) | plain, `[base]` if from base |
| `ambiguous` | several non-engine meanings | all shown + `[multiple]` |
| `generic` | only engine-domain text exists (reused number) | `[generic]` |
| `unknown` | not in the library | `""` |

Verified against the Kingbolen ediag app reading a real 5QE915682 OBC (module
"C6 High-Voltage Battery Charger"): charger-specific codes resolve identically
to ediag (e.g. `P33E1` -> "Charge Socket A - Electrical Error", the `P1Dxx`
charge-socket family, `U1121`/`U1011`/`U1400`). The ediag scan also confirmed
that the raw UDS `0x19 02` records the bench reads are parsed correctly -- the
codes are real; only their generic cross-module *labels* needed this handling.

## Provenance / how it was extracted

Source device: Pixel 7 running Kingbolen **ediag** (`com.kingbolen.ediag`,
ThinkCar/ThinkDiag engine), reached over `adb` wireless debugging. Data pack:
`.../VEHICLES/VW/V10.50/AUDI_EN.GGP` (the VAG master pack), entry
`TCODE_EN.GAG`.

The `.GGP` is a container of encrypted `GAG` blocks; `TCODE_EN.GAG` is a
"LAH"-format, ID-indexed, record store. Nothing was brute-forced: the app's own
unstripped `libSTD.so` (arm64) was `dlopen`-ed on the phone and its published
functions were called to do the decryption —

- `OpenFileIssueSearchID()` parses the LAH header + builds the per-file cipher
  context (256-byte substitution table);
- `GagDecrypt(buf, len, mode, ctx)` decrypts records: **mode 12** for the
  5-byte directory header (record count + key length) and the 2-byte text
  length, **mode 11** for the 4-byte big-endian text offset, **mode 1** for the
  text payload.

Each record decrypts to NUL-separated fields `CODE \0 description`. The
extraction harness (`harness.c` / `dumper.c`, kept in the scratch workspace)
enumerated all records via the library itself. This is local format RE of a
licensed copy for personal interop with our own hardware; the seed→key
SecurityAccess algorithm was **not** touched.

Regenerate: re-run the dumper against a newer `AUDI_EN.GGP` after the app
updates its VW pack.
