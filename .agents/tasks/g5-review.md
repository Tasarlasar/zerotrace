# ZeroTrace G5 final state: M8 checklist and prediction, FR coverage, deviations, README (second pass)

The first pass requested changes. The fixes are in: a minimal FR-074 risk ranking (`analytics/ranking.py`, `GET /analytics/risk-ranking`), AT-S2-06 as an end-to-end acceptance test, two chronic-checklist tests, a recorded `eval-predictive` run and `npm run build`. The last recorded run in `VERIFICATION_G5.md` is 362 passed, lint clean, build clean. The FR table has 77 rows, and I counted 50 Implemented, 19 Partial and 8 Deferred, which matches its own totals line. Statuses and notes agree with the G1 to G5 verification files on the points I checked (FR-074, FR-025, FR-026, FR-091 and the Must-priority list). The Deferred items are disclosed in FR_COVERAGE, DEVIATIONS and README. No blocking concern remains.

Watch for: DEVIATIONS row 25 still says FR-074 is not built (confirmed, stale). The FR-025 and FR-026 deferrals are labelled "pending owner confirmation" but the owner has not been asked (confirmed). The 0.4825 predictive gain and the 1.185 calibration slope come from synthetic data only (confirmed, and stated as such).

**Verdict**: APPROVED

## High-level view

M8 is complete at the level the TRD requires for the demo. The checklist is generated only from verified hypotheses with high-weight evidence and requires a QM to publish. The prediction returns baseline probabilities whenever it does not beat the baseline. The acceptance test now exercises the scenario 2 path through close and checklist generation.

The coverage document is honest. Thirteen Must FRs are Partial, with the gap named in each Notes cell. Targets are claimed only where a run is recorded. The remaining distance to the TRD is the missing UI for risk ranking, checklist and prediction, and the two deferred Should FRs.

Documentation drift remains in two places. DEVIATIONS row 25 contradicts G5-1 on FR-074. The VERIFICATION_G5 "Documents" section still reports the pre-fix totals.

<details>
<summary>Issues (4)</summary>

1. **Stale DEVIATIONS row 25** (confirmed) — it says FR-074 risk for products, lines and suppliers is "not built" and "belongs to G5". Update it to point to G5-1.
2. **Stale totals in VERIFICATION_G5** (confirmed) — the Documents section says 50/18/9 while FR_COVERAGE says 50/19/8 after the FR-074 fix. Add a note or update the line.
3. **FR-025 and FR-026 deferred without owner confirmation** (confirmed) — both are Should priority and disclosed. The owner should confirm the deferral, or the item should be built. No trend alert exists, so T stays 0.
4. **Open G4 findings and missing UI** (confirmed) — background noise incidents can outrank scenario 1, replayed complaints show breached SLA clocks, and ranking, checklist and prediction have no UI. These are known and documented. Track them for the next milestone.

</details>

<details>
<summary>Details</summary>

### Risk ranking and its limits
FR-074 is a Must and is now Partial. The ranking is a visible weighted sum of counts, with the weights returned in the response. It has no trend term, no process or test-result inputs and no UI. It was not run against the 24,000-complaint database; only unit fixtures and a route test cover it. FR-091 notes that the overview page does not show it. This is honestly labelled and acceptable for a prototype.

### Predictive evidence
The result is on synthetic data. The calibration slope of 1.185 is 0.015 inside the 1.2 limit. The report is now generated at `docs/reviews/predictive_report.md`. The "better than baseline" label shows that the code works, not that the model beats the baseline on real complaints, and VERIFICATION_G5 says so.

### Documentation drift
DEVIATIONS row 25 (written in G4) says single-complaint, product, line and supplier risk are not built and belong to G5. G5-1 later records a minimal FR-074. A reader of the table alone gets the wrong status.

### Deferred FR-025 and FR-026
The wording is consistent across FR_COVERAGE, DEVIATIONS G5-2 and README. No rate alert exists, and the only related-complaint detection is the online correlation engine.

</details>

<details>
<summary>File map</summary>

- `docs/FR_COVERAGE.md`: 77 FR rows with status, evidence and notes.
- `docs/DEVIATIONS.md`: G5-1 to G5-7 and P1 to P8.
- `docs/VERIFICATION_G5.md`: G5 runs, including the review-fix run.
- `README.md`: status, run, test and layout sections.
- `backend/src/zerotrace/analytics/ranking.py`, `backend/tests/acceptance/test_at_s2_06.py` and checklist tests: review fixes (not diffed here).

</details>
