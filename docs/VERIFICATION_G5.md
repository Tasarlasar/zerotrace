# Verification G5 (M8 checklist and predictive model, FR coverage, deviations, README)
Environment: macOS, Python 3.12 venv, SQLite, no Docker, no Postgres. Commands run from the repo root; the test run used `env -u ZT_DATA_DIR` so it read `data/zerotrace.db` (23,994 complaints, from the G4 demo run).
## Commands and results
| # | Command | Result |
|---|---|---|
| 1 | `make test` (before the docs test and README edits) | **342 passed, 12 deselected (slow), 124 s.** 8 of the tests are new in G5 (5 in `unit/test_checklist.py`, 2 in `unit/test_predictive.py`, 1 in `integration/test_api_security.py`). `VERIFICATION_G4.md` recorded 332 passed and 10 slow; the other 2 added tests and the 2 added slow tests came from the G4 review-fix commit, which I did not recount. |
| 2 | `make lint` | `All checks passed!` (after one import-order fix). |
| 3 | `cd backend && env -u ZT_DATA_DIR .venv/bin/pytest -m "slow or not slow" -rs` (final run, includes `unit/test_docs_coverage.py`) | **356 passed, 0 skipped, 1 warning, 216 s.** This includes the 12 slow tests: the 25,000-vector similarity benchmark, the API latency checks on `data/zerotrace.db`, and the 9 held-out correlation cases. |
| 4 | Inline `evaluate(session)` from `analytics/predictive.py` on `data/zerotrace.db` | Ran in 1.6 s. See the result below. `zerotrace-cli eval-predictive` was written but **not run**: the run was declined, so `docs/reviews/predictive_report.md` does not exist. |
Not run in G5: `npm run build`, `npm test`, `make accept` as a separate command (its tests are inside run 3), screenshots, a fresh clone, `make demo`. No frontend file changed in G5.
## M8 results
**Predictive model (FR-077), synthetic data.** 308 product-category series with 24 or more complaints. Train months 2007-08 to 2020-12 (49,588 rows), test months 2021-01 to 2025-06 (16,632 rows); every test month is later than every train month (asserted in `test_predictive.py`). Brier score: model 0.1521, seasonal-naive baseline 0.2940, gain 48 % (required 10 %). Calibration slope 1.185 (required 0.8 to 1.2). Label returned: "better than baseline". The slope is close to the upper limit and the data is synthetic, so this says the code works, not that the model will beat the baseline on real complaints. The tests assert that the label always matches the numbers and that a "not better" result returns baseline probabilities only.
**Checklist generator (FR-076).** Unit tests build a closed Line 3 incident with a verified hypothesis, high-weight non-complaint evidence and a CAPA worded "capper head torque verification after changeover". The generated checklist for L3 lists it first, citing the incident; line L1 gets nothing; an unverified hypothesis gives nothing; QI cannot publish; PS cannot tick items before a QM publishes; a note is required; EXEC cannot tick; regenerating a draft replaces it. The API test shows PS gets 403 on generate, an unknown line gets 422, QI gets 403 on publish.
**Not shown:** AT-S2-06 end to end (scenario 2 replayed, closed through the real workflow, then a checklist generated). The test uses hand-built records. The chronic-problem items of the checklist have no test that produces one, because the unit database has no chronic product on a line.
## Documents
- `docs/FR_COVERAGE.md`: 77 FRs (every `FR-` row in TRD section 3, checked by `unit/test_docs_coverage.py`): 50 Implemented, 18 Partial, 9 Deferred. Status was set from the code and the G1 to G4 verification files; a target is called met only where a recorded run exists.
- `docs/DEVIATIONS.md`: G5 section lists seven features not built or reduced (G5-1 to G5-7) and eight places where the priority order overrode a TRD pick (P1 to P8).
- `README.md`: status, run, test, M8 and layout sections updated. Every make target named there exists in the Makefile.
## Findings for the owner
- **FR-074 (Must) is Partial** after the review fix: ranking exists in the API only.
- FR-025 (rate anomaly) and FR-026 (nightly reconciliation) are not built, so no signal exists for a rising complaint rate.
- The checklist and prediction have API and CLI only, no UI page.
- G4 findings still open: background noise incidents can outrank scenario 1 in the command centre, and replayed complaints show breached SLA clocks (see `VERIFICATION_G4.md`).

## Review-fix run (after g5-verdict CHANGES_REQUESTED)
Environment as above. Commands run from the repo root unless noted.
| # | Command | Result |
|---|---|---|
| 5 | `cd backend && env -u ZT_DATA_DIR .venv/bin/pytest -m "slow or not slow" -rs` | **362 passed, 0 skipped, 1 warning, 217 s.** Six more than run 3: 2 chronic-checklist tests (`unit/test_checklist.py`), 2 ranking tests (`unit/test_ranking.py`), `acceptance/test_at_s2_06.py`, and a risk-ranking route test in `integration/test_api_security.py`. |
| 6 | `make lint` | `All checks passed!` (after ruff fixed 3 import-order items in the new tests). |
| 7 | `env -u ZT_DATA_DIR backend/.venv/bin/zerotrace-cli eval-predictive --report docs/reviews/predictive_report.md` | Ran on `data/zerotrace.db`; wrote the report. "better than baseline": Brier 0.1521 vs 0.2940, gain 0.4825, calibration slope 1.185. Same numbers as run 4. Synthetic data only. |
| 8 | `cd frontend && npm run build` | Built in 1.26 s. One chunk-size warning (641 kB). `npm test` and `make accept` as separate commands were not run; the accept tests are inside run 5. |
Findings addressed:
- FR-074: minimal ranking built (`analytics/ranking.py`, `GET /analytics/risk-ranking`). Status is Partial: API only, no UI panel, not run against the 24,000-complaint database (unit fixtures and the route test only).
- AT-S2-06: `acceptance/test_at_s2_06.py` replays scenarios 1 and 2, moves the scenario 2 incident through triage, investigation, plan, log-window evidence, cause proposal and QM verification, CAPA approval, action verification and effectiveness sign-off, waives open resolutions, closes it, then generates the L3 checklist. It calls module functions, because verify-actions and effectiveness sign-off have no HTTP route. The evidence weight is set to "high" by the test, standing in for a person's judgement.
- Chronic-problem checklist items: two unit tests with a chronic product on a line.
- FR-025 and FR-026 remain not built. Recorded as deferred by the build orchestrator, pending owner confirmation; the owner has not been asked.

Final re-run after the FR-025/FR-026 documentation change: full suite 362 passed (220 s), `make lint` clean, `npm run build` built in 1.24 s. No code changed in this step.
