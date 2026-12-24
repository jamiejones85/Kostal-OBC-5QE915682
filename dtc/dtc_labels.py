"""VAG/VW DTC label lookup for the Kostal OBC bench tools.

Data source: Kingbolen ediag diagnostic app, AUDI_EN.GGP V10.50 (VW vehicle
pack), TCODE_EN.GAG -- the VAG master fault-code text library. Extracted by
running the app's own libSTD.so GagDecrypt over the "LAH" GAG records (see
dtc/README.md). 43,139 unique codes, 52,554 code/label pairs.

Key format matches obc_monitor.decode_dtc_code() output with the hyphen
removed:  raw3 bytes -> "C11B8-49" -> lookup key "C11B849"
  letter (P/C/B/U from top 2 bits of byte0) + 4 hex (DTC base) + 2 hex (symptom)
Base-only codes (letter + 4 hex, no symptom) are a generic fallback.

VW reuses code numbers across ECUs, so the master library can hold several
unrelated meanings for one number (e.g. P1018 = an engine intake-manifold
fault AND a selector-lever sensor fault, neither relevant to the OBC). The
lookup is module-aware for the High-Voltage Battery Charger:
  * a charger-specific meaning (matched by keyword) is returned confidently;
  * an exact, single, unambiguous meaning is returned as-is;
  * anything ambiguous -- several conflicting meanings, or only a base-code
    fallback -- is returned tagged "[generic]" (and "[base]" when it came from
    the symptom-stripped base code) so it is never asserted as fact.
Verified against the Kingbolen ediag app reading a real 5QE915682 OBC: the
charger-specific codes (P33E1 "Charge Socket A - Electrical Error", the P1Dxx
charge-socket family, U1121/U1011/U1400 ...) resolve identically to ediag.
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


# Keywords that mark a label as High-Voltage-Battery-Charger relevant, used to
# pick the OBC meaning when VW's library holds several meanings for one number.
# "turbocharger"/"supercharger" are stripped first so they don't match "charger".
_CHARGER_NEG = ("turbocharger", "supercharger", "turbo charger", "super charger")
_CHARGER_KW = (
    "charge", "charger", "charging", "high-voltage", "high voltage",
    "battery charger", "charge socket", "socket", "converter", "insulation",
    "precharge", "pre-charge", "pilot", "proximity", "mains", "grid",
    "on-board", "onboard", "obc",
)

# Clear internal-combustion / powertrain terms: if a code's only meanings are
# engine-domain, it is a reused number and almost certainly NOT the OBC meaning.
_ENGINE_KW = (
    "injector", "injection", "fuel", "manifold", "intake", "exhaust",
    "catalyst", "catalytic", "particulate", "cylinder", "misfire", "camshaft",
    "crankshaft", "spark", "glow plug", "egr", "throttle", "lambda",
    "oxygen sensor", "o2 sensor", "boost", "piston", "dpf", "adblue",
    "knock sensor", "idle speed", "fuel rail", "fuel pump", "turbo",
    "supercharg", "selector lever", "gearbox", "transmission clutch",
)


def _is_charger(s: str) -> bool:
    s = s.lower()
    for n in _CHARGER_NEG:
        s = s.replace(n, " ")
    return any(kw in s for kw in _CHARGER_KW)


def _is_engine(s: str) -> bool:
    s = s.lower()
    return any(kw in s for kw in _ENGINE_KW)


def label_info(code: str, join: str = " / ", max_variants: int = 3) -> tuple[str, str]:
    """Return (text, quality) for a DTC code.

    quality is one of:
      'exact'     - a single unambiguous meaning for the exact code+symptom
      'base'      - a single meaning taken from the symptom-stripped base code
      'charger'   - a High-Voltage-Charger-specific meaning was selected
      'ambiguous' - several non-engine meanings; all shown, tagged '[multiple]'
      'generic'   - only engine-domain text exists (a reused number); shown but
                    tagged '[generic]' as almost certainly not the OBC meaning
      'unknown'   - not in the library ('' text)
    A '[base]' tag is added whenever the base code was used as a fallback.
    """
    t = _load()
    k = _norm(code)
    if k in t:
        variants, base = t[k], False
    elif len(k) == 7 and k[:5] in t:
        variants, base = t[k[:5]], True
    else:
        return "", "unknown"

    btag = " [base]" if base else ""

    # 1. Prefer an explicitly charger-specific meaning when one exists.
    charger = [v for v in variants if _is_charger(v)]
    if charger:
        return _cap(charger, join, max_variants) + btag, "charger"

    # 2. Only engine-domain meanings -> reused number, flag it hard.
    if all(_is_engine(v) for v in variants):
        return _cap(variants, join, max_variants) + btag + " [generic]", "generic"

    # 3. A single meaning (network / supply / system code) is trustworthy.
    if len(variants) == 1:
        return variants[0] + btag, ("base" if base else "exact")

    # 4. Several plausible non-engine meanings: show all, note the ambiguity.
    return _cap(variants, join, max_variants) + btag + " [multiple]", "ambiguous"


def label(code: str, join: str = " / ", max_variants: int = 3) -> str:
    """Human-readable label(s) for a DTC code, module-aware for the OBC.

    `code` may be the obc_monitor form 'C11B8-49', the packed 'C11B849', or a
    base 'C11B8'. Charger-specific meanings are returned confidently; ambiguous
    or base-fallback meanings are tagged '[generic]'. Returns '' if unknown.
    """
    return label_info(code, join, max_variants)[0]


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
    demo = sys.argv[1:] or [
        "P33E1-00", "C11B8-49", "P1F6B00",   # charger-specific -> confident
        "U1121-06", "U1400-00",              # OBC comms/supply -> ok/base
        "P1018-02", "P1000-02", "P101B-02",  # generic engine reuse -> tagged
    ]
    for q in demo:
        txt, qual = label_info(q)
        print(f"  {q:10} [{qual:7}] {txt or '(unknown)'}")
