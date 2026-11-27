# M7 REST API, React UI, end-to-end acceptance and screenshots (G4, round 2)

Round 2 of the G4 review. M7 adds the `/api/v1` FastAPI layer, a four-page React UI (command centre, incident detail with four tabs, quality overview, review queue and admin), K1 to K19 KPI endpoints, demo replay scripts, scenario acceptance tests and screenshots. The five round 1 findings are addressed: latency tests and the demo-script test were added, the Critical background incident was traced to a safety-keyword substring bug (`ill ` matching "will ") and fixed, and the SLA and FR-103 items are documented. Watch for: SLA clocks read "breached" on every replayed complaint because seed dates are 2025 (confirmed, documented as a demo-data artifact); the Risk-config and policy edit endpoints (FR-103) are still read-only (confirmed, disclosed in DEVIATIONS G4-3); the scenario 1 incident leads the command centre by a thin margin, 68.45 against 67.69 + 0.20 (confirmed).

**Verdict**: APPROVED

## High-level view

Human approval gates hold at the API and in the UI. Remedies stay `proposed` and blocked ("awaiting approval (tier 1)"). Offering, sending, QI or EXEC approval, and QI verification of a cause all return 403 in the live run and in `test_demo_script.py`. Containment is a pending QM decision and nothing is written outside the system.

Frontend coverage is complete for the pages the plan requires. The screenshots show real seeded data: the scope tab separates confirmed, potential and unverified counts (800/150/100), and the command centre shows Risk and Uncertainty as separate fields with the scenario 1 incident in row 1.

Acceptance evidence is recorded and was run live. The AT-S1-01..12 and AT-S2-01..05, 07 tests exist, spread across `test_at_s1.py`, `test_at_s2.py` and `test_at_g3.py`. VERIFICATION_G4.md lists commands, counts (334 passed), latency p95 (list and detail 4 to 19 ms, dashboard 74 to 185 ms, all under limits) and the live 19-check script.

<details>
<summary>Issues (3)</summary>

1. **SLA clocks show breached for replayed data** (confirmed, non-blocking) - screenshot 05 shows every complaint as breached because the dates are 2025. Rebase replay timestamps to now in a later pass if the demo audience will read SLA state.
2. **FR-103 risk-config and policy edit endpoints missing** (confirmed, non-blocking) - the Admin page is read-only. Build the QM-only versioned edits in G5 or record the FR as partial in FR_COVERAGE.
3. **Thin ranking margin in the demo** (confirmed, non-blocking) - scenario 1 ranks first by about 0.8 points, and the other background incidents also score High. Keep the "open the novel incident" path in the demo script.

</details>

<details>
<summary>Details</summary>

### Approval gates are enforced, not just displayed
Screenshot 05 shows the resolution tab: every remedy is "Blocked: awaiting approval (tier 1)" and drafts are "draft" with a separate "Approve text" step. The earlier route-permission test was vacuous under FastAPI 0.163 and was fixed (G4-5), so every route is now checked against the permission table. Pipeline proposals use `system` as the proposer so the CSA who posts a complaint can still approve (G4-4).

### Round 1 findings and the safety-keyword fix
The 75.8 Critical background incident came from a substring match that flagged "will" as a safety term, which forced S = 1.0. The fix requires word-start matches. It reduced safety flags on history from 1,414 to 331 and has a unit test. No risk weights or thresholds were changed. Stems such as `injur` still match, so safety stays biased towards false positives.

### Evidence quality
Screenshots 01, 03, 05 and 06 were viewed in this round and show real data. 01 has 11 incidents with row 1 being the 5-complaint novel incident. 03 shows batches B401, B402, B205, B206 confirmed and B380 unverified, with lot L-7701 labelled a shared-upstream hypothesis. 06 shows a Pareto that reconciles (23,994 = 23,994) with the 80% line, a trend, a chronic list, and KPI cards. K1 and K3 show denominators, and unavailable KPIs read "no data", not zero. K12 reads 0 share because imports create no confirmed batch links, which the document discloses. Screenshots 02 and 04 were not re-opened in this round, and VERIFICATION_G4.md records them as checked.

Not verified here, by instruction: the full suites were not re-run.

</details>

<details>
<summary>File map</summary>

Final commit d225ea5 touches `nlp/rules.py` (word-start safety matching), `tests/unit/test_rules.py`, README, `docs/VERIFICATION_G4.md`, `docs/latency_output.txt`, `docs/verify_live_output.txt` and screenshots 01 and 02. Earlier M7 commits add `api/`, `frontend/`, `analytics/`, acceptance tests and `scripts/`. No `main` branch exists in this repo, so the diff was read per commit.

</details>
