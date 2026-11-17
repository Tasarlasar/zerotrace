# FR coverage (final, G5)

Source of the FR list: TRD section 3 (77 FRs). Status values: **Implemented** (built, and a test or a recorded run covers it), **Partial** (built, with the gap stated), **Deferred** (not built). Priority is the TRD's M, S or C.
Evidence: tests ran in `docs/VERIFICATION_G5.md`; earlier runs are in `VERIFICATION_G1` to `G4`. Test paths are under `backend/tests/`, code paths under `backend/src/zerotrace/` unless they start with `frontend/`.
A claim in the Notes column about a target (for example a latency) is made only where a run is recorded; otherwise the note says it was not measured.

| FR | Pri | Status | Code | Tests or evidence | Notes |
|---|---|---|---|---|---|
| FR-001 | M | Implemented | ingestion/importer.py, sql_source.py | unit/test_importer.py, test_related_and_sql.py | CSV, XLSX and one read-only SQL SELECT. 24,000-row import reconciles (VERIFICATION_G4 #1). The 5-minute target was not timed separately; the run took 20 s. |
| FR-002 | M | Implemented | ingestion/mapping.py | unit/test_importer.py | Saved profiles; missing required fields block the import. |
| FR-003 | M | Implemented | ingestion/related.py | unit/test_related_and_sql.py | Seven related-file kinds; unresolved references kept as unresolved-link records. |
| FR-004 | M | Partial | api/routers/complaints.py (POST /complaints), nlp/pipeline.py | acceptance/test_api_scenarios.py | API is idempotent and built. No web form for intake (DEVIATIONS G4-1). The 1 s p95 for the POST alone was not measured; per-complaint pipeline p95 is under 5 s (test_at_s1.py). |
| FR-005 | M | Implemented | ingestion/importer.py, models.py | unit/test_importer.py | Source id, raw text and import job kept. |
| FR-006 | M | Implemented | ingestion/normalise.py | unit/test_normalise.py, test_normalise_profile.py | Raw values kept; bad dates rejected, never defaulted. Unit normalisation not built (no unit fields in the data). |
| FR-007 | S | Implemented | ingestion/dq.py | unit/test_dq.py | Per-record score and per-import mean. Shown as K17 in the KPI panel. |
| FR-008 | S | Implemented | ingestion/importer.py | unit/test_importer.py | Re-import writes a diff and an audit entry. |
| FR-010 | M | Implemented | nlp/classifier.py | unit/test_classifier.py | Two-level taxonomy, multi-label, confidence. Metrics are on synthetic data only (docs/reviews/classifier_report.md); real-data F1 is untested. |
| FR-011 | M | Implemented | config/taxonomy.yaml, nlp/taxonomy.py | unit/test_classifier.py, test_rules.py | Nine categories plus Unclassified/Novel. |
| FR-012 | M | Implemented | nlp/review.py, GET /review-queue, POST /complaints/{id}/labels | unit/test_review.py | Threshold 0.55; corrections stored with reviewer. |
| FR-013 | S | Implemented | nlp/extract_ids.py | unit/test_extract_ids.py | Candidates stay unconfirmed. |
| FR-014 | M | Implemented | nlp/embeddings.py, vector_index.py | unit/test_embeddings.py (slow benchmark) | TF-IDF + SVD vectors, not a neural model (DEVIATIONS). 25,000-vector p95 under 500 ms is a slow test; see VERIFICATION_G5 for whether it ran this time. |
| FR-015 | S | Deferred | - | - | Taxonomy add/rename/merge with versioning not built. |
| FR-020 | M | Implemented | correlation/incidents.py, scorer.py | unit/test_scorer.py, test_incidents.py, acceptance/test_at_s1.py | Scenario 1 grouped by the 4th complaint; per-complaint p95 under 5 s. |
| FR-021 | M | Implemented | correlation/scorer.py | acceptance/test_at_s1.py (AT-S1-03) | Itemised evidence and weights per link. |
| FR-022 | M | Implemented | correlation/incidents.py | unit/test_incidents.py | Attach, create or watch by configured thresholds (config/correlation.yaml). |
| FR-023 | M | Implemented | correlation/curation.py, incidents router merge/split/remove-member | integration/test_curation.py | Endpoints exist, no UI (DEVIATIONS G4-2). |
| FR-024 | M | Implemented | correlation/novelty.py | unit/test_novelty.py, acceptance/test_at_s1.py (AT-S1-01) | Flag with nearest neighbours and distances. |
| FR-025 | S | Deferred | - | - | Rate-anomaly (CUSUM) not built. Deferred by build orchestrator to protect validated incident ranking; pending owner confirmation (the owner has not been asked). Nothing flags a rising complaint rate. Trend term T in the risk score stays 0 with a visible note (DEVIATIONS 25). |
| FR-026 | S | Deferred | - | - | Nightly reconciliation not built; Deferred by build orchestrator to protect validated incident ranking; pending owner confirmation (the owner has not been asked). no job scheduler (DEVIATIONS G4-6). |
| FR-027 | M | Implemented | correlation/recurrence.py | integration/test_curation.py | Flag and CAPA link; never reopens an incident. |
| FR-030 | M | Implemented | trace/genealogy.py | unit/test_trace.py | Plain joins instead of recursive CTEs (DEVIATIONS 8). |
| FR-031 | M | Implemented | trace/genealogy.py, trace/scope.py | unit/test_trace.py, acceptance/test_at_s1.py (AT-S1-05) | Forward trace from lot returns all four scenario batches. |
| FR-032 | M | Implemented | trace/scope.py | acceptance/test_at_s1.py (AT-S1-05) | Confirmed, potential, unverified, with basis. |
| FR-033 | M | Implemented | trace/batch_candidates.py | acceptance/test_at_s1.py (AT-S1-06) | Ranked candidates; only confirm_batch_link writes confirmed. |
| FR-034 | S | Implemented | trace/serials.py, investigation/log_evidence.py | acceptance/test_at_g3.py (AT-S2-02) | Range 4412-4701 widened to 4410-4730 from the torque log. |
| FR-035 | M | Implemented | trace/exports.py, GET /incidents/{id}/export | unit/test_trace.py | Role-filtered CSV. |
| FR-036 | S | Implemented | investigation/containment.py | acceptance/test_at_g3.py (AT-S1-09) | Approval task only; a test scans the source for outbound clients. |
| FR-037 | M | Implemented | trace/scope.py (gaps) | acceptance/test_at_s1.py | Gap list with suggested request. |
| FR-040 | M | Implemented | investigation/plan.py, config/check_library.yaml | unit/test_plan.py, acceptance/test_at_g3.py (AT-S1-07) | 62 checks, nine domains (TRD names eight), each with a reason. |
| FR-041 | M | Implemented | investigation/check_library.py | unit/test_plan.py | Add, edit, retire, version. Read-only list in the API; no editor UI. |
| FR-042 | M | Implemented | investigation/hypotheses.py | unit/test_hypotheses.py | Supporting and contradicting evidence with counts. |
| FR-043 | M | Implemented | investigation/hypotheses.py, models.py CHECK | unit/test_hypotheses.py, acceptance/test_at_g3.py (AT-S1-08) | Only a QM verifies; the database also refuses Verified without a verifier. |
| FR-044 | M | Implemented | investigation/tasks.py | acceptance/test_at_g3.py | In-app notifications for due and overdue; run by POST /jobs/deadline-check, no scheduler. |
| FR-045 | S | Implemented | investigation/hypotheses.py | unit/test_hypotheses.py | Visible evidence-score terms. |
| FR-046 | S | Implemented | investigation/similar.py | acceptance/test_at_g3.py (AT-S1-11) | Closed scenario 1 incident retrieved for a reworded complaint. |
| FR-047 | M | Implemented | investigation/state.py | unit/test_state_machine.py, acceptance/test_at_g3.py | Closure blocked without verified evidence and QM approval. |
| FR-048 | S | Implemented | investigation/learning.py | acceptance/test_at_g3.py (AT-S1-11) | Proposals wait for QM decision. |
| FR-049 | C | Deferred | - | - | LLM incident summary not built. Hypotheses come from the rule engine only. |
| FR-050 | M | Implemented | resolution/sla.py | unit/test_sla.py | Business-hour clock, 75 % warning, breach alert. Only for complaints that have a remedy proposal. |
| FR-051 | M | Implemented | resolution/policy.py, config/policy.yaml | unit/test_policy.py, test_remedies.py | One test per rule; rule id and policy version stored. |
| FR-052 | M | Partial | resolution/remedies.py | unit/test_remedies.py | Tier 1 by CSA and tier 2 by QM work. Tier 3 cannot complete (DEVIATIONS 18). |
| FR-053 | M | Implemented | resolution/safety.py | acceptance/test_at_g3.py | Urgent QM task; approvals and drafts blocked until acknowledged. The 1-minute target is satisfied by synchronous creation, not timed. |
| FR-054 | M | Implemented | resolution/drafts.py, notifications/mailbox.py | unit/test_drafts.py | Send needs a recorded approver; the only output is an .eml file. The optional LLM was never run against a real model. |
| FR-055 | M | Implemented | resolution/remedies.py | acceptance/test_at_g3.py | Tier 1 approved while investigating. |
| FR-056 | S | Partial | resolution/remedies.py, POST /incidents/{id}/resolutions/propose | acceptance/test_at_g3.py (AT-S1-10) | One proposal per customer, each decided alone. No batch-approve action. |
| FR-057 | S | Partial | resolution/remedies.py | unit/test_remedies.py | Repeat-claim and value-mismatch flags. 'Unusual value' flag not built. |
| FR-058 | M | Implemented | resolution/remedies.py | unit/test_remedies.py | State machine enforced (plus Rejected and Waived). |
| FR-059 | C | Deferred | - | - | Satisfaction follow-up and reopen not built. |
| FR-060 | M | Implemented | investigation/capa.py | unit/test_capa.py | Required fields enforced; approval and verification by QM. |
| FR-061 | S | Implemented | investigation/capa.py | unit/test_capa.py | Before and after rate per 1,000 units; 'effective' needs QM sign-off. |
| FR-062 | S | Implemented | investigation/capa.py | unit/test_capa.py | Prior ineffective action blocks saving until acknowledged. |
| FR-070 | M | Partial | analytics/pareto.py, GET /analytics/pareto | integration/test_api_security.py (reconciles with DB) | Dimensions: category, product, customer. Line and supplier not built. Date filters work through the API. |
| FR-071 | M | Implemented | analytics/pareto.py (trends), GET /analytics/trends | integration/test_api_latency.py (slow) | Raw and rate per million units; missing units shown as 'not normalisable'. |
| FR-072 | M | Partial | analytics/pareto.py (chronic), GET /analytics/chronic | integration/test_api_latency.py (slow) | Rule 3 complaints, 12 months, 2 batches. Product and category only (no line). Thresholds are function arguments; the API uses defaults. |
| FR-073 | S | Deferred | - | - | Contingency views not built. |
| FR-074 | M | Partial | analytics/ranking.py, GET /analytics/risk-ranking | unit/test_ranking.py, integration/test_api_security.py | Products, lines and suppliers ranked by a visible weighted sum of counts (complaints in 12 months, chronic pairs, live incidents, verified causes); weights returned with the result. No UI panel, no time trend term, no process-parameter or defect-rate inputs (DEVIATIONS G5-1). Checked on unit fixtures and the API route; not run against the 24,000-complaint database. |
| FR-075 | S | Deferred | - | - | History-wide action-effectiveness report not built. FR-061 and FR-062 cover single actions. |
| FR-076 | S | Partial | analytics/checklist.py, api/routers/checklists.py | unit/test_checklist.py, acceptance/test_at_s2_06.py, integration/test_api_security.py | On-demand generation per line, not a monthly schedule. Items cite verified incidents and chronic problems; QM publishes; PS ticks with a note. Per product checklists and UI not built. AT-S2-06 end to end (scenario 2 replayed, closed through the workflow functions, then the L3 checklist) is `acceptance/test_at_s2_06.py`; it calls module functions, not the HTTP API, because verify-actions and effectiveness sign-off have no route. The chronic-problem branch is tested in `unit/test_checklist.py` on a hand-built fixture. |
| FR-077 | S | Partial | analytics/predictive.py, GET /analytics/predictions, zerotrace-cli eval-predictive | unit/test_predictive.py, docs/reviews/predictive_report.md | Time split without leakage, seasonal-naive baseline, bootstrap interval, honest label. Brier score replaces MASE and there is one split, not 12 rolling folds. No UI panel. The interval reflects model refit spread only. |
| FR-078 | M | Partial | investigation/plan.py, analytics/checklist.py | unit/test_plan.py, unit/test_checklist.py | Check-plan items carry reason and hypothesis state; checklist items carry source incident. No single recommendations view that merges them. |
| FR-080 | M | Partial | risk/scoring.py | unit/test_risk.py | Incident risk only, tested to 2 decimals. Single-complaint and product/line/supplier risk not built; T term is 0. |
| FR-081 | M | Implemented | risk/scoring.py | unit/test_risk.py, acceptance/test_at_g3.py (AT-S1-12) | Uncertainty stored and shown apart; missing batch never lowers risk. |
| FR-082 | S | Partial | risk/scoring.py, config/risk.yaml | unit/test_risk.py | Versions stored and recorded on scores. No QM edit endpoint (DEVIATIONS G4-3). |
| FR-090 | M | Partial | frontend/src/pages/CommandCentre.tsx | acceptance/test_api_scenarios.py, VERIFICATION_G4 screenshots | Refreshes by polling every 5 s (no SSE). Ranking by risk and SLA state shown. The 30 s update target was not timed in a browser. |
| FR-091 | M | Partial | frontend/src/pages/QualityOverview.tsx | vitest (frontend/src/__tests__), VERIFICATION_G4 | Pareto, trend, chronic list, KPIs and data completeness. High-risk ranking exists in the API (FR-074) but the page does not show it. 3 s load at 25,000 complaints not timed in a browser; API calls are 70-185 ms p95. |
| FR-092 | M | Partial | frontend/src/pages/incident/*.tsx | VERIFICATION_G4 screenshots | Overview, scope, investigation and resolution tabs exist. The two-click rule was not measured. Curation actions have no UI. |
| FR-093 | M | Partial | notifications/alerts.py, frontend AlertBell.tsx | acceptance/test_api_scenarios.py | In-app alerts poll every 5 s. Email is an .eml file in the outbox, no SMTP, not tested against a mailbox. No per-type preferences. |
| FR-094 | M | Partial | analytics/kpis.py, GET /kpis | integration/test_api_security.py | Subset K1, K3, K6-K12, K14, K17, K19 with formula, numerator and denominator (DEVIATIONS G4-7). |
| FR-095 | C | Deferred | - | - | Read-only reporting views for BI tools not built. |
| FR-096 | S | Implemented | api/deps.py customer_view, api/routers/analytics.py | integration/test_api_security.py | EXEC gets no customer names; Pareto customers redacted. |
| FR-100 | M | Implemented | rbac.py, auth.py | unit/test_rbac.py, test_auth.py, integration/test_api_security.py | Deny by default; a test walks every route for a permission. Local accounts only, no OIDC. |
| FR-101 | M | Implemented | audit.py, db.py triggers | unit/test_audit.py | Hash-chained; update and delete blocked by triggers. |
| FR-102 | M | Implemented | synth/loader.py, zerotrace-cli seed | integration/test_loader.py | Scenarios 1 and 2 plus expected-results files. |
| FR-103 | S | Partial | api/routers/system.py (GET /models), models.py ConfigVersion | unit/test_config.py | Registry view of model and config versions. Metrics and training window not shown; the predictive model is not in the registry. |
| FR-104 | M | Partial | nlp/review.py, correlation/curation.py, investigation/hypotheses.py | unit/test_review.py, integration/test_curation.py | Label corrections, link decisions and hypothesis outcomes are stored. No training export command. |

Totals: 50 Implemented, 19 Partial, 8 Deferred (77).

Must-priority FRs not fully implemented: FR-004, FR-052, FR-070, FR-072, FR-074, FR-078, FR-080, FR-090, FR-091, FR-092, FR-093, FR-094, FR-104. None is deferred outright; the gap is in the Notes column.

## NFRs touched
- NFR-018 (import counts reconcile): implemented, `unit/test_importer.py`.
- NFR-019 (missing values stay NULL): implemented, `integration/test_loader.py`.
- NFR-003/004 (scale and latency on PostgreSQL): not tested; SQLite is used (DEVIATIONS 1).
- NFR-021 (Docker Compose): file provided, never run (DEVIATIONS 2).
