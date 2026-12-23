"""VAG/VW DTC label lookup for the Kostal OBC bench tools.

Data source: Kingbolen ediag diagnostic app, AUDI_EN.GGP V10.50 (VW vehicle
pack), TCODE_EN.GAG -- the VAG master fault-code text library. Extracted by
running the app's own libSTD.so GagDecrypt over the "LAH" GAG records (see
dtc/README.md). 43,139 unique codes, 52,554 code/label pairs.

Key format matches obc_monitor.decode_dtc_code() output with the hyphen
removed:  raw3 bytes -> "C11B8-49" -> lookup key "C11B849"
  letter (P/C/B/U from top 2 bits of byte0) + 4 hex (DTC base) + 2 hex (symptom)
Base-only codes (letter + 4 hex, no symptom) are a generic fallback.
"""
from __future__ import annotations
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_JSON = os.path.join(_HERE, "vag_dtc_labels.json")

_TABLE: dict[str, list[str]] | None = None


def _load() -> dict[str, list[str]]:
    global _TABLE
    if _TABLE is None:
        with open(_JSON, encoding="utf-8") as f:
            _TABLE = json.load(f)
    return _TABLE


def _norm(code: str) -> str:
    """Normalise an obc-style code ('C11B8-49') to a table key ('C11B849')."""
    return code.replace("-", "").replace(" ", "").upper()


def _cap(variants: list[str], join: str, max_variants: int) -> str:
    """Join up to max_variants labels; note how many more were suppressed."""
    if len(variants) <= max_variants:
        return join.join(variants)
    return join.join(variants[:max_variants]) + f" (+{len(variants) - max_variants} more)"


def label(code: str, join: str = " / ", max_variants: int = 3) -> str:
    """Return the human-readable label(s) for a DTC code.

    `code` may be the obc_monitor form 'C11B8-49', the packed 'C11B849', or a
    base 'C11B8'. Falls back to the base-code generic label when the exact
    symptom variant is absent. At most `max_variants` are joined (use labels()
    for the full list). Returns '' if unknown.
    """
    t = _load()
    k = _norm(code)
    if k in t:
        return _cap(t[k], join, max_variants)
    # fallback: strip 2-hex symptom byte -> base code
    if len(k) == 7 and k[:5] in t:
        return _cap(t[k[:5]], join, max_variants) + " [base]"
    return ""


def labels(code: str) -> list[str]:
    """All label variants for a code (exact key only). Empty list if unknown."""
    return list(_load().get(_norm(code), []))


def label_for_raw(raw3: bytes, join: str = " / ") -> str:
    """Label from a raw 3-byte ISO-14229 DTC (as obc_monitor stores dtc_raw)."""
    prefix = "PCBU"[raw3[0] >> 6]
    key = f"{prefix}{(raw3[0] >> 4) & 3:X}{raw3[0] & 0xF:X}{raw3[1]:02X}{raw3[2]:02X}"
    return label(key, join=join)


if __name__ == "__main__":
    import sys
    t = _load()
    print(f"loaded {len(t)} codes from {_JSON}")
    for q in (sys.argv[1:] or ["C11B849", "C11B8-F2", "P1F6B00", "U1A9E00"]):
        print(f"  {q:12} -> {label(q) or '(unknown)'}")
