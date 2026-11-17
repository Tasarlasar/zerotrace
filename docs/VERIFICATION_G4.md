# Verification G4 (M7: API, React UI, end-to-end acceptance, screenshots)
Environment: macOS, Python 3.12 venv, SQLite, Node 26, FastAPI 0.163, React 18, Playwright Chromium. Commands run from the repo root unless a `cd` is shown. The shell had `ZT_DATA_DIR=/tmp/zt_full` exported, so every command used `env -u ZT_DATA_DIR` to use `data/`.

## Commands and results
| # | Command | Result |
|---|---|---|
| 1 | `zerotrace-cli generate --seed 42`, `seed --scenario all --reset --no-complaints`, `import --file data/synthetic/complaints.csv --profile synthetic`, `train-models`, `seed-users` (a) | Import `read=24000 loaded=23952 rejected=48 reconciles=True` in 20 s. 6 demo users created. Models trained. |
| 2 | `bash scripts/services.sh start`, then `python scripts/demo_replay.py --scenario all` (b, c) | API on :8000, Vite on :5173. All 42 scenario complaints (37 for scenario 1 including 30 background, 5 for scenario 2 and N) posted one at a time through `POST /api/v1/complaints`, all `loaded`. |
| 3 | `python scripts/verify_live.py` against the running API on the full-volume database | **All 19 checks passed** (log in `docs/verify_live_output.txt`). Highlights below. |
| 4 | `cd backend && pytest` | **332 passed, 10 deselected (slow), 124 s.** G3 ended at 311; 21 new API tests (`tests/acceptance/test_api_scenarios.py`, `tests/integration/test_api_security.py`). |
| 5 | `ruff check backend` | All checks passed. |
| 6 | `cd frontend && npm run build && npm test` | `tsc` zero errors, build OK; vitest 5 passed (risk and uncertainty shown separately, n/a not zero, scope counts apart, Verify button not rendered without permission). |
| 7 | `node frontend/scripts/screenshots.mjs ../docs/screenshots` (d) | Exit 0, 6 PNGs saved in `docs/screenshots/`. I opened all six images (command centre, incident overview, scope, investigation workspace, customer resolution, quality overview): real data renders in each. The review round re-opened 02 and 04 (risk 67.3 with uncertainty 0.11, five linked complaints, the C-S1-4 batch decision box, 60 ordered checks, five separate hypotheses, containment recommendation). |

## Scenario 1 through the API (live, full volume)
- One incident holds C-S1-1, 2, 3, 5 as members and C-S1-4 as `pending_batch`. C-S1-NC1 is only a watch link.
- Link explanation for C-S1-1 and C-S1-3 (different products): shared lot L-7701 (weight 0.30), supplier S-07 (0.08), text similarity (0.25), score 0.58.
- C-S1-4 (no batch number): candidates B402 (74%) and B380 (26%), none confirmed, needs a person.
- Scope: batches B401, B402, B205, B206 confirmed, B380 unverified. Customers A, B, C, E confirmed, D potential. Units 800 / 150 / 100. Lot L-7701 is labelled a hypothesis.
- Check plan (60 checks, ranked, each with a reason): XCT-01, XCT-02, MAT-01, SUP-01, MAT-02 first.
- 5 tier-1 remedies, all `proposed` and blocked ("awaiting approval"). Offering, sending, QI approval and EXEC approval all returned 403. Containment is a pending QM task; QI got 403.
- Alerts seen by the QM: `incident_candidate`, `batch_confirmation_needed`, `safety_escalation`.

## Scenario 2
Separate incident for C-S2-1..4 (N is a watch link), one batch B310, one run R-L3-1207. Serial ranges 4412-4701 potential, rest unverified. Top checks PRC-01, PKG-01, EQP-01. Attaching the capper log window moved the range to 4410-4730. 4 remedies blocked; proactive outreach on request gave 12 unsent drafts.

## Problems found and fixed
1. The route-permission test passed vacuously: FastAPI 0.163 wraps included routers, so zero routes were checked. Fixed (deviation G4-5).
2. The first API test run failed: the CSA who posted a complaint became the proposer of its remedies and so could not approve them. Pipeline proposals now use `system` (G4-4).
3. A CLI replay command used an HTTP client and failed the existing H2 source-scan test; moved to `scripts/` (G4-8).
4. Pareto header printed an empty start date; fixed.

## Findings that need a decision (not changed)
- **Background noise incidents.** At full volume the correlation engine also creates about 9 two- or three-complaint candidate incidents from background complaints (the command centre shows 11 incidents). One of them (3 complaints, risk 75.8 Critical) ranks above the scenario-1 incident (67.3 High). This is G2/G3 threshold behaviour. Tuning it changes what users see, so I left it.
- **SLA clocks read "breached"** for every replayed complaint, because they carry 2025 dates and the clock uses today's date. The UI and K7 to K10 are correct for live use; the demo data inflates them.
- K12 (batch traceability) shows 0 share on the imported history because imports create no confirmed batch links; only API complaints with a stated batch do.
- K3 repeat rate 0.87 uses product and category only (no line).

## Not verified
Concurrency under load, Postgres, a real LLM, tier 2/3 approval (no such roles), browser support other than Chromium, keyboard-only and contrast audits.

## Review round 1 (g4-verdict.json)
| # | Command | Result |
|---|---|---|
| 8 | `cd backend && env -u ZT_DATA_DIR .venv/bin/pytest -m slow tests/integration/test_api_latency.py -s` (new) on `data/zerotrace.db` (23,952 complaints), 20 calls per path | Passed. p95: incidents list 11 ms, incident detail 4 ms, review queue 18 ms (limit 500 ms); Pareto 174 ms, trends 99 ms, chronic 71 ms, KPIs 183 ms (limit 3 s). Raw output in `docs/latency_output.txt`. Measured with the in-process TestClient, so it excludes network and browser rendering. |
| 9 | `pytest tests/acceptance/test_demo_script.py` (new, plan 4.4) | Passed. Runs TRD 14.4 steps 1 to 6 through the API. Step 6's checklist generator is G5 and is not exercised (marker in the docstring). |
## Review round 2 (decisions on findings 3, 4, 5)
**Finding 3, demo ranking: diagnosed, a real defect, fixed.** The Critical 75.8 background incident came from complaint C-S1-BG-28, "Lid will not close because the rim is deformed". `safety_hits` matched keywords as plain substrings, and the keyword `ill ` matched inside "will ". The complaint was flagged safety-related, which sets S = 1.0 and forces the band to Critical (TRD 10.1 override). The defect also inflated safety flags on the history: 1,414 of 23,952 complaints before, 331 after. Fix: `nlp/rules.py` now requires a keyword to start at a word start, and a keyword written with a trailing space must also end a word (new unit test). No thresholds, weights or risk code were changed, and nothing was tuned to seed 42. Safety stays biased to false positives (stems like `injur` still match).
After rebuilding (`make prepare`, `demo_replay.py --scenario all`): scenario 1 is row 1 in the command centre by Risk + 10 x U (67.35 + 1.10 = 68.45, High, novel). The next incident is 67.69 + 0.20. The margin is small, so the demo path is still: open the 5-complaint incident marked `novel`. Other background incidents still score High (55 to 68) because most have severity 0.65 to 0.85, recurrence near 1.0 on the large history, and link strength near 0.7; that is the TRD formula working on a dense synthetic history, not a defect.
| # | Command | Result |
|---|---|---|
| 10 | `make prepare`, `scripts/demo_replay.py --scenario all`, `scripts/verify_live.py` | All 19 live checks passed again (`docs/verify_live_output.txt`). |
| 11 | `cd backend && pytest` | 334 passed, 12 deselected (slow). |
| 12 | `pytest -m slow tests/acceptance/test_heldout.py` (multi-seed held-out check) | 9 passed, recall unchanged. |
| 13 | `pytest -m slow tests/integration/test_api_latency.py -s` | 2 passed; list/detail p95 4 to 19 ms, dashboard endpoints p95 74 to 185 ms (`docs/latency_output.txt`). |
| 14 | `ruff check backend`, `cd frontend && npm run build && npm test` | Clean; build OK; 5 vitest tests passed. |
| 15 | `node frontend/scripts/screenshots.mjs ../docs/screenshots` | Six PNGs regenerated. I opened 01: scenario-1 incident is row 1, no Critical background incident. |
**Finding 4, SLA clocks: documented only.** Seed and scenario dates stay in 2025. SLA clocks and K7 to K10 read "breached" for replayed complaints because the clock uses today's date. This is a demo-data artifact, not a defect in the SLA logic.
**Finding 5, FR-103 edit endpoints: documented only.** Risk-config and policy remain read-only (DEVIATIONS G4-3). G5 takes them up only after FR coverage work.
Older text above that mentions the Critical 75.8 background incident (Findings that need a decision) is superseded by this section.
