# OBC Live Data DID catalogue

Authoritative DID ↔ parameter-name map for the VW/Kostal on-board charger
(5QE915682), module **C6 High-Voltage Battery Charger**, `08 Live Data`.

- [`vag_obc_live_dids.json`](vag_obc_live_dids.json) — all 79 live-data DIDs,
  with the read order, the ediag parameter name, and an `in_obc_monitor` flag.

## Where the names come from

The names are the VW diagnostic names shown in **ediag**
(`VOLKSWAGEN V10.50 → C6 High-Voltage Battery Charger → 08 Live Data`).
ediag shows names only, not DIDs, so the DID for each name was recovered on the
bus:

1. A **read-only** CAN sniffer logged every frame while ediag read all 79
   parameters (`Select All → OK`). Each read is a `22 <DID>` request on
   `0x744` with its `62` response on `0x7AE`; this gives the DID **read order**.
2. The on-screen parameter list was captured in order (via `uiautomator`).
3. The two orderings were paired position-by-position.

The read order and the on-screen list order were confirmed **byte-for-byte
identical** on the bus (the live sniff order matched the captured list order
exactly, 79/79), so the pairing is not an assumption. The ends and internal
structure corroborate it independently — e.g. `1DDA`=Power Outlet **A** /
`1DDB`=Power Outlet **B**, the temperature cluster `15DA/15EC/15D9/15D8`, and
`1DE6`=Values From Battery Mgmt System (whose value really is a multi-byte
array).

## Notes

- `0x0286` = **Voltage Terminal 30** and `0x15D8` = **Temperature Battery
  Charger System Board** — the two DIDs `obc_monitor` previously decoded via
  firmware routines (`FUN_000747b0`, `FUN_00075a74`). The names confirm the
  firmware guesses (a supply voltage and a temperature); the decoders are
  unchanged.
- The 19 DIDs polled by `obc_monitor` / `obc_bench` now carry these names
  directly in `obc_monitor.LIVE_DIDS`.
- Capturing names was local format RE of the owner's own licensed ediag copy,
  for interop with their own hardware. The sniffer transmits nothing.
