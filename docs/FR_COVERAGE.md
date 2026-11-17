# FR coverage for G2 (M3 ingestion/classification, M4 correlation/traceability)
Status values: **Built** (code and test exist), **Partial** (what is missing is stated), **Deferred** (not built; the target gate is a proposal that needs user approval before it counts). Owner is the delivering role in this workflow. Evidence is in `docs/VERIFICATION_G2.md`.
| FR | Pri | Status | Notes | Owner | Gate |
|---|---|---|---|---|---|
| FR-001 | M | Built | CSV, XLSX and SQL source (`ingestion/sql_source.py`; one read-only SELECT, password never stored). CLI `import --sql-url --query`. | Developer | G2 |
| FR-002 | M | Built | Mapping profiles saved and reused; required fields block the import. | Developer | G2 |
| FR-003 | M | Built | Seven related-file kinds (`ingestion/related.py`). Unresolved references become `unresolved_link` records: required ones hold the whole row, optional ones load with NULL. `resolve_pending` retries. Related files use the synthetic column names, not a mapping profile. Units shipped and serial ranges are loaded only by the reference loader. | Developer | G2 |
| FR-004 | M | Partial | Idempotent single-complaint ingest function and the full pipeline exist (`ingest_and_process`). The HTTP endpoint and the web form are G4. | Developer | G4 (already in plan) |
| FR-005 | M | Built | Source id, raw text and lineage kept. | Developer | G2 |
| FR-006 | M | Built | Dates, products, customers; raw values kept. Units normalisation is not built (no unit fields in the data). | Developer | G2 |
| FR-007 | S | Built | Per-record DQ score with parts; per-import mean. | Developer | G2 |
| FR-008 | S | Built | Re-import with diff and audit. | Developer | G2 |
| FR-010 | M | Built | Two-level taxonomy v1, multi-label, primary label and confidence. | Developer | G2 |
| FR-011 | M | Built | Seed categories and Unclassified/Novel. | Developer | G2 |
| FR-012 | M | Built | Review queue below 0.55 or Novel. | Developer | G2 |
| FR-013 | S | Built | Extracted identifiers are unconfirmed candidates only. | Developer | G2 |
| FR-014 | M | Built | TF-IDF+SVD embeddings, offline fallback, top-k search. | Developer | G2 |
| FR-015 | S | Deferred | Taxonomy add/rename/merge with versioning not built. Plan says "only if time". | Developer | G5 (proposed) |
| FR-020 | M | Built | | Developer | G2 |
| FR-021 | M | Built | Itemised explanation per link; incident score. | Developer | G2 |
| FR-022 | M | Built | Attach / create / watch by thresholds; ambiguity margin. | Developer | G2 |
| FR-023 | M | Built | `correlation/curation.py`: merge, split, remove; reason required, role `incident.write` (QM, QI), audited, history kept, pair exclusions with an evidence signature so a split pair is not regrouped without new evidence. The API/UI for these actions is G4. | Developer | G2 |
| FR-024 | M | Built | Novelty flag with neighbours and distances. | Developer | G2 |
| FR-025 | S | Deferred | Already planned for G5. | Developer | G5 (plan) |
| FR-026 | S | Deferred | Nightly reconciliation not built. | Developer | G4 (proposed, with the job runner) |
| FR-027 | M | Built | `correlation/recurrence.py`: flag against closed/monitoring incidents on shared firm identifiers, score >= `recurrence.threshold` (0.45), later than the incident; links the CAPA; never reopens. Hooked into `process_complaint`. | Developer | G2 |
| FR-030 | M | Built | | Developer | G2 |
| FR-031 | M | Built | | Developer | G2 |
| FR-032 | M | Built | | Developer | G2 |
| FR-033 | M | Built | Ranked candidates; only `confirm_batch_link` writes confirmed. | Developer | G2 |
| FR-034 | S | Partial | Suspect range from complaints and unverified remainders built. Widening from the torque log (AT-S2-02) not built. | Developer | G3 (proposed, with the check engine) |
| FR-035 | M | Built | Role-filtered CSV export. | Developer | G2 |
| FR-036 | S | Deferred | Already planned for G3. | Developer | G3 (plan) |
| FR-037 | M | Built | Gap list with suggested requests. | Developer | G2 |
| NFR-018 | | Built | read = loaded + updated + unchanged + rejected (+ held for related files). | Developer | G2 |
| NFR-019 | | Built | Missing values stay NULL. | Developer | G2 |
## Correlation precision (not an FR)
Held-out check now passes on 9 of 9 other seeds and perturbed replays, after lot specificity and dominant-entity agreement were added (`docs/DEVIATIONS.md` row 16).

# FR coverage for G3 (M5 investigation check engine and risk, M6 customer resolution)
Same status values as above. Evidence is in `docs/VERIFICATION_G3.md`. API endpoints and screens for these functions are G4.
| FR | Pri | Status | Notes | Owner | Gate |
|---|---|---|---|---|---|
| FR-034 | S | Built | Process-log window attached as evidence widens the potential serial range (4412-4701 to 4410-4730 in scenario 2); units outside stay unverified. Needs the log's unit counter (deviation 26). | Developer | G3 |
| FR-036 | S | Built | Containment recommendation is an approval task for the QM. No outbound client exists (test scans the source). | Developer | G3 |
| FR-040 | M | Built | 62 checks in 9 domains; plan with "why proposed" from the selecting rule (deviation 23). | Developer | G3 |
| FR-041 | M | Built | Add, edit, retire, version with audit and role check. Screens and endpoints are G4. | Developer | G3 |
| FR-042 | M | Built | Hypotheses, evidence, supporting and contradicting links with weights and counts. | Developer | G3 |
| FR-043 | M | Built | Verified only through `verify_hypothesis` (QM). A database CHECK also refuses Verified without a verifier. | Developer | G3 |
| FR-044 | M | Built | Assign, complete (result or reason), due-in-24-h and overdue alerts in the app. No e-mail for task alerts. | Developer | G3 |
| FR-045 | S | Built | Evidence score with visible terms; open checks re-ranked toward the leading hypotheses. | Developer | G3 |
| FR-046 | S | Built | Closed incidents with a verified cause ranked by cosine and category overlap, both shown. | Developer | G3 |
| FR-047 | M | Built | cause_verified needs a verified hypothesis with qualifying evidence; closing also needs signed CAPA effectiveness and closed or waived resolutions. | Developer | G3 |
| FR-048 | S | Built | Closure queues yield, new-check and low-yield proposals; nothing changes until a QM decides. | Developer | G3 |
| FR-049 | C | Not built | LLM incident summary and draft hypotheses. Hypotheses come from the engine only. | Developer | none planned |
| FR-050 | M | Built | Clock in business hours (safety 1 h), 75 % warning and breach alerts. Alerts cover complaints that have a remedy proposal. | Developer | G3 |
| FR-051 | M | Built | Declarative policy, one test per rule, rule ID and version stored on each proposal. R-021 added (deviation 19). | Developer | G3 |
| FR-052 | M | Built | Approval needs the tier's permission; a refused attempt changes nothing. Tier 2 is QM only and tier 3 cannot complete yet (deviation 18). | Developer | G3 |
| FR-053 | M | Built | Urgent QM task and critical alert on the safety flag; approvals and drafts blocked until a QM acknowledges. | Developer | G3 |
| FR-054 | M | Built | Template drafts, optional fact-locked LLM wording, one send path that needs a recorded approver. | Developer | G3 |
| FR-055 | M | Built | Tier 1 remedy proposed and approved while the incident is investigating. | Developer | G3 |
| FR-056 | S | Built | One proposal per customer in scope, each decided on its own. There is no batch-approve action yet (G4). | Developer | G3 |
| FR-057 | S | Built | Repeat claimant (3 in 90 days) and value mismatch flags; never reject. "Unusual value" flag not built. | Developer | G3 |
| FR-058 | M | Built | Proposed, Approved, Offered, Accepted, Fulfilled, Closed, Declined; also Rejected and Waived (both count as finished for closure). | Developer | G3 |
| FR-059 | C | Not built | Customer satisfaction follow-up and reopen. | Developer | none planned |
| FR-060 | M | Built | Required fields enforced, approval and action verification by the QM. | Developer | G3 |
| FR-061 | S | Built | Before and after counts and rate per 1,000 units; a missing volume gives "not normalisable", and "effective" needs a QM sign-off. | Developer | G3 |
| FR-062 | S | Built | A similar action recorded as ineffective (CAPA or history) blocks saving until acknowledged. | Developer | G3 |
| FR-080 | M | Partial | Incident risk built and unit-tested to 2 decimals. Single complaint and product/line/supplier risk (FR-074) are G5; trend T is 0 (deviation 25). | Developer | G5 |
| FR-081 | M | Built | U stored and shown apart from Risk with a gap list; it only adds to the sort key. | Developer | G3 |
| FR-082 | S | Partial | Config versions are stored and each score records its version; recalculation is an explicit call. The QM edit endpoint is G4. | Developer | G4 |
