# Verification G2 (M3 Ingestion/classification + M4 Correlation/traceability)

Environment: macOS, Python 3.12 venv (`backend/.venv`), SQLite, no Docker, no Postgres (`docs/ENVIRONMENT.md`).
Commands run from `/Users/home/College/Sakthi Hack/zerotrace` unless a `cd` is shown. Rows 1 to 14 are from the first G2 commit's
working tree. The review-fix round (section "Review-fix round") was run from a fresh clone. Deviations are in `docs/DEVIATIONS.md` (rows 8 to 15).

## Commands and results

| # | Command | Result |
|---|---|---|
| 1 | `make lint` (`ruff check backend`) | `All checks passed!` |
| 2 | `make test` | **194 passed, 1 deselected (slow), 1 warning in 85 s.** G1 had 119 tests; G2 adds 75. The warning is the Starlette/httpx deprecation notice already seen in G1. |
| 3 | `cd backend && .venv/bin/pytest tests/acceptance` | **11 passed in 10 s** (names below). |
| 4 | `cd backend && .venv/bin/pytest -m slow` | **1 passed**: top-10 similar on 25,000 vectors, p95 < 500 ms (FR-014). |
| 5 | `cd backend && .venv/bin/pytest --cov=zerotrace.trace --cov=zerotrace.correlation --cov=zerotrace.ingestion --cov=zerotrace.nlp` | 194 passed. Coverage of the four G2 packages: **94 %** (`incidents.py` 96 %, `importer.py` 93 %, `exports.py` 100 %). |
| 6 | `zerotrace-cli generate --seed 42` | 24,000 complaints written in 1.4 s. |
| 7 | `zerotrace-cli seed --scenario all --reset --no-complaints` | Reference data only (batches, deliveries, lots, runs, tests); 8 s. |
| 8 | `zerotrace-cli import --file data/synthetic/complaints.csv --profile synthetic` | `read=24000 loaded=23952 updated=0 unchanged=0 rejected=48 reconciles=True seconds=18.11`. `dq_mean=0.8085 batch_completeness=0.6999`. The 48 rejects match G1 (blank descriptions). Limit was 5 min. |
| 9 | Same command again (idempotency) | `read=24000 loaded=0 updated=0 unchanged=23952 rejected=48 reconciles=True seconds=3.99`. No duplicate complaints. The 48 rejects are written again under the new import job (96 `import_reject` rows after two imports). |
| 10 | `zerotrace-cli train-models` | 75 s at full volume. Embedding `tfidf-svd128-23952-1567f076` (fallback: None). Novelty threshold 0.1280 (p99, n=1,500). 23,952 historical complaints classified. Report in `docs/reviews/classifier_report.md`. Metrics below. |
| 11 | `zerotrace-cli replay` | Scenarios 1 and 2 replayed one complaint at a time (42 complaints). **Per-complaint seconds: median 0.142, p95 0.212, max 0.408** (limit p95 < 5 s). Output is in "Replay output". |
| 12 | `zerotrace-cli verify-audit` | `audit chain OK`. |
| 13 | `sqlite3 data/zerotrace.db` queries after the full run | `complaint_batch_link` with `status='confirmed'`: **0**. `reported_exact` links 16,442. `delivery_match` candidate links 13. `complaint_link` 186. `incident` 10. `hypothesis` 0. `PRAGMA foreign_key_check`: 0 violations. Embedded complaints 23,994 of 23,994 (23,952 history + 42 replayed). |
| 14 | Inline Python timing of `genealogy.backward` (200 batches) and `forward_from_lot` (170 lots) on the full database | backward p95 0.8 ms, max 4.8 ms. forward-from-lot p95 5.0 ms, max 16 ms (limit p95 < 2 s). |

### Classifier metrics (full volume, time split by span: train 20,472 / validation 1,903 / test 1,577)

| Evaluation | Macro-F1 | Accuracy |
|---|---|---|
| Validation vs legacy labels | 0.889 | 0.913 |
| Test vs legacy labels (8 % noisy) | **0.904** | 0.922 |
| Test vs synthetic ground truth | 1.000 | 1.000 |

Target for FR-010 on synthetic data is >= 0.85, met against the legacy labels the model is trained on. The 1.000 against ground truth
comes from template-based synthetic text and says nothing about real complaints. Weakest class on the test set: infestation
(F1 0.785, recall 0.712, support 59). Per-class precision, recall, F1 and support are in `docs/reviews/classifier_report.md`.

## Acceptance tests (replay, one complaint at a time)

`pytest tests/acceptance -rA`:

```
PASSED test_at_s1.py::test_at_s1_01_novelty_or_low_confidence_review_with_neighbours
PASSED test_at_s1.py::test_at_s1_02_correlation_timing
PASSED test_at_s1.py::test_at_s1_03_link_explanation_cites_lot_supplier_time_text_with_weights
PASSED test_at_s1.py::test_at_s1_04_negative_controls_are_not_members
PASSED test_at_s1.py::test_at_s1_05_scope_forward_trace_and_impact_status
PASSED test_at_s1.py::test_at_s1_06_no_silent_choice
PASSED test_at_s1.py::test_per_complaint_latency_p95_under_5_seconds
PASSED test_at_s2.py::test_at_s2_01_single_line_incident_and_negative_control
PASSED test_at_s2.py::test_at_s2_02_suspect_range_from_complaints_and_rest_unverified
PASSED test_at_s2.py::test_at_s2_05_missing_serial_attaches_via_batch_and_text_with_gap
PASSED test_at_s2.py::test_at_s2_07_two_scenarios_two_incidents_no_shared_members
```

What each one proves, on the 1,500-complaint test dataset (the full-volume replay in command 11 gave the same incident memberships):

- **AT-S1-01** C-S1-1 and C-S1-2 both go to review. Neither carries a confident wrong class (primary label is Unclassified/Novel or confidence < 0.55).
  C-S1-2 is flagged novel with its 5 nearest historical neighbours and distances, and the incident after the 2nd complaint carries the novel flag.
- **AT-S1-02** Incident created on the 2nd complaint (C-S1-1, C-S1-2). C-S1-3 attaches on the 3rd. After the 5th, all five are in the incident, with C-S1-4 as `pending_batch`.
- **AT-S1-03** The C-S1-1 / C-S1-3 link (product X vs Y) lists shared lot L-7701 (weight 0.30), shared supplier S-07, hours apart, text cosine (weight 0.25), and the config version.
  Full-volume example: `C-S1-3 member 0.6322 shared_material_lot L-7701 +0.300; shared_supplier S-07 +0.080; 25.2 h apart +0.095; cosine 0.229 +0.057; same_product_family +0.100`.
- **AT-S1-04** C-S1-NC2 and all 30 `C-S1-BG-*` complaints are not members. C-S1-NC1 (Product Z, cloudy) is a watch link only, with score below 0.55.
  NC1 shares background lot L-2700/L-2701 with B401 and B402 by construction, so lot sharing alone does not make an incident.
- **AT-S1-05** Forward trace from L-7701 returns exactly B401, B402, B205, B206 and customers A to E. Scope: batches B401, B402, B205, B206 confirmed (customer-stated);
  B380 unverified; customers A, B, C, E confirmed, D potential (its complaint has no confirmed batch); lead suspect lot L-7701 potential and labelled "not a verified cause".
  Units exposed: confirmed 800, potential 150, unverified 100, kept in separate totals. The gap list names C-S1-4's missing batch with a request to ask the customer.
- **AT-S1-06** Candidates for C-S1-4 are ranked B402 (score 0.706, 11.6 days before the complaint, overlaps the incident's batches) then B380 (0.245), each with evidence and alternatives.
  No confirmed link exists after the replay. Confirming as a PS, as role `SYSTEM` or with a blank reason fails. A QI confirming B402 with a reason is the only way it becomes confirmed;
  the membership is then re-evaluated (pending to member), the other candidate is marked rejected, and the audit event records actor, role and reason.
- **AT-S2-01** C-S2-1 and C-S2-2 form an incident on the 2nd complaint, C-S2-3 joins on the 3rd. Scope shows one run (R-L3-1207) and one batch (B310). C-S2-N is a watch link only.
- **AT-S2-02 (complaint-derived part only)** Suspect range 4412 to 4701, batch range 4000 to 4999; the two remainders (4000 to 4411, 4702 to 4999) are `unverified`, not cleared.
  The widening to 4410 to 4730 from the torque log is **not built** (see "Not built").
- **AT-S2-05** C-S2-4 (no serial) is a firm member through shared batch B310 plus text similarity. The gap list has `serial_unconfirmed` for it and the suspect range 4412 to 4701 stays attached to the incident.
- **AT-S2-07** With both scenarios loaded there are two incidents with no shared members.

## Replay output (full volume, scenario complaints only)

```
C-S1-1  none          novel=True  review=True      C-S1-2  created        novel=True  review=True
C-S1-NC1 watch        novel=True  review=True      C-S1-3  attached       novel=True  review=True
C-S1-4  pending_batch novel=True  review=True      C-S1-5  attached       novel=True  review=True
C-S2-1  none          novel=False review=False     C-S2-N  none           novel=False review=True
C-S2-2  created       novel=True  review=True      C-S2-3  attached       novel=True  review=True
C-S2-4  attached      novel=True  review=True
incident 08bb208d score=0.7795 novel=True members=['C-S1-1','C-S1-2','C-S1-3','C-S1-4*','C-S1-5']   (* = pending batch)
incident 4d1884dd score=1.0    novel=True members=['C-S2-1','C-S2-2','C-S2-3','C-S2-4']
```

## What the unit tests prove, by requirement

| Area | Tests |
|---|---|
| FR-002, FR-005, FR-006, FR-008, NFR-019 (`test_importer.py`, `test_normalise_profile.py`) | Rejects with reasons (future date, unparseable date, empty text, unknown product); read = loaded + rejected; chunked commits; raw text and raw date stored unmodified with job and row number; blank batch stays NULL and gets no link; re-import is idempotent; a changed field produces an update with old and new values in the audit log; a changed raw text is rejected as immutable; a missing required column blocks the import before any write; a saved profile is reused on a second file; XLSX; API ingest is idempotent. DD/MM, MM/DD, ISO and Excel serial dates; slashed dates are never guessed under `iso`. |
| FR-007 (`test_dq.py`) | DQ formula with fixed inputs (0.30·0.5 + 0.20 + 0.15 + 0.15 + 0.10 + 0.10·0.5); record without batch scores 0.30 lower than with one. |
| TRD 5.3 (`test_entity_resolution.py`) | Exact and normalised match; 0.92 to 0.98 is proposed and does not resolve; a close runner-up is ambiguous and not chosen; >= 0.98 creates a reversible `auto` alias; confirming needs a data admin; reversing leaves the customer row untouched; the audit chain still verifies. |
| FR-010 to FR-014 (`test_classifier.py`, `test_rules.py`, `test_extract_ids.py`, `test_embeddings.py`, `test_review.py`) | Per-class metrics with support; every model label has a confidence; low confidence goes to review with a reason; safety keywords set `safety_flag`; "batch B-402" is extracted as unconfirmed and never writes a confirmed link; reviewer correction stored with reviewer and time and audited; similar-complaint search returns score and shared attributes; embeddings deterministic and versioned; save/load round trip; **`ZT_EMBEDDING=bge`-style request falls back offline** to TF-IDF+SVD and records `fallback_reason` (sentence-transformers is not installed here). |
| FR-024 (`test_novelty.py`) | "Unusual residue in prepared product" is novel, "Strange smell on opening" is not; neighbours and distances returned; texts under 3 words never flagged. |
| FR-020 to FR-022 (`test_scorer.py`, `test_incidents.py`) | Itemised terms with value, weight and contribution; score clipped to [0, 1] and symmetric; mismatching firm identifiers are penalised; no identifiers degrades to text and time; candidate evidence is flagged and discounted; **two incidents within the margin are not attached (watch links, flagged ambiguous)**; a clear winner attaches and the other stays a watch link; pending members are never anchors; below threshold gives a watch link only; every link row points at two source complaints. |
| FR-030 to FR-037 (`test_trace.py`) | Backward genealogy from B401 (Line 1, run, L-7701, S-07, each with basis); forward from L-7701 exactly the four batches and customers A to E; candidates ranked with evidence and alternatives, never selected; empty candidate set reports a gap; a reported batch is not resolved across products; only QI/QM/CSA with a reason can confirm (PS, EXEC, DA fail); the database refuses a confirmed link without a decider; **a source scan shows no module other than `batch_candidates.py` assigns link status `confirmed`**; the full pipeline over both scenarios leaves zero confirmed links; suspect serial range uses only reported serials; CSV export drops customer and delivery columns for EXEC; trace p95 < 2 s. |

## Hard gates

| Gate | Evidence |
|---|---|
| Ambiguous matches never silently chosen | Candidate batches are returned ranked and stored as `candidate` (`auto_selected: false`); confirmed count is 0 after the full replay (command 13); two qualifying incidents within 0.05 are not attached (`test_incidents.py`); a fuzzy entity match with a close runner-up is not resolved. |
| Every link traceable to a source record | `complaint_link` rows reference two complaints and hold the explanation and config version; batch links hold method, score, alternatives and basis; scope rows hold `basis` lists such as `delivery_line:<id>`, `run_material:<id>`, `complaint:<id>`. |
| Hypotheses separate from verified | The pipeline writes no hypothesis or evidence rows (0 in command 13). Scope marks the suspect lot `potential` with the note "hypothesis about origin, not a verified cause". Verification of causes is G3. |
| Missing data stays NULL (H5) | Blank batch text stays NULL with no link; unresolved customer stays NULL with the raw text kept; a blank in a re-imported file does not erase a stored value. |

## Failures and corrections found while verifying (honest record)

1. First replay on the small dataset put **C-S2-N (negative control) into the scenario-2 incident** (score 0.565, from a shared supplier S-05 through different lots plus text 0.76). Fixed with the negative `identifier_mismatch` term (deviation 12); after the change C-S2-N is a watch link.
2. First tuning left **C-S1-3 as a watch link** (0.549 against the 0.55 threshold). Fixed by raising lot weight to 0.30 and family weight to 0.10, which keeps NC1 at 0.49 (deviation 12). These weights were tuned on the scenarios themselves.
3. With the 95th-percentile novelty threshold every complaint was flagged novel (threshold 0.186); at the 99th percentile on history excluding a 30-day window, threshold 0.30 on the 1,500-row set and 0.128 on the full set. On the small set C-S1-1 is *not* flagged novel (distance 0.225 vs 0.30); it goes to review through low classification confidence instead. On the full set it is flagged.
4. A full `make test` failed once (`test_report_has_metrics_per_class_with_support`, macro-F1 0.117) after I regenerated the full-volume data: ground truth was read from the repository's `data/synthetic` instead of the test dataset. Fixed by passing `synth_dir` to `build_models`; the suite then passed (194).
5. The first `train-models` run on the imported database crashed (`min() iterable argument is empty`) because the importer did not store the historical category label. Fixed (`legacy_label` mapping field); full run then succeeded.

## Observations that are not failures

- Background replay complaints (`C-S1-BG-*`) form their own candidate incidents with historical complaints from the final days of history (for example `C-S1-BG-13, C-S1-BG-26, HC-023978, HC-023979`, 8 such incidents). They share a batch or lot and category, and none contains a scenario-1 member. They are unreviewed candidates, which is the intended output; whether the 0.55 threshold is right for real data is open (TRD 11.3 needs labelled evaluation).
- Customer D's candidate list is B402 then B380 because of delivery recency (11.6 vs 46.6 days) before incident overlap is added; the overlap term (0.25) widens the gap after the complaint joins the incident.

## Review-fix round (after `g2-verdict.json`, commit f3e198b)
Fresh clone: `git clone . /tmp/zt_clone && cd /tmp/zt_clone && make setup` (30 s), then:
| Command | Result |
|---|---|
| `make test` | **217 passed, 10 deselected (slow), 1 warning in 96 s.** 23 new tests over the 194 above. |
| `make lint` | `All checks passed!` |
| `cd backend && .venv/bin/pytest tests/acceptance -q` | 11 passed (AT-S1-01..06, AT-S2-01, 02, 05, 07 unchanged). |
| `make heldout` (`pytest -m slow tests/acceptance/test_heldout.py -v`) | First run 4 passed, 5 xfailed. After the specificity and agreement change: **9 passed**. See "Held-out check". |
New tests: `tests/integration/test_curation.py` (10: role and reason enforcement, remove, split, no regrouping after split or remove, exclusion lifted only by new evidence, merge, last-member dismissal, recurrence flag with CAPA link, no flag without scope overlap or on open incidents) and `tests/unit/test_related_and_sql.py` (13: unresolved links held or loaded with NULL, `resolve_pending`, per-kind independence, reconcile counts, SQL source import, idempotency, query refusal).
Findings addressed: FR-023 (curation), FR-027 (recurrence, threshold 0.45 set in `correlation.yaml` before any run, not fitted), FR-001 SQL source, FR-003 unresolved links (7 file kinds), deferrals recorded in `plan.md`, `docs/FR_COVERAGE.md`, `docs/DEVIATIONS.md` rows 13 and 16 as proposals pending approval, fresh-clone run (above), held-out check (below).
## Held-out check (weights tuned on seed 42)
Method: `tests/acceptance/test_heldout.py` builds a new dataset and models per case and replays scenarios 1 and 2 one complaint at a time. Each case checks:
- all five S1 complaints and all four S2 complaints sit in their incidents;
- C-S1-4 stays pending;
- the two incidents share no member;
- no negative control (C-S1-NC1, C-S1-NC2, C-S2-N) is in either scenario incident;
- C-S1-NC1 has only watch rows, which keeps it visible for review.

Weights and thresholds in `correlation.yaml` are unchanged.

Cases: seeds 1, 2, 3, 7, 11, 2024, plus perturbed replays (typos, "FWD: RE:", times shifted up to 2 h, reformatted batch codes) on seeds 7, 99 and 5. Seed 42 is the acceptance suite.

**Before (commit f3e198b):** 4 pass, 5 fail (seeds 1, 2, 2024; perturbed 99, 5). Recall held in every case. The failure was precision: C-S1-NC1 (product Z, different batch) shared a background material lot with C-S1-1 by chance. In seed 2024 that lot was L-2702, scoring 0.590 = lot 0.300 + supplier 0.080 + time 0.095 + category 0.100 + text 0.015. In perturbed seed 5 it was L-2701 at 0.745.

**Change 1, lot specificity:** the shared-lot value is now the lot's IDF-style factor, log(N/n) / log(N). N is the number of all batches and n is the number of batches the lot feeds. A lot in one batch counts 1.0; L-7701 (4 of about 6,000 batches) counts 0.84. The factor is stored per lot in the link explanation (`terms[].specificity`) and printed in the summary, for example `shared_material_lot L-7701 (specificity 0.84) +0.252`. Batches, runs and lines are single units and count 1.0. Result: 9 of 10 runs pass (seed 42 and 8 held-out). Perturbed seed 5 still fails because L-2701 is specific too (0.87): it is a background lot in the same production run as L-7701.

**Change 2, dominant-entity agreement** (`correlation/incidents.py`):
- To attach, a complaint must share the incident's dominant batch, lot or run: the one shared by the most voting members (at least 2, ties included). Otherwise it stays a watch link. The link carries `dominant_entity_check` with the dominant codes and a note to review and merge if it belongs.
- Only members that share a batch or run with another member vote. A member linked through one lot only does not vote, so it cannot pull the incident towards its own lot.
- After each attach, members the engine added are re-checked against the current dominant entity. Any that no longer share it become watch links, audited as `incident.demote_to_watch`. Rows created or moved by merge or split are never touched.

In perturbed seed 5, C-S1-NC1 attached while L-2701 and L-7701 were tied. When C-S1-3 and C-S1-5 arrived, L-7701 became dominant and C-S1-NC1 was demoted to a watch link. Merge, split and remove (FR-023) can still bring it back.

**After:**
| Command | Result |
|---|---|
| `make heldout` | **9 passed in 75 s** (seeds 1, 2, 3, 7, 11, 2024; perturbed 7, 99, 5). No xfail left. |
| `make test` | **221 passed, 10 deselected (slow), 1 warning in 93 s** |
| `cd backend && .venv/bin/pytest tests/acceptance -q` | 11 passed |
| `make lint` | `All checks passed!` |

C-S1-NC1 final score by run, after the change (watch in every run): seed 42 0.45; seed 1 0.52; seed 2 0.54; seed 3 0.45; seed 7 0.45; seed 11 0.44; seed 2024 0.53; perturbed 7 0.45; perturbed 99 0.54; perturbed 5 0.74 (demoted by agreement).

S1 member scores after the change: C-S1-3 is the lowest member in every run, between 0.57 and 0.85. That margin over 0.55 is small.

Full volume, seed 42 (`generate`, `seed --no-complaints`, `import`, `train-models`, `replay`):
- **Scenario incidents:** S1 has C-S1-1, 2, 3, 5 plus C-S1-4 pending. S2 has C-S2-1 to 4. C-S1-NC1 is a watch link (0.453). C-S1-NC2 and C-S2-N have no incident rows.
- **Counts:** 11 incidents (10 before); confirmed batch links 0; hypotheses 0; `verify-audit` OK.
- **Latency:** per-complaint median 0.146 s, p95 0.240 s.

Fresh clone of commit 42a3cbe (`git clone . /tmp/zt_clone2 && make setup`): `make test` 221 passed, 10 deselected in 105 s; `make lint` all checks passed; `make heldout` 9 passed in 74 s.

Open observation, outside the check: in perturbed seed 99, C-S2-N became a member (0.58) of a *background* candidate incident. It is not in either scenario incident.

## Not built (see `docs/FR_COVERAGE.md` and `docs/DEVIATIONS.md` row 13)

Taxonomy management (FR-015), nightly reconciliation (FR-026),
containment recommendation (FR-036, G3), widening the serial range from the torque log (AT-S2-02 widening part), alerts and the API. Nothing in the M3/M4 results above depends on them.
