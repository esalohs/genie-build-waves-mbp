# Sessions G1, G2, G3: Record a Gate

## Scope
The build stops at each gate until the owners sign off. This session reads the latest answer sheet for its gate: if it is not signed off it stops the build; if it is, it records the answers so later sessions use them. G3 also writes the build summary.

## Context
* Gate per session: G1 `reviews/gate1-design/`, G2 `reviews/gate2-data/`, G3 `reviews/gate3-acceptance/`. Latest round = highest `round-<n>/questions.yaml`.
* Complete means the same as `wtw-agentic-de review`: the sheet validates; every required question is answered; a `choice` answer is an option or `other` with a note; a `data_gap` answered `provided` has a location; `sign_off` has `approve` (true or false), `answered_by` and `answered_on`.
* Ledger: `reviews/decisions.yaml` (`decisions.schema.json`). Append, never rewrite: an answer that changes an earlier decision gets `supersedes` with the earlier id.
* `approve: false` is handled by `wtw-agentic-de continue`, which reruns the build from an earlier wave for another round; this session only records.

## Tasks
1. Find the latest round for the gate. If there is none, or it is incomplete, or `sign_off.approve` is not `true`: change nothing and end `blocked` with "awaiting Gate N review: <path>" and the open items.
2. Otherwise append one decision per answered question to `reviews/decisions.yaml`: `id`, `question`, `answer` (plus `note` when given), `answered_by`, `answered_on`, `affects`, and `source: {kind: review, gate: <design|data|acceptance>, round: <n>, file: reviews/<gate folder>/round-<n>/questions.yaml}`. G1 also records `source_table_scope` with the confirmed include list as its answer. Validate the ledger.
3. G3 only: write `docs/BUILD_SUMMARY.md`: links to every deployed asset (pipeline, transform and published tables, metric views, Pages, Genie Agent), every review round with its outcome, SDK and genie-build-waves versions, and the build run id.

## Acceptance Criteria
- [ ] Blocked when the sheet is not complete or not approved, with nothing changed.
- [ ] When approved: every answered question is in the ledger and the ledger validates.
- [ ] G3: `docs/BUILD_SUMMARY.md` links every asset and every round.

## Owned Paths
- `reviews/decisions.yaml`
- `docs/BUILD_SUMMARY.md` (G3)

## Dependencies
- G1: session 23. G2: session 26. G3: session 27.
