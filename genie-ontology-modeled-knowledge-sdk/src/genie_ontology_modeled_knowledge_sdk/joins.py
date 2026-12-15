"""joins.json: load, validate and check the rules JSON Schema cannot express (DRAFT v1).

Written by session 04 (``docs/data_profiles/joins.json``) and session 22 (``docs/joins/joins.json``).
The ERD and the join tables in review packages and BUILD_SUMMARY.md are generated from these files.
See docs/design/joins-format.md.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

import jsonschema

RATE_TOLERANCE = 5e-4  # rates are written rounded to 4 places


def schema() -> dict[str, Any]:
    return json.loads(resources.files(__package__).joinpath("schemas/joins.schema.json").read_text(encoding="utf-8"))


def schema_problems(doc: Any) -> list[str]:
    v = jsonschema.Draft202012Validator(schema(), format_checker=jsonschema.FormatChecker())
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in v.iter_errors(doc)]


def _many(max_rows: Any) -> bool | None:
    return None if max_rows is None else max_rows > 1


def rule_problems(doc: dict[str, Any]) -> list[str]:
    """Cross-field rules. Assumes the document already passes the schema."""
    out: list[str] = []
    tables = {t["id"]: t for t in doc.get("tables", [])}
    if len(tables) != len(doc.get("tables", [])):
        out.append("tables: duplicate table id")
    seen: set[str] = set()
    for j in doc.get("joins", []):
        jid = j["id"]
        if jid in seen:
            out.append(f"join {jid}: duplicate id")
        seen.add(jid)
        left, right = j["left"], j["right"]
        missing = [s["table"] for s in (left, right) if s["table"] not in tables]
        if missing:
            out.append(f"join {jid}: table(s) not in tables: {', '.join(missing)}")
            continue
        if len(left["columns"]) != len(right["columns"]):
            out.append(f"join {jid}: left and right have different numbers of key columns")
        same = tables[left["table"]]["system"] == tables[right["table"]]["system"]
        if (j["scope"] == "within_system") != same:
            out.append(f"join {jid}: scope {j['scope']} but the tables are in "
                       f"{'the same system' if same else 'different systems'}")
        m = j["measures"]
        # Cardinality must agree with the measured rows per key (left_to_right naming).
        lm, rm = _many(m.get("max_left_rows_per_key")), _many(m.get("max_right_rows_per_key"))
        if lm is not None and rm is not None:
            implied = f"{'many' if lm else 'one'}_to_{'many' if rm else 'one'}"
            if implied != j["cardinality"]:
                out.append(f"join {jid}: cardinality {j['cardinality']} but rows per key imply {implied}")
        rk, ru = m.get("right_keys"), m.get("right_unreferenced_keys")
        if rk and ru is not None and "right_unreferenced_rate" in m and abs(ru / rk - m["right_unreferenced_rate"]) > RATE_TOLERANCE:
            out.append(f"join {jid}: right_unreferenced_rate {m['right_unreferenced_rate']} != {ru}/{rk}")
        lr, lo = m.get("left_rows"), m.get("left_orphan_rows")
        if lr and lo is not None and abs(lo / lr - m["left_orphan_rate"]) > RATE_TOLERANCE:
            out.append(f"join {jid}: left_orphan_rate {m['left_orphan_rate']} != {lo}/{lr}")
        for side, key in (("left", "left_rows"), ("right", "right_rows")):
            t = tables[j[side]["table"]]
            if key in m and t.get("exact", True) and m.get("exact", True) and m[key] != t["row_count"]:
                out.append(f"join {jid}: {key} {m[key]} != {j[side]['table']} row_count {t['row_count']}")
    for e in doc.get("lineage", []):
        for end in ("from", "to"):
            if e[end] not in tables:
                out.append(f"lineage {e['from']} -> {e['to']}: {e[end]} not in tables")
    return out


def problems(doc: Any) -> list[str]:
    """Schema problems first; rules only once the schema passes."""
    s = schema_problems(doc)
    return s or rule_problems(doc)


def load(path: str | Path) -> dict[str, Any]:
    """Load and check one joins.json; ``ValueError`` listing every problem."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    found = problems(doc)
    if found:
        raise ValueError(f"{path}:\n  " + "\n  ".join(found))
    return doc
