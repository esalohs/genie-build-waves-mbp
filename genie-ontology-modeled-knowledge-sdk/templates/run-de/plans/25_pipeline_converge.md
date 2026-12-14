# Session 25: Deploy & Run the Pipeline Until Stable

## Scope
Deploy `data-pipelines/` to development, run the pipeline, and fix it until an update completes with every designed table populated and expectation failures within budget. Converge session: deploy, read, fix, redeploy, up to the attempt limit.

## Context
* Runtime target `de_pipeline` (manifest): deploy with `bundle deploy --target {{bundle_target}}`, run with `bundle run de_pipeline --target {{bundle_target}}`. Running it is pre-approved for this session only.
* Read the update's errors and the event log `flow_progress` data quality metrics (failed and dropped records per expectation).
* Fix only inside `data-pipelines/`. Do not loosen an expectation to pass: if a rule rejects more rows than the design expected, record it for reconciliation (session 26) and Gate 2 instead of changing the rule.
* Record each attempt (what failed, what changed) in the status file.

## Tasks
1. Deploy and run. On failure, read the error, fix, redeploy, rerun.
2. When an update completes, check each designed table exists in its schema with rows (quarantine tables may be empty) and the expectation metrics are within the manifest budget.
3. Write `data-pipelines/RUN_NOTES.md`: final update id, rows per table, failed and dropped records per expectation, and attempts.

## Acceptance Criteria
- [ ] The latest update started during this run is `COMPLETED`.
- [ ] Every designed table has more than 0 rows, written during this run (quarantine excepted).
- [ ] No expectation was weakened without a note for Gate 2.
- [ ] Final attempt classified stable.

## Owned Paths
- `data-pipelines/**`

## Dependencies
- Session 24: `data-pipelines/` bundle.
