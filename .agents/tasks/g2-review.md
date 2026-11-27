# M3 ingestion and classification, M4 correlation and traceability (G2 re-review)

The first G2 review requested changes: FR-023, FR-027, FR-001 SQL source and FR-003 unresolved links were missing, deferrals were self-approved, weights were tuned only on the acceptance scenarios, and there was no fresh-clone run. Commits f3e198b and 42a3cbe address each item. `docs/VERIFICATION_G2.md` records a fresh-clone run of the final commit (221 tests passed, lint clean, `make heldout` 9 of 9 passed) and 11 acceptance tests passing. The four hard gates still hold, and the working tree is clean apart from the review files.

Watch for: the shared-lot margin is thin. C-S1-3 scores 0.585 against the 0.55 threshold (confirmed, VERIFICATION_G2 held-out section). Five deferrals still need user approval (confirmed, `plan.md` line 104).

**Verdict**: APPROVED

## High-level view

Ambiguity handling is unchanged and sound. Batch candidates are stored as `candidate`. Only `confirm_batch_link` writes `confirmed`, and it requires role QI, QM or CSA plus a reason (`batch_candidates.py` line 205). Close incident ties are not attached, and the pipeline writes no hypotheses.

The review-fix round closed the coverage gaps. Merge, split and remove of incident members (reason, audit, history, and pair exclusions that lift only on new evidence) and recurrence flagging against closed incidents with CAPA links now exist. So do the SQL source and unresolved-link records. `FR_COVERAGE.md` and `plan.md` carry the remaining deferrals (FR-015, FR-026, FR-036, serial-range widening, alerts) as proposals with owner and gate.

The held-out check failed on 5 of 9 cases at first. The fix added lot specificity, log(N/n)/log(N), and a dominant-entity agreement rule that demotes members who stop agreeing to watch links. Both are stored in the link explanation, so scores stay itemised and readable. Weights and threshold did not change. All 9 cases now pass.

<details>
<summary>Issues (3)</summary>

1. **Thin lot-score margin (confirmed)** — C-S1-3 scores 0.585 against 0.55, and the seed-42 lot contribution fell from 0.300 to 0.252. Before G3 relies on the threshold, add a sensitivity note or a margin test, and keep the threshold in config so it can be retuned on real data.
2. **Deferrals pending approval (confirmed)** — FR-015, FR-026, FR-036, log-based serial-range widening and alerts are listed as proposed deferrals. The user must approve them before the G5 coverage sign-off. FR-036 and the alerts must land in G3 or G4 as planned.
3. **Curation has no API or UI yet (confirmed)** — FR-023 is built at module level only (`correlation/curation.py`). Plan task 4.x must expose it, or investigators still cannot correct an attach from the product.

</details>

<details>
<summary>Details</summary>

### Lot specificity and dominant-entity agreement

The held-out failure came from a lot shared by chance across background batches merging a negative control into a real incident. The specificity factor discounts widely used lots, and the agreement rule requires a new member to share the batch, lot or run most voting members share. The cost is a behaviour difference. A complaint above threshold on a different lot becomes a watch link until a human merges it, which fits the human-control priority. Perturbed seed 5 shows that C-S1-NC1 can still attach temporarily while two lots are tied, and is demoted once the dominant lot emerges. That window is audited, and curation can reverse it. The 0.585 versus 0.55 margin is the main residual risk (issue 1).

### Evidence scope

The final-commit fresh clone covers make test, lint and heldout. Classifier F1 of 0.904 is against noisy legacy labels on template text and is not a real-data prediction. DEVIATIONS rows 10 and 11 say so.

</details>

<details>
<summary>File map</summary>

Evidence and scope: `docs/VERIFICATION_G2.md`, `docs/FR_COVERAGE.md`, `docs/DEVIATIONS.md` (rows 13 and 16), `.agents/tasks/plan.md`. Code: `correlation/curation.py`, `correlation/recurrence.py`, `ingestion/sql_source.py`, `ingestion/related.py`, `trace/batch_candidates.py`, and the correlation scorer and config. Full diff: `git diff 0046679..HEAD`.

</details>
