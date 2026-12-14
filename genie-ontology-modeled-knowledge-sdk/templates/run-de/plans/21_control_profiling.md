# Session 21: Reconciliation Control Profiling

## Scope
Profile each reconciliation control declared in `project.yaml` (for example the client's incurred claims files) so the design can say which rule reproduces it and reconciliation can compare against it. Runs in parallel with sessions 02, 03 and 20.

## Context
* Inputs: `docs/plans/de_sources.json` `controls` (name, path, format, authority, keys, measures, currency, as_of, tolerance). Paths are full volume paths.
* Read with `read_files` (CSV, Parquet, JSON) or `SELECT` for table controls. Read-only.
* Controls are ground truth only when `authority: authoritative`; `reference` controls are compared but mismatches are informational.
* If there are no controls, write `docs/reconciliation/controls/README.md` saying "no controls declared" and end `pass`.

## Tasks
1. For each control: file count, row count, columns and types, the declared keys (unique? nulls?), each measure's total overall and by the first key, currency values, and the date range against `as_of`.
2. Map the control's keys to source identifiers: for each key, which source table and column holds the same values. Check with a match rate query on a sample of keys and record the SQL.
3. Write `docs/reconciliation/controls/<name>.md` per control, and `docs/reconciliation/controls/README.md` listing them with authority and tolerance.

## Acceptance Criteria
- [ ] One profile per declared control (or the "no controls declared" note).
- [ ] Each declared key and measure exists in the file, or the profile says it does not (a data gap for Gate 1).
- [ ] Each key mapping has a match rate and the query used.
- [ ] No row-level client values copied into the profile beyond totals and counts.

## Owned Paths
- `docs/reconciliation/controls/**`

## Dependencies
- Session 01: `docs/inputs_report.md` (control paths readable).
