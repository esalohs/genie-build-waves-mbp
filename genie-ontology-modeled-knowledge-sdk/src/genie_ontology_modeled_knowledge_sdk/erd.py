"""Entity-relationship diagram generated from joins.json (DRAFT v1).

* ``render_html(model)``: one self-contained HTML file (no CDN, works offline): tables grouped by
  source system, one edge per measured join with crow's-foot cardinality, keys and orphan rate;
  pan/zoom, search, filters, and a details panel with each join's measures and SQL.
* ``render_mermaid(model)``: an ``erDiagram`` block for BUILD_SUMMARY.md (GitHub renders it).

The layout is computed here, so the same input always gives the same file. Every edge is a join
recorded in joins.json: nothing is drawn by hand. See docs/design/joins-format.md.
"""

from __future__ import annotations

import copy
import html
import json
import re
from importlib import resources
from pathlib import Path
from typing import Any, Iterable

import jsonschema
import yaml

from . import joins as J

WEAK_ORPHAN_RATE = 0.05  # flag a join when more than 5% of left rows find no right row
LAYER_ORDER = {"source": 0, "transform": 1, "published": 2}
ROLE_ORDER = {"fact": 0, "bridge": 1, "dimension": 2, "reference": 3, "audit": 4, "other": 5}
BOX_W, BOX_H, COL_GAP, ROW_GAP, TOP, LEFT = 280, 72, 190, 28, 70, 40


# --- model ---------------------------------------------------------------------


def merge(docs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Combine joins.json files (session 04 and 22): tables by id, joins by id, lineage deduplicated.

    ``ValueError`` if the same table disagrees on system or row count, or the same join id differs.
    """
    tables: dict[str, dict] = {}
    joins: dict[str, dict] = {}
    lineage: list[dict] = []
    produced: list[dict] = []
    project = None
    for d in docs:
        project = project or d.get("project")
        produced.append(d["produced_by"])
        for t in d["tables"]:
            old = tables.get(t["id"])
            if old is None:
                tables[t["id"]] = t
            elif (old["system"], old["row_count"]) != (t["system"], t["row_count"]):
                raise ValueError(f"table {t['id']}: system or row_count differs between joins.json files")
        for j in d["joins"]:
            if j["id"] in joins and joins[j["id"]] != j:
                raise ValueError(f"join {j['id']}: differs between joins.json files")
            joins[j["id"]] = j
        for e in d.get("lineage", []):
            if e not in lineage:
                lineage.append(e)
    return {"project": project, "produced_by": produced,
            "tables": list(tables.values()), "joins": list(joins.values()), "lineage": lineage}


def load_model(paths: Iterable[str | Path]) -> dict[str, Any]:
    """Load and check each file, merge them, then check the merged rules again."""
    model = merge(J.load(p) for p in paths)
    found = J.rule_problems(model)
    if found:
        raise ValueError("merged joins.json files:\n  " + "\n  ".join(found))
    return model


REVIEW_QUESTION = "cross_system_joins"  # the Gate 1 confirm_list session 23 writes (one item per cross-system join)


def _ledger_problems(doc: Any) -> list[str]:
    schema = json.loads(resources.files(__package__).joinpath("schemas/decisions.schema.json").read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in v.iter_errors(doc)]


def apply_reviews(model: dict[str, Any], decisions: dict[str, Any], *, root: str | Path | None = None
                  ) -> tuple[dict[str, Any], dict[str, Any]]:
    """Mark joins confirmed or rejected from ``reviews/decisions.yaml``; the joins files are not changed.

    The latest ``cross_system_joins`` decision lists the included join ids (confirmed). The round's
    ``questions.yaml`` (``source.file``, relative to ``root``) gives the excluded ones (rejected); without
    it only confirmations are shown. Joins not in the round are left as they are. Returns the new model and
    a summary (``round``, ``answered_by``, ``answered_on``, counts, ``unknown`` ids, ``notes``).
    """
    decisions = json.loads(json.dumps(decisions, default=str))  # unquoted YAML dates -> "2026-12-16"
    found = _ledger_problems(decisions)
    if found:
        raise ValueError("reviews/decisions.yaml:\n  " + "\n  ".join(found))
    entries = [d for d in decisions["decisions"] if d["id"] == REVIEW_QUESTION]
    if not entries:
        return model, {}
    latest = entries[-1]  # the ledger is append-only: a later round's answer comes later
    if not isinstance(latest["answer"], list):
        raise ValueError(f"reviews/decisions.yaml: {REVIEW_QUESTION} answer must be the list of included join ids")
    src = latest["source"]
    included, excluded, notes = set(latest["answer"]), set(), []
    sheet = Path(root or ".") / src["file"] if src.get("file") else None
    if sheet is not None and sheet.is_file():
        for q in (yaml.safe_load(sheet.read_text(encoding="utf-8")) or {}).get("questions") or []:
            if q.get("id") == REVIEW_QUESTION:
                excluded = {i["value"] for i in q.get("items") or [] if i.get("answer") == "exclude"}
    else:
        notes.append(f"{src.get('file') or 'the round answer sheet'} not found: rejected joins are not marked")
    out = copy.deepcopy(model)
    ids = {j["id"] for j in out["joins"]}
    base = {k: latest[k] for k in ("answered_by", "answered_on") if latest.get(k)}
    base.update({k: src[k] for k in ("round", "file") if src.get(k) is not None})
    for j in out["joins"]:
        if j["id"] in included or j["id"] in excluded:
            j["review"] = {"decision": "confirmed" if j["id"] in included else "rejected",
                           "decision_id": REVIEW_QUESTION, **base}
    summary = {**base, "confirmed": len(included & ids), "rejected": len(excluded & ids),
               "unknown": sorted((included | excluded) - ids), "notes": notes}
    out["reviewed"] = summary
    return out, summary


def _sides(cardinality: str) -> tuple[str, str]:
    left, right = cardinality.split("_to_")
    return left, right


def edge_kind(j: dict[str, Any], weak: float = WEAK_ORPHAN_RATE) -> str:
    """rejected > failed > many_to_many > weak > ok (the first that applies)."""
    if j.get("review", {}).get("decision") == "rejected":
        return "rejected"
    if j["status"] == "failed":
        return "failed"
    if j["cardinality"] == "many_to_many":
        return "many_to_many"
    if j["measures"]["left_orphan_rate"] > weak:
        return "weak"
    return "ok"


def _keys(j: dict[str, Any]) -> str:
    return ", ".join(f"{a} = {b}" for a, b in zip(j["left"]["columns"], j["right"]["columns"]))


def _short(table_id: str) -> str:
    return table_id.split(".", 1)[1]  # schema.table


LABEL_MAX = 40  # fits `GlobalClientId \u2192 global_party_id`; the hover has the rest


def edge_label(j: dict[str, Any]) -> str:
    """Short on-diagram label: the key column (or `left \u2192 right` when names differ), `+N` for more key columns."""
    pairs = list(zip(j["left"]["columns"], j["right"]["columns"]))
    a, b = pairs[0]
    label = a if a == b else f"{a} \u2192 {b}"
    if len(pairs) > 1:
        label += f" +{len(pairs) - 1}"
    return ("failed: " if j["status"] == "failed" else "") + _clip(label, LABEL_MAX)


def join_text(j: dict[str, Any]) -> str:
    """The full join, for hover and screen readers: `schema.table.col = schema.table.col AND ...`."""
    lt, rt = _short(j["left"]["table"]), _short(j["right"]["table"])
    return " AND ".join(f"{lt}.{a} = {rt}.{b}" for a, b in zip(j["left"]["columns"], j["right"]["columns"]))


# --- layout --------------------------------------------------------------------


def layout(model: dict[str, Any]) -> dict[str, Any]:
    """Columns = source systems (order of first appearance); rows by layer, role, name."""
    systems: list[str] = []
    for t in model["tables"]:
        if t["system"] not in systems:
            systems.append(t["system"])
    boxes: dict[str, dict[str, float]] = {}
    for c, s in enumerate(systems):
        members = sorted((t for t in model["tables"] if t["system"] == s),
                         key=lambda t: (LAYER_ORDER[t["layer"]], ROLE_ORDER[t["role"]], t["id"]))
        for r, t in enumerate(members):
            boxes[t["id"]] = {"x": LEFT + c * (BOX_W + COL_GAP), "y": TOP + r * (BOX_H + ROW_GAP), "col": c}
    # Anchor points: spread the edges that leave or enter one side of a box over its height.
    ends: dict[tuple[str, str], list[tuple[str, str]]] = {}
    edges = [("join", j["id"], j["left"]["table"], j["right"]["table"]) for j in model["joins"]]
    edges += [("lineage", f"lineage_{i}", e["from"], e["to"]) for i, e in enumerate(model["lineage"])]
    sides: dict[str, tuple[str, str]] = {}
    for _, eid, a, b in edges:
        ca, cb = boxes[a]["col"], boxes[b]["col"]
        sa, sb = (("r", "l") if ca < cb else ("l", "r") if ca > cb else ("r", "r"))
        sides[eid] = (sa, sb)
        ends.setdefault((a, sa), []).append((eid, "start"))
        ends.setdefault((b, sb), []).append((eid, "end"))
    anchor: dict[tuple[str, str], tuple[float, float]] = {}
    for (tid, side), lst in ends.items():
        bx = boxes[tid]
        for k, (eid, which) in enumerate(lst):
            y = bx["y"] + BOX_H * (k + 1) / (len(lst) + 1)
            x = bx["x"] + (BOX_W if side == "r" else 0)
            anchor[(eid, which)] = (x, y)
    paths: dict[str, dict[str, Any]] = {}
    loops: dict[int, int] = {}
    for kind, eid, a, b in edges:
        (sx, sy), (ex, ey) = anchor[(eid, "start")], anchor[(eid, "end")]
        sa, sb = sides[eid]
        if sa == sb == "r":  # same column: loop out to the right
            col = boxes[a]["col"]
            loops[col] = loops.get(col, 0) + 1
            d = 50 + 14 * loops[col]
            c1, c2 = (sx + d, sy), (ex + d, ey)
        else:
            d = max(60.0, abs(ex - sx) / 2)
            c1 = (sx + d, sy) if sa == "r" else (sx - d, sy)
            c2 = (ex - d, ey) if sb == "l" else (ex + d, ey)
        mx = (sx + 3 * c1[0] + 3 * c2[0] + ex) / 8  # cubic bezier at t = 0.5
        my = (sy + 3 * c1[1] + 3 * c2[1] + ey) / 8
        paths[eid] = {"kind": kind, "d": f"M{sx:.1f},{sy:.1f} C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {ex:.1f},{ey:.1f}",
                      "mid": (mx, my)}
    rows = max([sum(1 for b in boxes.values() if b["col"] == c) for c in range(len(systems))] or [1])
    width = LEFT * 2 + len(systems) * BOX_W + max(len(systems) - 1, 0) * COL_GAP + 120
    height = TOP + rows * (BOX_H + ROW_GAP) + 40
    return {"systems": systems, "boxes": boxes, "paths": paths, "width": width, "height": height}


# --- HTML ----------------------------------------------------------------------


def _e(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def _script_json(obj: Any) -> str:
    """JSON safe inside <script>: no '</script>', no HTML comment or entity openers."""
    return json.dumps(obj, sort_keys=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _svg(model: dict[str, Any], lay: dict[str, Any], weak: float) -> str:
    out = [f'<svg id="erd" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lay["width"]:.0f} {lay["height"]:.0f}" '
           f'role="img" aria-label="Entity-relationship diagram">',
           "<defs>",
           '<marker id="m-one" viewBox="0 0 12 12" refX="12" refY="6" markerWidth="12" markerHeight="12" '
           'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M6,0 L6,12" class="mk"/></marker>',
           '<marker id="m-many" viewBox="0 0 12 12" refX="12" refY="6" markerWidth="12" markerHeight="12" '
           'markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,6 L12,0 M0,6 L12,6 M0,6 L12,12" class="mk"/></marker>',
           '<marker id="m-arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="9" markerHeight="9" '
           'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" class="mk-fill"/></marker>',
           '</defs><g id="viewport">']
    for c, s in enumerate(lay["systems"]):
        x = LEFT + c * (BOX_W + COL_GAP)
        out.append(f'<text class="sys" x="{x}" y="{TOP - 26}">{_e(_clip(s, 40))}</text>')
    by_id = {j["id"]: j for j in model["joins"]}
    for eid, p in lay["paths"].items():
        if p["kind"] == "lineage":
            out.append(f'<path class="edge lineage" data-edge="{_e(eid)}" d="{p["d"]}" marker-end="url(#m-arrow)"/>')
            continue
        j = by_id[eid]
        left, right = _sides(j["cardinality"])
        review = j.get("review", {}).get("decision", "none")
        cls = f'edge join {j["scope"]} k-{edge_kind(j, weak)} r-{review}'
        out.append(f'<g class="{cls}" data-edge="{_e(eid)}" tabindex="0" aria-label="{_e(join_text(j))}">'
                   f'<path class="hit" d="{p["d"]}"/>'
                   f'<path class="line" d="{p["d"]}" marker-start="url(#m-{left})" marker-end="url(#m-{right})"/>')
        label = edge_label(j)
        mx, my = p["mid"]
        out.append(f'<text class="elabel" x="{mx:.1f}" y="{my - 5:.1f}" text-anchor="middle">{_e(label)}</text></g>')
    for t in model["tables"]:
        b = lay["boxes"][t["id"]]
        x, y = b["x"], b["y"]
        pk = ", ".join(t["primary_key"])
        facts = f"{t['row_count']:,} rows \u00b7 {t['role']} \u00b7 PK {pk}"
        out.append(f'<g class="node role-{t["role"]} layer-{t["layer"]}" data-table="{_e(t["id"])}" tabindex="0">'
                   f'<rect x="{x}" y="{y}" width="{BOX_W}" height="{BOX_H}" rx="6"/>'
                   f'<rect class="band" x="{x}" y="{y}" width="6" height="{BOX_H}" rx="3"/>'
                   f'<text class="tname" x="{x + 14}" y="{y + 21}">{_e(_clip(_short(t["id"]), 38))}</text>'
                   f'<text class="tsub" x="{x + 14}" y="{y + 40}">{_e(_clip(t["grain"], 44))}</text>'
                   f'<text class="tsub" x="{x + 14}" y="{y + 58}">{_e(_clip(facts, 44))}</text>'
                   "</g>")
    out.append("</g></svg>")
    return "".join(out)


CSS = """
:root{--fg:#1f2933;--muted:#616e7c;--bg:#f7f8fa;--card:#fff;--line:#7b8794;--ok:#3e7bfa;--warn:#d97706;--bad:#c81e1e;--lin:#9aa5b1}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}
header{padding:14px 20px 8px;background:var(--card);border-bottom:1px solid #e4e7eb}
h1{font-size:18px;margin:0 0 4px}.meta{color:var(--muted);font-size:12px}
.bar{display:flex;flex-wrap:wrap;gap:14px;align-items:center;padding:8px 20px;background:var(--card);border-bottom:1px solid #e4e7eb;font-size:13px}
.bar input[type=search]{padding:5px 8px;border:1px solid #cbd2d9;border-radius:5px;min-width:220px}
.bar button{padding:4px 10px;border:1px solid #cbd2d9;border-radius:5px;background:#fff;cursor:pointer}
.legend span{display:inline-flex;align-items:center;gap:5px;margin-right:12px}.sw{width:22px;height:0;border-top:3px solid;display:inline-block}
main{display:flex;height:calc(100vh - 150px);min-height:420px}
#canvas{flex:1;overflow:hidden;cursor:grab;background:var(--bg)}#canvas.drag{cursor:grabbing}
svg{width:100%;height:100%;user-select:none}
aside{width:400px;max-width:45vw;overflow:auto;background:var(--card);border-left:1px solid #e4e7eb;padding:14px 16px}
aside h2{font-size:15px;margin:0 0 6px;word-break:break-all}aside h3{font-size:13px;margin:14px 0 4px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
aside table{border-collapse:collapse;width:100%;font-size:12.5px}aside td{border-top:1px solid #eef0f2;padding:3px 4px;vertical-align:top}aside td:first-child{color:var(--muted);width:46%}
aside pre{white-space:pre-wrap;word-break:break-word;background:#f5f7fa;border:1px solid #e4e7eb;border-radius:5px;padding:8px;font-size:12px}
aside a{color:var(--ok);cursor:pointer;text-decoration:none}aside li{margin:2px 0}.pill{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11.5px;font-weight:600;background:#e4e7eb}
.pill.failed,.pill.rejected{background:#fde8e8;color:var(--bad)}.pill.many_to_many,.pill.weak{background:#fff4e5;color:#92400e}.pill.ok{background:#e6effe;color:#1d4ed8}
.sys{font-size:13px;font-weight:700;fill:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.node rect{fill:#fff;stroke:#cbd2d9;stroke-width:1.2}.node .band{stroke:none}.node{cursor:pointer}
.role-fact .band{fill:#3e7bfa}.role-dimension .band{fill:#0e9f6e}.role-bridge .band{fill:#7e3af2}.role-reference .band{fill:#0694a2}.role-audit .band,.role-other .band{fill:#9aa5b1}
.layer-transform rect:first-child{stroke-dasharray:4 3}.layer-published rect:first-child{stroke-width:2}
.tname{font-weight:700;font-size:13px;fill:var(--fg)}.tsub{font-size:11.5px;fill:var(--muted)}
.edge .line{fill:none;stroke:var(--ok);stroke-width:1.8}.edge .hit{fill:none;stroke:transparent;stroke-width:14;cursor:pointer}
.mk{fill:none;stroke:var(--line);stroke-width:1.6}.mk-fill{fill:var(--lin)}
.k-many_to_many .line,.k-weak .line{stroke:var(--warn)}.k-failed .line,.k-rejected .line{stroke:var(--bad);stroke-dasharray:6 4}
.r-confirmed .line{stroke-width:2.8}.r-pending .line{stroke-dasharray:2 3}
.lineage{fill:none;stroke:var(--lin);stroke-width:1.4;stroke-dasharray:5 4}
.elabel{font-size:11px;fill:var(--fg);paint-order:stroke;stroke:var(--bg);stroke-width:4px;stroke-linejoin:round;pointer-events:none}
.dim{opacity:.15}.sel rect:first-child{stroke:var(--fg);stroke-width:2.4}.edge.sel .line{stroke-width:3.4}.match rect:first-child{stroke:#f59e0b;stroke-width:3}
.hidden{display:none}
#tip{position:fixed;z-index:10;pointer-events:none;max-width:460px;background:#1f2933;color:#fff;border-radius:6px;padding:7px 10px;font-size:12px;line-height:1.5;box-shadow:0 4px 14px rgba(0,0,0,.25)}
#tip .jt{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;word-break:break-word}#tip .tm{color:#cbd2d9}#tip .ti{color:#9aa5b1;font-size:11px;word-break:break-all}
@media print{.bar,aside{display:none}main{height:auto}}
"""

JS = r"""
(function(){
let drag=null,moved=false;
const D=JSON.parse(document.getElementById('erd-data').textContent);
const svg=document.getElementById('erd'),vp=document.getElementById('viewport'),panel=document.getElementById('details'),canvas=document.getElementById('canvas');
const full=svg.viewBox.baseVal;const home=[full.x,full.y,full.width,full.height];let vb=home.slice();
function setVB(){svg.setAttribute('viewBox',vb.join(' '));}
function el(tag,text,cls){const e=document.createElement(tag);if(text!=null)e.textContent=String(text);if(cls)e.className=cls;return e;}
function kv(rows){const t=el('table');rows.forEach(([k,v])=>{if(v===undefined||v===null||v==='')return;const tr=el('tr');tr.appendChild(el('td',k));const td=el('td');if(v instanceof Node)td.appendChild(v);else td.textContent=String(v);tr.appendChild(td);t.appendChild(tr);});return t;}
function pct(x){return x==null?undefined:(x*100).toFixed(2)+'%';}
function num(x){return x==null?undefined:Number(x).toLocaleString();}
function link(text,fn){const a=el('a',text);a.href='#';a.onclick=e=>{e.preventDefault();fn();};return a;}
function clear(){document.querySelectorAll('.sel,.dim').forEach(n=>n.classList.remove('sel','dim'));}
function focus(tables,edges){clear();document.querySelectorAll('.node').forEach(n=>{if(!tables.has(n.dataset.table))n.classList.add('dim');else n.classList.add('sel');});
 document.querySelectorAll('.edge').forEach(n=>{if(!edges.has(n.dataset.edge))n.classList.add('dim');else n.classList.add('sel');});}
function showTable(id){const t=D.tables[id];panel.replaceChildren();panel.appendChild(el('h2',id));
 panel.appendChild(kv([['System',t.system],['Layer',t.layer],['Role',t.role],['Grain',t.grain],['Primary key',t.primary_key.join(', ')],['Rows',num(t.row_count)+(t.exact===false?' (sampled)':'')],['Profile',t.profile],['Description',t.description]]));
 const js=Object.values(D.joins).filter(j=>j.left.table===id||j.right.table===id);panel.appendChild(el('h3','Joins ('+js.length+')'));const ul=el('ul');
 js.forEach(j=>{const li=el('li');const other=j.left.table===id?j.right.table:j.left.table;li.appendChild(link(other.split('.').slice(1).join('.'),()=>select('j',j.id)));li.appendChild(document.createTextNode(' '));li.appendChild(el('span',D.kinds[j.id].replace(/_/g,' '),'pill '+D.kinds[j.id]));ul.appendChild(li);});panel.appendChild(ul);
 const lin=D.lineage.filter(e=>e.from===id||e.to===id);if(lin.length){panel.appendChild(el('h3','Lineage'));const u2=el('ul');lin.forEach(e=>u2.appendChild(el('li',e.from+' → '+e.to+' ('+e.kind+(e.via?', '+e.via:'')+')')));panel.appendChild(u2);}
 focus(new Set([id].concat(js.map(j=>j.left.table===id?j.right.table:j.left.table))),new Set(js.map(j=>j.id)));}
function showJoin(id){const j=D.joins[id],m=j.measures;panel.replaceChildren();panel.appendChild(el('h2',id));panel.appendChild(el('span',D.kinds[id].replace(/_/g,' '),'pill '+D.kinds[id]));
 const keys=j.left.columns.map((c,i)=>c+' = '+j.right.columns[i]).join(', ');
 panel.appendChild(kv([['Left',link(j.left.table,()=>select('t',j.left.table))],['Right',link(j.right.table,()=>select('t',j.right.table))],['Keys',keys],['Left filter',j.left.filter],['Right filter',j.right.filter],['Match',j.match+(j.match==='as_of'?' ('+j.left.as_of_column+' >= '+j.right.as_of_column+')':'')],['Cardinality',j.cardinality.replace(/_/g,' ')],['Scope',j.scope.replace(/_/g,' ')],['Status',j.status],['Gate 1 review',rv(j.review)]]));
 if(j.reason){panel.appendChild(el('h3','Why it fails'));panel.appendChild(el('p',j.reason));}
 if(j.resolution){panel.appendChild(el('h3','Resolution'));panel.appendChild(el('p',j.resolution));}
 panel.appendChild(el('h3','Measures'+(m.exact===false?' (sampled)':'')));
 panel.appendChild(kv([['Left rows',num(m.left_rows)],['Right rows',num(m.right_rows)],['Left orphan rate',pct(m.left_orphan_rate)],['Left orphan rows',num(m.left_orphan_rows)],['Before normalisation',pct(m.left_orphan_rate_before_normalisation)],['Max left rows per key',num(m.max_left_rows_per_key)],['Max right rows per key',num(m.max_right_rows_per_key)],['Matched keys',num(m.matched_keys)],['Right keys',num(m.right_keys)],['Unreferenced right keys',m.right_unreferenced_keys==null?undefined:num(m.right_unreferenced_keys)+' ('+pct(m.right_unreferenced_rate)+')']]));
 if(j.normalisation&&j.normalisation.length){panel.appendChild(el('h3','Normalisation'));const u=el('ul');j.normalisation.forEach(n=>u.appendChild(el('li',n.side+'.'+n.column+': '+n.expression)));panel.appendChild(u);}
 if(j.review&&j.review.note){panel.appendChild(el('h3','Review note'));panel.appendChild(el('p',j.review.note));}
 if(j.notes){panel.appendChild(el('h3','Notes'));panel.appendChild(el('p',j.notes));}
 panel.appendChild(el('h3','Query'));const pre=el('pre',j.query);panel.appendChild(pre);
 const b=el('button','Copy SQL');b.onclick=()=>navigator.clipboard&&navigator.clipboard.writeText(j.query);panel.appendChild(b);
 focus(new Set([j.left.table,j.right.table]),new Set([id]));}
// hover: the full join
const tip=document.getElementById('tip');
function tipJoin(id){const j=D.joins[id],m=j.measures,lt=j.left.table.split('.').slice(1).join('.'),rt=j.right.table.split('.').slice(1).join('.');
  tip.replaceChildren();tip.appendChild(el('div',j.left.columns.map((c,i)=>lt+'.'+c+' = '+rt+'.'+j.right.columns[i]).join(' AND '),'jt'));
  if(j.match==='as_of')tip.appendChild(el('div','as of: '+lt+'.'+j.left.as_of_column+' >= '+rt+'.'+j.right.as_of_column,'jt'));
  const k=D.kinds[id],bits=[j.cardinality.replace(/_/g,' '),pct(m.left_orphan_rate)+' orphans'];if(k==='weak'||k==='rejected')bits.push(k);
  tip.appendChild(el('div',bits.join(' \u00b7 '),'tm'));if(j.status==='failed')tip.appendChild(el('div','failed: '+(j.reason||''),'tm'));
  if(j.review)tip.appendChild(el('div','Gate 1: '+rv(j.review),'tm'));tip.appendChild(el('div',id,'ti'));tip.hidden=false;}
function rv(r){if(!r)return 'not reviewed';return r.decision+(r.answered_by?' by '+r.answered_by:'')+(r.answered_on?' on '+r.answered_on:'')+(r.round?' (round '+r.round+')':(r.decision_id?' ('+r.decision_id+')':''));}
function tipAt(x,y){const w=tip.offsetWidth,h=tip.offsetHeight;tip.style.left=Math.max(4,Math.min(x+14,window.innerWidth-w-4))+'px';tip.style.top=Math.max(4,(y+16+h>window.innerHeight?y-h-12:y+16))+'px';}
function tipHide(){tip.hidden=true;}
document.querySelectorAll('.edge.join').forEach(n=>{
  n.addEventListener('mouseenter',e=>{if(drag)return;tipJoin(n.dataset.edge);tipAt(e.clientX,e.clientY);});
  n.addEventListener('mousemove',e=>{if(drag){tipHide();return;}tipAt(e.clientX,e.clientY);});
  n.addEventListener('mouseleave',tipHide);
  n.addEventListener('focus',()=>{tipJoin(n.dataset.edge);const r=n.getBoundingClientRect();tipAt(r.left+r.width/2,r.top+r.height/2);});
  n.addEventListener('blur',tipHide);});
function select(kind,id){if(kind==='t')showTable(id);else showJoin(id);history.replaceState(null,'','#'+kind+':'+encodeURIComponent(id));}
function reset(){clear();panel.replaceChildren(document.getElementById('intro').content.cloneNode(true));history.replaceState(null,'',location.pathname+location.search);}
document.querySelectorAll('.node').forEach(n=>{n.addEventListener('click',e=>{e.stopPropagation();select('t',n.dataset.table);});n.addEventListener('keydown',e=>{if(e.key==='Enter')select('t',n.dataset.table);});});
document.querySelectorAll('.edge.join').forEach(n=>{n.addEventListener('click',e=>{e.stopPropagation();select('j',n.dataset.edge);});n.addEventListener('keydown',e=>{if(e.key==='Enter')select('j',n.dataset.edge);});});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){tipHide();reset();}});
// pan and zoom
canvas.addEventListener('mousedown',e=>{tipHide();drag={x:e.clientX,y:e.clientY,vb:vb.slice()};moved=false;canvas.classList.add('drag');});
window.addEventListener('mousemove',e=>{if(!drag)return;const r=svg.getBoundingClientRect(),s=vb[2]/r.width;const dx=(e.clientX-drag.x)*s,dy=(e.clientY-drag.y)*s;if(Math.abs(dx)+Math.abs(dy)>2)moved=true;vb=[drag.vb[0]-dx,drag.vb[1]-dy,vb[2],vb[3]];setVB();});
window.addEventListener('mouseup',()=>{drag=null;canvas.classList.remove('drag');});
canvas.addEventListener('click',()=>{if(!moved)reset();});
canvas.addEventListener('wheel',e=>{e.preventDefault();const r=svg.getBoundingClientRect();const f=e.deltaY<0?0.88:1/0.88;const px=vb[0]+(e.clientX-r.left)/r.width*vb[2],py=vb[1]+(e.clientY-r.top)/r.height*vb[3];
 vb=[px-(px-vb[0])*f,py-(py-vb[1])*f,vb[2]*f,vb[3]*f];setVB();},{passive:false});
document.getElementById('fit').onclick=()=>{vb=home.slice();setVB();};
document.getElementById('zin').onclick=()=>{vb=[vb[0]+vb[2]*.1,vb[1]+vb[3]*.1,vb[2]*.8,vb[3]*.8];setVB();};
document.getElementById('zout').onclick=()=>{vb=[vb[0]-vb[2]*.125,vb[1]-vb[3]*.125,vb[2]*1.25,vb[3]*1.25];setVB();};
// search and filters
const q=document.getElementById('q');q.addEventListener('input',()=>{const s=q.value.trim().toLowerCase();document.querySelectorAll('.node').forEach(n=>n.classList.toggle('match',!!s&&n.dataset.table.toLowerCase().includes(s)));});
document.querySelectorAll('[data-filter]').forEach(cb=>{cb.addEventListener('change',()=>{document.querySelectorAll(cb.dataset.filter).forEach(n=>n.classList.toggle('hidden',!cb.checked));});});
// deep link
const h=decodeURIComponent(location.hash.slice(1));if(h.startsWith('t:')&&D.tables[h.slice(2)])showTable(h.slice(2));else if(h.startsWith('j:')&&D.joins[h.slice(2)])showJoin(h.slice(2));else reset();
})();
"""


def render_html(model: dict[str, Any], *, weak: float = WEAK_ORPHAN_RATE, title: str | None = None) -> str:
    lay = layout(model)
    project = model.get("project") or "project"
    title = title or f"{project}: entity-relationship diagram"
    data = {"tables": {t["id"]: t for t in model["tables"]}, "joins": {j["id"]: j for j in model["joins"]},
            "lineage": model["lineage"], "kinds": {j["id"]: edge_kind(j, weak) for j in model["joins"]}}
    kinds = list(data["kinds"].values())
    counts = (f'{len(model["tables"])} tables \u00b7 {len(model["joins"])} joins '
              f'({sum(j["scope"] == "cross_system" for j in model["joins"])} across systems) \u00b7 '
              f'{kinds.count("failed") + kinds.count("rejected")} failed or rejected \u00b7 {kinds.count("many_to_many")} many-to-many \u00b7 '
              f'{kinds.count("weak")} with more than {weak:.0%} orphans')
    sources = "; ".join(f'session {p["session"]}' + (f', run {p["run_id"]}' if p.get("run_id") else "") + f', {p["written_at"]}'
                        for p in model["produced_by"])
    rv = model.get("reviewed") or {}
    reviewed = (f'<br>Gate 1 review round {rv.get("round", "?")}: {rv["confirmed"]} joins confirmed, {rv["rejected"]} rejected'
                + (f' by {_e(rv["answered_by"])}' if rv.get("answered_by") else "")
                + (f' on {_e(rv["answered_on"])}' if rv.get("answered_on") else "") + " (reviews/decisions.yaml)."
                if rv else "<br>Not reviewed at Gate 1 yet.")
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_e(title)}</title><style>{CSS}</style></head><body>"
        f"<header><h1>{_e(title)}</h1><div class=\"meta\">{_e(counts)}<br>Generated from joins.json ({_e(sources)}). "
        f"Every edge is a measured join; nothing is drawn by hand.{reviewed}</div>"
        "</header>"
        "<div class=\"bar\"><input id=\"q\" type=\"search\" placeholder=\"Find a table\" aria-label=\"Find a table\">"
        "<span><button id=\"zin\" title=\"Zoom in\">+</button> <button id=\"zout\" title=\"Zoom out\">\u2212</button> <button id=\"fit\">Fit</button></span>"
        "<label><input type=\"checkbox\" checked data-filter=\".edge.within_system\"> within system</label>"
        "<label><input type=\"checkbox\" checked data-filter=\".edge.cross_system\"> across systems</label>"
        "<label><input type=\"checkbox\" checked data-filter=\".edge.k-failed,.edge.k-rejected\"> failed</label>"
        "<label><input type=\"checkbox\" checked data-filter=\".edge.lineage\"> lineage</label>"
        "<span class=\"legend\"><span><i class=\"sw\" style=\"border-color:var(--ok)\"></i>proven</span>"
        "<span><i class=\"sw\" style=\"border-color:var(--warn)\"></i>many-to-many or weak</span>"
        "<span><i class=\"sw\" style=\"border-color:var(--bad);border-top-style:dashed\"></i>failed or rejected</span>"
        "<span><i class=\"sw\" style=\"border-color:var(--lin);border-top-style:dashed\"></i>lineage</span></span></div>"
        f"<main><div id=\"canvas\">{_svg(model, lay, weak)}</div><aside id=\"details\" aria-live=\"polite\"></aside></main>"
        "<template id=\"intro\"><h2>How to read it</h2><p>Columns are source systems. Click a table or a join for its "
        "measures and the SQL that produced them; hover a join to see it in full. Crow's feet show cardinality: a fork is <b>many</b>, a bar is <b>one</b>. "
        "Scroll to zoom, drag to pan, Esc to clear.</p></template>"
        "<div id=\"tip\" role=\"tooltip\" hidden></div>"
        f"<script type=\"application/json\" id=\"erd-data\">{_script_json(data)}</script>"
        f"<script>{JS}</script></body></html>\n"
    )


# --- Mermaid -------------------------------------------------------------------


def _entity_names(table_ids: list[str]) -> dict[str, str]:
    def clean(s: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", s).strip("_").upper() or "T"
    names: dict[str, str] = {}
    short = [clean(t.split(".")[-1]) for t in table_ids]
    for tid, s in zip(table_ids, short):
        names[tid] = s if short.count(s) == 1 else clean("_".join(tid.split(".")[1:]))
    return names


def render_mermaid(model: dict[str, Any], *, weak: float = WEAK_ORPHAN_RATE) -> str:
    """``erDiagram`` text (no fence). Failed or rejected joins use a dotted line and a label prefix."""
    ids = [t["id"] for t in model["tables"]]
    n = _entity_names(ids)
    attr = re.compile(r"[^A-Za-z0-9_]")
    lines = ["erDiagram"]
    for t in model["tables"]:
        lines.append(f"  {n[t['id']]} {{")
        for c in t["primary_key"]:
            lines.append(f"    key {attr.sub('_', c)} PK")
        lines.append("  }")
    for j in model["joins"]:
        left, right = _sides(j["cardinality"])
        kind = edge_kind(j, weak)
        ls = "}o" if left == "many" else "||"
        rs = "o{" if right == "many" else "||"
        line = ".." if kind in ("failed", "rejected") else "--"
        label = _keys(j)
        if kind in ("failed", "rejected"):
            label = f"{kind.upper()}: {label}"
        elif j["measures"]["left_orphan_rate"]:
            label += f" ({j['measures']['left_orphan_rate']:.1%} orphans)"
        label = label.replace('"', "'")
        lines.append(f'  {n[j["left"]["table"]]} {ls}{line}{rs} {n[j["right"]["table"]]} : "{label}"')
    for e in model["lineage"]:
        lines.append(f"  %% lineage ({e['kind']}): {n[e['from']]} -> {n[e['to']]}")
    return "\n".join(lines) + "\n"


def render_markdown(model: dict[str, Any], *, weak: float = WEAK_ORPHAN_RATE, html_path: str = "erd.html") -> str:
    """A Markdown section (Mermaid diagram, link to the interactive file) for BUILD_SUMMARY.md."""
    head = ["## Entity-relationship diagram", ""]
    head += [f"Generated from joins.json. Interactive version with measures and SQL: [{html_path}]({html_path}).", ""]
    return "\n".join(head) + "```mermaid\n" + render_mermaid(model, weak=weak) + "```\n"


def write(paths: Iterable[str | Path], out_dir: str | Path, *, weak: float = WEAK_ORPHAN_RATE,
          decisions: str | Path | None = None, root: str | Path | None = None) -> dict[str, Any]:
    """Write ``erd.html`` and ``erd.md`` into ``out_dir`` (default in a project: docs/erd/).

    ``decisions``: ``reviews/decisions.yaml`` to show Gate 1 outcomes (``apply_reviews``); ``root`` is the
    project folder its ``source.file`` paths are relative to (default: two levels above the ledger).
    """
    model = load_model(paths)
    review: dict[str, Any] = {}
    if decisions is not None:
        ledger = Path(decisions)
        model, review = apply_reviews(model, yaml.safe_load(ledger.read_text(encoding="utf-8")) or {},
                                      root=root if root is not None else ledger.resolve().parent.parent)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "erd.html").write_text(render_html(model, weak=weak), encoding="utf-8")
    (out / "erd.md").write_text(render_markdown(model, weak=weak), encoding="utf-8")
    return {"html": str(out / "erd.html"), "markdown": str(out / "erd.md"),
            "tables": len(model["tables"]), "joins": len(model["joins"]), "review": review}
