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
## Open item that is not an FR
Correlation weights fail a held-out check on 5 of 9 other seeds or perturbed replays (a negative control joins the scenario-1 incident). See `docs/VERIFICATION_G2.md`, "Held-out check". Decision pending with the user.
