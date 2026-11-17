# Implementation Plan: ZeroTrace MVP

Source of truth: `/Users/home/College/Sakthi Hack/ZeroTrace_TRD.md` (sections 3, 5-10, 14-16). Environment: `docs/ENVIRONMENT.md` (python3 3.14 default, `/opt/homebrew/bin/python3.12` available, node 26, npm 11, sqlite3; **no Docker, no Postgres**).
Repo root: `/Users/home/College/Sakthi Hack/zerotrace` (all paths below are relative to it; always use absolute paths in tools).

## 0. Decisions recorded (TRD picks kept; only forced substitutions listed)

| # | Decision | Rationale | DEVIATIONS.md entry |
|---|---|---|---|
| 1 | Keep TRD stack: FastAPI, Pydantic v2, SQLAlchemy 2, scikit-learn, statsmodels (only if wheels install; otherwise hand-coded CUSUM/seasonal-naive in numpy), React 18 + TS + Vite + Recharts, YAML policy/check library, local accounts. | TRD section 6.1 locked. | none |
| 2 | **SQLite (WAL, foreign keys ON) replaces PostgreSQL 16.** Genealogy uses SQLite recursive CTEs (D5 stays). Vector search = numpy cosine over a BLOB column behind a `VectorIndex` interface. JSON columns replace JSONB. Trigram match replaced by `rapidfuzz`/difflib token similarity. | No Docker/Postgres installed. Same SQL dialect features needed, single file, fastest demo. Repository layer keeps Postgres swap possible. | D1, NFR-021 (compose), NFR-003/004 untested at scale |
| 3 | Python **3.12 venv** at `backend/.venv` (not 3.11, not default 3.14). Fall back to 3.13 miniconda only if a wheel is missing. | 3.14 wheels for sklearn/numpy risk; 3.12 is installed. | note |
| 4 | **Embeddings: `EmbeddingProvider` interface; default = TF-IDF (word+char n-grams) -> TruncatedSVD(128) -> L2 norm, fitted on the background corpus and saved with a version string.** `bge-small-en-v1.5` provider is implemented but only used if `sentence-transformers` and the model are already present. | Offline, deterministic, no model download; D8 pick preserved as optional. Explainability > model sophistication. | D8 |
| 5 | Jobs: **synchronous in-process pipeline** (`process_complaint()` called after insert) plus a `jobs.py` function for nightly reconciliation run by CLI/endpoint. No procrastinate. | Time-to-demo > simplicity of infra; TRD D3b nightly job still exists. | D3b/jobs |
| 6 | Migrations: `Base.metadata.create_all` + `schema_version` row, no Alembic. | Time-to-demo; SQLite single file. | WBS1 |
| 7 | Alerts: in-app, persisted `alert` table, UI polls every 5 s; SSE endpoint omitted. Email: `Notifier` interface with `FileMailbox` (writes .eml to `data/outbox/`) as the test mailbox; SMTP optional. | No MailHog/Docker. FR-093 satisfied at 30 s via polling. | FR-093 |
| 8 | Auth: local users, Argon2 (`argon2-cffi`; fall back to `hashlib.scrypt` if install fails), opaque server-side session tokens with 30 min idle expiry, deny-by-default route-permission table. | NFR-008/009. | none |
| 9 | Audit log hash-chained (SHA-256 over prev_hash + canonical JSON), append-only enforced by SQLite triggers blocking UPDATE/DELETE. | NFR-011, FR-101. | none |
| 10 | Correlation uses additive weighted scorer from `config/correlation.yaml` (D3). Candidate-batch matching is a separate ranker; **no code path writes `status='confirmed'` except `confirm_batch_link(actor_role in QI/QM/CSA)`** and a test proves it. | Hard gate. | none |
| 11 | LLM: `LLMGateway` interface, `TemplateDrafter` is the only implementation shipped enabled; an `OllamaDrafter` stub is present, off by default, wrapped by a fact-lock validator. Tests run with LLM off. | D7, hard gate. | D7 |
| 12 | Where the TRD scoring conflicts with the owner's order (time-to-demo > explainability > simplicity > cost > model sophistication): items 2, 4, 5, 6, 7 above are the differences; also **classifier = rules + TF-IDF logistic regression (calibrated) on the TF-IDF features, embedding features optional**, not embedding-first (D2 pick E kept structurally: rules, model, review queue). Listed in DEVIATIONS.md. | Simplicity, offline. | D2 |
| 13 | Priority within MVP: P0 pillars A-D first; Pillar E (Pareto, trend, chronic, checklist, predictive) last and thin. FR-073 relationships, FR-095 Power BI views, FR-025 advanced anomaly are Should and only built if time remains; the predictive model FR-077 is built in G5 with honest "not better than baseline" output. | Product centre of gravity. | MVP reductions per TRD 15.1 |

## Repository layout (created in G1)

```
zerotrace/
  README.md  Makefile  .gitignore
  backend/
    pyproject.toml  requirements.txt  pytest.ini
    src/zerotrace/
      __init__.py  config.py  db.py  models.py  audit.py  auth.py  rbac.py  errors.py
      ingestion/   (mapping.py, normalise.py, importer.py, dq.py, entity_resolution.py)
      nlp/         (taxonomy.py, rules.py, classifier.py, embeddings.py, vector_index.py, extract_ids.py, pipeline.py)
      correlation/ (scorer.py, incidents.py, novelty.py, recurrence.py, reconcile.py)
      trace/       (genealogy.py, batch_candidates.py, serials.py, scope.py, exports.py)
      risk/        (scoring.py, config.py)
      investigation/ (check_library.py, plan.py, hypotheses.py, tasks.py, capa.py, learning.py)
      resolution/  (policy.py, remedies.py, drafts.py, sla.py, llm_gateway.py)
      analytics/   (pareto.py, trends.py, chronic.py, kpis.py, checklist.py, predictive.py)
      notifications/ (alerts.py, mailbox.py)
      api/         (main.py, deps.py, routers/*.py)
      synth/       (generator.py, scenarios.py, loader.py, expected/*.json)
      cli.py
    config/  (correlation.yaml risk.yaml policy.yaml taxonomy.yaml rules.yaml check_library.yaml templates/*.txt)
    tests/   (unit/, integration/, acceptance/ with test_at_s1.py, test_at_s2.py)
  frontend/  (Vite React TS app; src/pages, src/components, src/api)
  data/      (generated, git-ignored: zerotrace.db, synthetic CSVs, outbox/)
  docs/      (ENVIRONMENT.md, DEVIATIONS.md, FR_COVERAGE.md, screenshots/, reviews/)
```

Global commands (defined in Makefile in item 1.1): `make setup`, `make test` (= `cd backend && .venv/bin/pytest -q`), `make seed` (= `zerotrace-cli seed --scenario all`), `make api` (uvicorn on :8000), `make web` (vite on :5173), `make accept` (acceptance tests only).

Hard gates (enforced by tests in every group):
- H1 No auto-confirmation of batch links; ambiguous candidates are returned ranked, never selected.
- H2 Humans approve money, quarantine (containment) and safety decisions; no outbound write/send path exists without a recorded approver.
- H3 No fabricated evidence: evidence needs `source_ref`; a hypothesis cannot reach Verified without a QM and >=1 high-weight, source-referenced, independent evidence item; hypotheses and verified findings are stored in separate objects/states and shown separately.
- H4 Every complaint-batch link stores method, score, alternatives, source record references.
- H5 Missing data stays NULL; missing data never lowers risk.

---

# G1: M1 Foundations + M2 Synthetic data

FRs: FR-100, FR-101, FR-102, FR-006 (date/ID normalisation used by generator checks), NFR-009, 011, 014 (plumbing), 018, 019, 020. Gate file: `.agents/tasks/g1-verdict.json`.

- [ ] 1.1 Scaffold backend and tooling.
      Create `backend/` package layout above, `pyproject.toml`, `requirements.txt` (fastapi, uvicorn, pydantic>=2, sqlalchemy>=2, pyyaml, numpy, scipy, scikit-learn, statsmodels, argon2-cffi, python-multipart, httpx, pytest, pytest-cov, ruff, rapidfuzz, openpyxl), `Makefile`, `README.md` (setup/run/demo), `.gitignore` additions (`data/`, `.venv`, `node_modules`). Create venv with `/opt/homebrew/bin/python3.12 -m venv backend/.venv`. If a package has no wheel, drop it and record in DEVIATIONS.md.
      Files: `backend/pyproject.toml`, `backend/requirements.txt`, `Makefile`, `README.md`, `backend/pytest.ini`, `backend/src/zerotrace/__init__.py`, `config.py` (paths, env, `ZT_DB_URL` default `sqlite:///data/zerotrace.db`).
      Verify: `make setup && make test` runs (0 tests collected is OK) and `ruff check backend` passes.

- [ ] 1.2 Database schema (depends 1.1). SQLAlchemy 2 models for every entity in TRD 5.1: customer, product, line, supplier, material_lot, production_run, run_material, batch, serial_range, delivery, delivery_line, quality_test (with `kind`), complaint (raw_text immutable, `reported_batch_text`, `reported_serial_text`, `safety_flag`, `dq_score`, embedding BLOB + `embedding_model_version`), complaint_batch_link (status confirmed|candidate|rejected, method, score, alternatives JSON, decided_by, decided_at), complaint_label, incident, incident_complaint (link_score, explanation JSON), incident_scope (entity_type, entity_id, impact_status, basis), hypothesis, evidence, evidence_link, check_template, check_task, capa, resolution, approval, draft, alert, checklist, checklist_item, import_job, import_reject, mapping_profile, config_version, user, session, audit_event, schema_version. Provenance columns (`source_system, source_id, import_job_id, created_at, updated_at`) on all. Unique (product_id, batch_code), unique (source_system, source_id) on complaint. `db.py` enables `PRAGMA foreign_keys=ON`, WAL.
      Files: `backend/src/zerotrace/db.py`, `models.py`, `tests/unit/test_schema.py`.
      Verify: `make test` - schema creates on empty SQLite, FK violation raises, duplicate (product,batch_code) raises.

- [ ] 1.3 Audit log, auth, RBAC (depends 1.2). `audit.py`: `record(session, actor, action, entity, before, after)` with hash chain, `verify_chain()`, SQLite triggers blocking UPDATE/DELETE on `audit_event`. `auth.py`: user create, Argon2 hash, login -> session token, 30 min idle expiry. `rbac.py`: six roles (QM, QI, PS, CSA, EXEC, DA), a permission table `PERMISSIONS[role] -> set[str]` from TRD 1.5/13.1, `require(permission)` FastAPI dependency (deny by default), `assert_all_routes_have_permission(app)` helper for NFR-009. Seed users per role via `cli.py seed-users`.
      Files: `audit.py`, `auth.py`, `rbac.py`, `errors.py` (error contract `{error:{code,message,details,request_id}}`), `cli.py`, `tests/unit/test_audit.py`, `test_auth.py`, `test_rbac.py`.
      Verify: `make test` - chain verifies; tampering a row via raw SQL is blocked by trigger; wrong password rejected; expired session rejected; per-role negative permission tests pass.

- [ ] 1.4 Config loaders and versioning (depends 1.2). `config.py` loads YAML from `backend/config/` and stores a `config_version` row (name, version, content hash, created_by, reason) so stored scores can cite the version. Create seed files: `risk.yaml` (weights, scales, E_ref=50000, bands, U weights, per TRD 10), `correlation.yaml` (term weights, threshold for incident vs watch, time-decay half-life, min component size), `policy.yaml` (tiers, caps, SLAs, rules R-001..R-060), `taxonomy.yaml` (nine categories + Unclassified/Novel, >=5 example phrases each, severity class mapping), `rules.yaml` (keyword rules, safety keywords biased to false positives).
      Files: `backend/config/*.yaml`, `config.py`, `tests/unit/test_config.py`.
      Verify: `make test` - invalid YAML refuses to load and keeps last valid version; version rows created.

- [ ] 1.5 Synthetic background generator (depends 1.2, 1.4). Seeded (`--seed 42`) generator per TRD 14.1: 19 years, 24,000 complaints (seasonality, slow decline, 3 injected chronic problems), 40 products in 6 families (X, Y, Z named), 300 customers, 4 lines, 12 suppliers, ~90 lots/yr, ~6,000 batches, ~80,000 delivery lines, category mix per spec, >=15 phrasings/category with typos and 5% noisy text, 30% missing batch, root cause 40%, corrective action 30%, effectiveness 10%, 8% label noise. Writes CSV files to `data/synthetic/` (complaints, batches, deliveries, delivery_lines, runs, lots, run_materials, suppliers, quality_tests, corrective_actions, units_shipped) and `data/synthetic/ground_truth.json` (true batch for blank-batch complaints, true labels). Make volume configurable (`--complaints 24000`; tests use 1,500).
      Files: `backend/src/zerotrace/synth/generator.py`, `cli.py` (`generate`), `tests/unit/test_generator.py`.
      Verify: `make test`; `zerotrace-cli generate --seed 42` produces the files in under 2 minutes; test asserts determinism (same seed => same file hash) and the stated missing-data rates within +-2%.

- [ ] 1.6 Scenario 1 and 2 generators plus expected results (depends 1.5). `scenarios.py` builds exactly the TRD 14.2 and 14.3 data: supplier S-07, lot L-7701, runs R-L1-0912 and R-L2-0455, batches B401/B402/B205/B206, complaints C-S1-1..5 with relative timestamps, customer D deliveries (B402 at D-10 days, B380 at D-45), negative controls (Product Z cloudy, packaging damage on Product X two weeks earlier, 30 background complaints), supplier change notice in a separate file; scenario 2: B310, run R-L3-1207, serials Z-004000..004999, torque log window 14:02-14:41 mapped to 4410-4730, complaints C-S2-1..4 and C-S2-N, 12 extra customers with serial ranges in the suspect window. Expected-results JSON for AT-S1-01..12 and AT-S2-01..07 in `synth/expected/`. Scenario complaints are delivered as an ordered replay list (not preloaded as complaints) so the demo and tests can feed them one at a time; their related reference data (batches, deliveries, lots, tests) is preloaded.
      Files: `synth/scenarios.py`, `synth/expected/s1.json`, `s2.json`, `tests/unit/test_scenarios.py`.
      Verify: `make test` - scenario data matches the spec (batch/lot/delivery relationships, 12 extra customers, torque log window).

- [ ] 1.7 Loader: FR-102 (depends 1.6; uses a minimal direct-DB loader now, the full importer arrives in G2). `loader.py` + `cli.py seed --scenario {background,s1,s2,all} [--reset]` loads reference data into an empty DB and writes the expected-results file path. `seed` is idempotent with `--reset`.
      Files: `synth/loader.py`, `cli.py`, `tests/integration/test_loader.py`.
      Verify: `make test`; `zerotrace-cli seed --scenario all --reset` completes; row counts printed match generator output; running twice without `--reset` is refused or idempotent with clear message.

**G1 acceptance checks:** `make test` green with coverage on `audit.py`, `rbac.py`, `risk/` stub not required; `zerotrace-cli seed --scenario all --reset` works from a clean clone after `make setup`; audit chain verification passes; commit per item.
**G1 test commands:** `make test`; `cd backend && .venv/bin/pytest tests/unit -q`; `ruff check backend`.

---

# G2: M3 Ingestion/classification + M4 Correlation/traceability

FRs: FR-001..008, 010..015 (FR-015 only if time), 020..024, 026 (reconciliation, simple), 027, 030..037, NFR-018/019. Gate file: `.agents/tasks/g2-verdict.json`.
**Scope change after the G2 review (see `docs/FR_COVERAGE.md`):** FR-023, FR-027, FR-001 (SQL source) and FR-003 (unresolved-link records) are now built in G2. The following were not built and are listed as *proposed* deferrals that need user approval before they count: FR-015 (to G5), FR-026 (to G4), FR-034 log-based widening (to G3). FR-004 HTTP/web form stays in G4, FR-036 in G3, FR-025 in G5 as already planned. Status, owner and gate for every FR are in `docs/FR_COVERAGE.md`.

- [ ] 2.1 Ingestion pipeline (depends G1). Mapping profiles (save/reuse, required-field block), CSV (and XLSX via openpyxl) import in chunks with a transaction per chunk, rejects table with reason, reconcile counts (read = loaded + rejected), idempotency on (source_system, source_id) with diff + audit on re-import (FR-008), unresolved FK link records for related files (FR-003), normalisation of dates (DD/MM/YYYY, MM/DD/YYYY by profile, ISO, Excel serial; unparseable flagged not defaulted), batch code normalisation (case, separators, leading zeros, always qualified by product), customer/product alias resolution with rapidfuzz 0.92/0.98 thresholds and reversible alias table, DQ score per TRD 5.6, source lineage (import_job_id, source row number), raw text stored unmodified.
      Files: `ingestion/*.py`, `api` wiring comes in G4; CLI `zerotrace-cli import --file --profile`, `tests/unit/test_normalise.py`, `test_importer.py`, `test_dq.py`.
      Verify: `make test`; importing the 24,000-row synthetic CSV finishes under 5 minutes with read=loaded+rejected; nulls injected for batch stay NULL (NFR-019 test); formula test for DQ with fixed inputs.

- [ ] 2.2 Classification pipeline (depends 2.1). `taxonomy.py` (versioned two-level), `rules.py` (keyword rules incl. safety), `classifier.py` (one-vs-rest calibrated logistic regression on TF-IDF, multi-label with primary label and per-label confidence, class weights), review queue for confidence < 0.55 or Unclassified/Novel, corrections stored as labelled data with reviewer/time (FR-012, FR-104), identifier extractor proposing unconfirmed candidates only (FR-013), time-split train/validate/test helper (years 1-15 / 16-17 / 18-19 proportions). Model artefact saved to `data/models/` with version, training window, metrics.
      Files: `nlp/taxonomy.py`, `rules.py`, `classifier.py`, `extract_ids.py`, `pipeline.py`, `cli.py train-classifier`, `tests/unit/test_classifier.py`, `test_rules.py`, `test_extract_ids.py`.
      Verify: `zerotrace-cli train-classifier` prints per-class precision/recall/F1 with support and macro-F1 >= 0.85 on synthetic time-split test; unit test that "batch B-402" yields an unconfirmed candidate and never writes a confirmed link; safety keywords set `safety_flag`.

- [ ] 2.3 Embeddings and similarity (depends 2.1). `EmbeddingProvider` (TF-IDF+SVD default, optional bge), `VectorIndex` (numpy cosine, top-k with score and shared attributes), embed on insert with model version stored, novelty signal (distance to k nearest historical neighbours vs a calibrated percentile; stores neighbours + distances) per FR-024.
      Files: `nlp/embeddings.py`, `vector_index.py`, `correlation/novelty.py`, `tests/unit/test_embeddings.py`, `test_novelty.py`.
      Verify: `make test`; top-10 similar on 24,000 records under 500 ms (benchmark test marked `slow`, run with `pytest -m slow`); scenario-1 style text ("translucent particles after mixing") scores as novel vs history while a background-style text does not.

- [ ] 2.4 Traceability service (depends 2.1, G1 schema). `genealogy.py`: backward (complaint -> batch -> run -> line/equipment/shift -> material lots -> suppliers, tests) and forward (lot/run/batch -> downstream batches -> deliveries -> customers) via recursive CTEs, each result row carrying its basis (source record refs) and impact status. `scope.py`: builds `incident_scope` with confirmed (batch confirmed by complaint link), potential, unverified; potential never in confirmed totals (FR-032). `batch_candidates.py` (TRD 5.4): candidate deliveries to the complaining customer for the product within 180 days, score by recency, quantity plausibility, customer's other confirmed complaints, overlap with the incident batch set; return up to 5 with evidence; `confirm_batch_link()` is the only function that can write status confirmed and requires role in {QI, QM, CSA}, audits, stores reason (FR-033, H1). `serials.py`: suspect serial range from complaints (min/max), widening to potential when a quality-test window is attached as evidence, out-of-range units marked unverified (FR-034). `exports.py`: affected customer/delivery CSV with role-filtered columns (FR-035). Gap list and suggested data requests (FR-037). Containment recommendation as an approval task, no outbound write capability (FR-036).
      Files: `trace/*.py`, `tests/unit/test_genealogy.py`, `test_batch_candidates.py`, `test_serials.py`, `test_scope.py`.
      Verify: `make test` - forward trace from L-7701 returns exactly B401, B402, B205, B206 and customers A, B, C, E, and D via B402 (AT-S1-05); candidates for C-S1-4 rank B402 then B380; any attempt to confirm via an automated path raises (AT-S1-06); trace query p95 < 2 s on the background data.

- [ ] 2.5 Correlation engine and incidents (depends 2.3, 2.4). `scorer.py`: pairwise additive score from `correlation.yaml` terms (shared batch, shared material lot, shared supplier, shared line/run, time proximity decay, text cosine, same category, same product family), each term logged with raw value and weight in the `explanation` JSON (FR-021). Shared-upstream terms are obtained through the traceability service, so complaints on different products link via lot L-7701. `incidents.py`: on each new complaint find related complaints/open incidents, attach if score >= incident threshold else create a watch link; candidate incident creation by connected components with a minimum size of 2; merge, split (a manually split pair is not re-merged without a new evidence trigger), remove, all audited with reason (FR-022/023); complaint with blank batch may join as "pending batch confirmation" using candidate-batch overlap, never confirming a batch. `recurrence.py` (FR-027) flags possible recurrence against closed incidents and links the CAPA. `reconcile.py` (FR-026) re-evaluates open incidents, reports changes, never overrides manual decisions. Pipeline order in `nlp/pipeline.py::process_complaint`: validate -> store -> classify -> embed -> novelty -> candidate batches -> correlate -> trace scope -> (risk, alerts hooks added in G3/G4).
      Files: `correlation/*.py`, `nlp/pipeline.py`, `tests/unit/test_scorer.py`, `test_incidents.py`, `tests/integration/test_pipeline.py`.
      Verify: `make test`; replaying scenario 1 gives AT-S1-01..06 outcomes (novel flag, incident by 2nd/3rd complaint with all of C-S1-1..5 by the 5th, explanation cites L-7701/S-07 with weights, none of the 3 negative controls in the incident, Product Z may be a watch link only, no silent batch choice); replaying scenario 2 gives AT-S2-01 and AT-S2-05; loading both scenarios gives two incidents with no shared members (AT-S2-07); per-complaint latency p95 < 5 s.

**G2 acceptance checks:** `make test` green; `pytest tests/acceptance/test_at_s1.py -k "01 or 02 or 03 or 04 or 05 or 06"` and `test_at_s2.py -k "01 or 05 or 07"` pass; macro-F1 report saved to `docs/reviews/classifier_report.md`; ingestion reconciliation test passes; H1 negative test passes.
**G2 test commands:** `make test`; `cd backend && .venv/bin/pytest tests/acceptance -q`; `zerotrace-cli train-classifier`.

---

# G3: M5 Investigation check engine/risk + M6 Customer resolution

FRs: FR-040..048, FR-049 (template-only, optional), FR-050..058, FR-060, 062 (warn on failed prior action), FR-080..082, FR-056 (bulk proposals). Gate file: `.agents/tasks/g3-verdict.json`.

- [ ] 3.1 Risk scoring and uncertainty (depends G2). `risk/scoring.py`: Risk = 100*(wS*S + wE*E + wR*Rc + wT*T + wA*A) per TRD 10.1 with `risk.yaml`; E uses confirmed + 0.5*potential + 0.25*unverified units and `ln` normalisation; Rc = 1-exp(-n/3); T from CUSUM/h or 0 with no baseline; A = mean incident link score; bands; safety override forces Critical with reason. U per 10.2 shown separately with the gap list; queue sort key Risk + 10*U; stored score records `config_version`. Hook into `process_complaint`.
      Files: `risk/scoring.py`, `risk/config.py`, `tests/unit/test_risk.py`.
      Verify: `make test` - the worked example (S=.85,E=.55,Rc=.40,T=.30,A=.70 -> 60.25, High; U=0.6 -> sort 66.25) matches to 2 decimals; a missing batch never lowers Risk (H5); two incidents with equal risk and different gaps show different U; changing weights does not alter stored scores; AT-S1-12 holds.

- [ ] 3.2 Investigation check engine (depends 3.1, G2 scope). `check_library.py` loads `check_library.yaml` (~60 checks across the 8 domains plus cross-cutting; fields per 8.2; applicability as small declarative expressions evaluated by a safe evaluator, no `eval`); `plan.py` implements TRD 8.3: select -> priority = 0.4*symptom + 0.25*scope_proximity + 0.2*historical_yield + 0.15*low_effort, domain tie-break, broad-sweep prepend for novel incidents, "why proposed" sentence from the selecting rule, data-gap tasks, failure handling per 8.7 (no template match, rule error, concurrency 409). `tasks.py` assignments with owner role, due date, notifications, completion requires result or "not available" with reason. `hypotheses.py`: Hypothesis/Evidence/EvidenceLink with weights, evidence score (supports minus contradicts plus historical prior, terms visible), states Proposed/Under test/Supported/Refuted/Verified; **Verified only by QM and only with >=1 high-weight, source-referenced, independent supporting evidence and no unresolved high-weight contradiction**; evidence without `source_ref` cannot be verified (H3). Discriminating-check re-ordering after evidence (FR-045). Similar closed incidents retrieval (FR-046). Root-cause verification workflow blocks closure without verified evidence + QM approval (FR-047). Incident state machine per TRD 6.3 with role guards.
      Files: `investigation/*.py`, `config/check_library.yaml`, `tests/unit/test_plan.py`, `test_hypotheses.py`, `test_state_machine.py`.
      Verify: `make test` - AT-S1-07 (supplier change-control and material lot checks within first 5, reasons cite the shared upstream entity, equipment and packaging present as competing hypotheses), AT-S1-08 (Verified impossible before evidence + QM; negative test for a non-QM actor), AT-S2-03 (top 3 = capper torque/parameter logs, Line 3 changeover/maintenance, closure lot check; supplier check ranked lower than in S1), same input => identical plan (NFR-015).

- [ ] 3.3 Containment, CAPA and learning (depends 3.2). Containment recommendation (batches B401, B402, B205, B206, lot L-7701) as a QM approval task only (AT-S1-09). `capa.py` with required fields, effectiveness review date, warning when a similar action was previously ineffective (FR-060/062). `learning.py`: on closure with verified cause, propose new check template to a QM approval queue (AT-S1-11), nothing enters the library without approval; update historical yield for approved matches; the post-approval similar-incident search retrieves the incident for "grit in the drink mix" in top 3.
      Files: `investigation/capa.py`, `learning.py`, `trace/scope.py` (containment), `tests/unit/test_capa.py`, `test_learning.py`.
      Verify: `make test` - AT-S1-09, AT-S1-11 pass; no code path writes to an external system (test greps the integration package surface and asserts no outbound client class exists).

- [ ] 3.4 Customer resolution (depends 3.1, G2 scope). `policy.py` declarative YAML evaluator (rules R-001..R-060, first-match plus flag rules, cites rule ID + policy version + inputs, invalid policy file refused with last valid kept, no match => Tier 0 + manual review task). `remedies.py`: proposal creation, tier caps, flags (repeat claimant, value mismatch; never reject), approval tiers with authority check (CSA tier 0-1, CS lead/QM tier 2, QM + commercial tier 3) returning 403 on insufficient role, state machine Proposed -> Approved -> Offered -> Accepted -> Fulfilled -> Closed / Declined, interim remedy allowed while incident Investigating (FR-055), bulk proposals for all customers in confirmed/potential scope each individually approvable (FR-056), proactive outreach for in-scope customers without a complaint (R-040), safety rule R-001: urgent QM task created, drafts blocked, remedy approval blocked until QM acknowledges (FR-053). `sla.py`: acknowledgement clock 4 business hours (safety 1 h), 75% alert, breach alert. `drafts.py` + `llm_gateway.py`: template library (acknowledgement, interim update with next-update date, remedy offer, closure, delay apology), facts filled from verified fields only, wording never asserts a cause for potential/unverified impact, `TemplateDrafter` default, fact-lock validator for any LLM output, no send path without recorded approver; `approve_send` writes .eml to `data/outbox/` via the file mailbox. Closure rule: incident cannot close until all resolutions are Closed or waived by an authorised person with reason.
      Files: `resolution/*.py`, `notifications/mailbox.py`, `config/policy.yaml`, `config/templates/*.txt`, `tests/unit/test_policy.py`, `test_remedies.py`, `test_sla.py`, `test_drafts.py`.
      Verify: `make test` - one test per policy rule gives the expected tier; CSA approving tier 2 fails with 403 and writes no state change; AT-S1-10 (tier 1 proposals for customers A-E, wording does not assert a cause, nothing sent without approval, interim update draft, SLA clock visible); AT-S2-04 (12 proactive drafts, none sent); a complaint with "injury" opens an urgent task and blocks approval; an LLM stub that alters a number is rejected by the validator and the template output is used.

**G3 acceptance checks:** `make test` green; `pytest tests/acceptance -k "S1 and (07 or 08 or 09 or 10 or 11 or 12)"` and `-k "S2 and (03 or 04)"` pass; coverage >= 80% on `risk/`, `resolution/policy.py`, `investigation/hypotheses.py`, `investigation/plan.py` (`pytest --cov=zerotrace.risk --cov=zerotrace.resolution --cov=zerotrace.investigation --cov-fail-under=80`); H2 and H3 negative tests present and passing.
**G3 test commands:** `make test`; `make accept`; coverage command above.

---

# G4: M7 API + React dashboard + end-to-end acceptance + screenshots

FRs: FR-004, FR-090..094, FR-096, FR-100 (API level), FR-103, NFR-002, NFR-009, NFR-014, NFR-025 (JSON dossier). Gate file: `.agents/tasks/g4-verdict.json`.

- [ ] 4.1 REST API `/api/v1` (depends G1-G3). FastAPI app with routers for auth, imports/mapping-profiles, complaints (POST idempotent, similar, batch-candidates, batch-decision, labels), review-queue, incidents (list ranked by Risk + 10*U, detail, merge, split, transition, scope, explanation, dossier JSON), trace, investigation (hypotheses, evidence, check-plan, tasks, templates, template-proposals), resolutions + drafts (propose, approve, transition, approve-send), capas, analytics (stubs wired to G5 later), kpis, risk-config and policy (QM only, versioned), alerts (GET, preferences), models, audit, health. Error contract from 1.3, pagination default 50/max 200, request ID middleware, structured JSON logs, every route registered in the permission table (route-permission test), EXEC responses strip customer-identifying fields (FR-096). `POST /complaints` runs `process_complaint` and returns ID, p95 < 1 s target for the insert path. Alerts created for: new candidate incident, risk band change, new evidence, SLA breach, overdue task (FR-093).
      Files: `api/main.py`, `api/deps.py`, `api/routers/*.py`, `notifications/alerts.py`, `tests/integration/test_api_*.py`.
      Verify: `make test`; automated route-permission test passes (no route without a permission); per-role negative tests; EXEC cannot retrieve names/contacts; duplicate POST with same source id returns the same complaint; `make api` then `curl localhost:8000/api/v1/health` returns ok.

- [ ] 4.2 KPI and quality-overview endpoints for the demo (depends 4.1). `analytics/kpis.py` implements K1 (not normalisable when units missing, never zero), K3, K6 (MTTD), K7, K8, K9, K10, K11, K12, K14, K17, K19 with formula, period, numerator, denominator in the response (FR-094). `/analytics/pareto`, `/analytics/trends` (basic versions; full Pillar E in G5) so the overview page has data.
      Files: `analytics/kpis.py`, `analytics/pareto.py`, `analytics/trends.py`, `tests/unit/test_kpis.py`.
      Verify: `make test` - Pareto totals reconcile to DB complaint count (FR-070); K1 returns "not normalisable" with missing denominator; dashboard endpoint p95 < 3 s on 24,000 complaints (slow test).

- [ ] 4.3 React front end (depends 4.1). `npm create vite@latest frontend -- --template react-ts`, add recharts, react-router-dom. Pages: Login; Incident command centre (ranked by sort key, shows Risk and U in separate fields, status, scope counts, age, SLA state, alert bell with 5 s polling); Incident detail with tabs: Overview/Explanation (link weights), Scope (confirmed/potential/unverified labels, batch-candidate ranking, "confirm batch" for QI/QM/CSA with reason), Investigation workspace (check plan with "why proposed", tasks, hypotheses and evidence kept in visually separate lists, "Verified" button only for QM), Customer resolution (proposals, flags, approve with tier authority, drafts with approve-and-send, SLA clock), Containment approval; Quality overview (Pareto with 80% line, trend, chronic list, data-quality coverage, KPI panel); Review queue; Admin (check library, policy, risk config read views). Typed API client in `src/api`. Role switcher via login of seeded users. Keyboard-accessible forms, sufficient contrast.
      Files: `frontend/` (package.json, vite.config.ts proxy `/api` -> :8000, `src/pages/*`, `src/components/*`, `src/api/*`).
      Verify: `cd frontend && npm install && npm run build` succeeds with zero TypeScript errors; `npm run lint` if configured; `npm test` (vitest) for at least the risk/uncertainty display and the "verified button hidden for non-QM" component tests.

- [ ] 4.4 Demo replay and end-to-end acceptance (depends 4.1, 4.3). `zerotrace-cli demo-replay --scenario s1|s2 [--speed]` posts scenario complaints through the real API in order; `tests/acceptance/test_at_s1.py` and `test_at_s2.py` implement every AT-S1-01..12 and AT-S2-01..07 against the API (TestClient) with one test per ID, using `synth/expected/*.json`. Add `tests/acceptance/test_demo_script.py` which runs the 10-minute demo steps programmatically (overview, replay S1, confirm D's batch as QI, add change-notice + lab evidence, QM verifies, approve tier 1 remedies, replay S2, generate checklist stub if G5 not yet done is skipped with an explicit marker). One command `make demo` resets, seeds, trains classifier, starts API and web.
      Files: `cli.py`, `tests/acceptance/*.py`, `Makefile`.
      Verify: `make accept` - all AT-S1-01..12 and AT-S2-01..05, 07 pass (AT-S2-06 deferred to G5); `make demo` starts from a clean checkout in under 10 minutes.

- [ ] 4.5 Screenshots (depends 4.3, 4.4). Run `make demo`, then capture PNGs of: command centre with scenario-1 incident, incident explanation, scope with unverified batch, investigation workspace with separate hypotheses/evidence, customer resolution with SLA, quality overview with Pareto, using Playwright (`npm i -D playwright`, `npx playwright install chromium`) via `frontend/scripts/screenshots.mjs`; if the browser cannot be installed, document in DEVIATIONS.md and capture API JSON samples to `docs/screenshots/` instead. Save to `docs/screenshots/`.
      Files: `frontend/scripts/screenshots.mjs`, `docs/screenshots/*.png`.
      Verify: `node frontend/scripts/screenshots.mjs` exits 0 and at least 6 non-empty PNGs exist (check by opening one with the read tool).

**G4 acceptance checks:** `make test` green; `make accept` green for S1 and S2 (except AT-S2-06); `npm run build` green; route-permission test green; screenshots present; API p95 for list/detail under 500 ms on seeded data (slow test).
**G4 test commands:** `make test`; `make accept`; `cd frontend && npm run build && npm test`; `pytest -m slow`.

---

# G5: M8 Secondary features + final documentation

FRs: FR-070 (final), 071, 072, 075, 076, 077, 078, 061 (basic), 074, 025 (CUSUM rate anomaly, basic), 073 (only if time; otherwise deferred), FR-095 (deferred). Gate file: `.agents/tasks/g5-verdict.json`.

- [ ] 5.1 Historical analytics (depends G4). Finalise `pareto.py` (by category, product, customer, line, supplier, period filters, cumulative %, 80% line, primary-label vs all-label views), `trends.py` (raw and normalised, "not normalisable" when units missing), `chronic.py` (rule >= 3 complaints in 12 months across >= 2 distinct batches, configurable, with age of problem), high-risk ranking at product/line/supplier using TRD 10.3 with low-support marking (<3 complaints), CAPA effectiveness from history (FR-075), rate-anomaly CUSUM normalised by units shipped feeding T in risk (FR-025), recommendations from check library + verified CAPAs with a verified-vs-hypothesised label (FR-078). Chart/pages added to the Quality overview.
      Files: `analytics/*.py`, `api/routers/analytics.py`, `frontend/src/pages/Overview*.tsx`, `tests/unit/test_analytics.py`.
      Verify: `make test`; Pareto sums reconcile; chronic list contains the 3 injected chronic problems from the generator; CUSUM fires within 7 days on an injected 3x rise and gives < 1 false signal per 100 product-category-weeks on stable synthetic data (test).

- [ ] 5.2 Recurring-risk checklist generator (depends 5.1, G3 closed incidents). `checklist.py` per D11: per line/product rank failure modes by (recent complaint count, chronicity, severity, verified-cause confirmation), pull matching library checks, cite source incidents, status draft -> QM publish; PS marks items done with notes. API `/checklists`, `/checklists/generate`, `/checklists/{id}/publish`; a simple checklist page in the UI.
      Files: `analytics/checklist.py`, `api/routers/checklists.py`, `frontend/src/pages/Checklists.tsx`, `tests/unit/test_checklist.py`.
      Verify: `make test`; AT-S2-06 passes (after scenario 2 closure, Line 3 checklist includes "capper head torque verification after changeover" citing the incident; PS can mark done; only QM can publish); K18 computed.

- [ ] 5.3 Simple predictive model with time-based holdout (depends 5.1). `predictive.py`: monthly product-category complaint probability and likely category via logistic/Poisson regression (scikit-learn or statsmodels) on lags, seasonality and rate; uncertainty interval by bootstrap or Poisson interval; seasonal-naive baseline; time-split (train earliest ~75%, validate next, test latest) and report per-class metrics plus margin over baseline per TRD 11.4; if not better than baseline, the API/UI says "not better than baseline" (no spin). Never used to suppress incident alerts. Model entry in the model registry (FR-103).
      Files: `analytics/predictive.py`, `api/routers/analytics.py` (`/analytics/predictions`), `frontend` prediction panel on Quality overview, `docs/reviews/predictive_report.md`, `tests/unit/test_predictive.py`.
      Verify: `make test`; test asserts time-based split has no leakage (all test dates after all train dates); `zerotrace-cli eval-predictive` writes metrics next to baseline; the label on UI/API reflects the real comparison.

- [ ] 5.4 FR coverage and deviations finalisation (depends 5.1-5.3). Write `docs/FR_COVERAGE.md`: a table with one row for every FR-001..FR-104 and NFR touched, columns Status (Done / Partial / Deferred / Won't), Priority, module path, test path(s), notes. Must-FR not done or reduced must be explained. Write `docs/DEVIATIONS.md` with every item from section 0 plus any added during build: SQLite vs PostgreSQL/pgvector, no Docker compose, Python 3.12, TF-IDF embeddings vs bge, no procrastinate/Alembic, polling vs SSE, file mailbox vs SMTP, classifier details, deferred FR-073/FR-095/Cytoscape/SQL connector/OIDC, and each place the owner's order (time-to-demo > explainability > simplicity > cost > model sophistication) overrode the TRD scoring. Update `README.md` with run, test and demo instructions and known limits (synthetic results are not real-world accuracy, R17).
      Files: `docs/FR_COVERAGE.md`, `docs/DEVIATIONS.md`, `README.md`.
      Verify: a test `tests/unit/test_docs_coverage.py` parses FR_COVERAGE.md and asserts every FR ID in the TRD section 3 tables appears exactly once; run `make test`.

- [ ] 5.5 Final full verification (depends 5.4). Clean rebuild: delete `data/`, `make setup`, `make seed`, train classifier, `make test`, `make accept` (now all AT-S1-01..12 and AT-S2-01..07), `pytest -m slow`, `cd frontend && npm run build`, regenerate screenshots including checklist and predictive panels. Fix any failures. Commit.
      Files: whichever fail; `docs/screenshots/*`.
      Verify: all commands above exit 0; `git status` clean on the branch; no push.

**G5 acceptance checks:** all AT-S1/AT-S2 pass; FR_COVERAGE.md complete and test-checked; DEVIATIONS.md lists every substitution; predictive output honest vs baseline; hard-gate tests (H1-H5) still green.
**G5 test commands:** `make test`; `make accept`; `pytest -m slow`; `cd frontend && npm run build`.

---

## Conventions for the implementer
- Commit after each item on the working branch with Conventional Commit messages; never push.
- Keep files small; follow the module layout above; type hints and `ruff` clean.
- Tests live beside each item; no item is complete without its verify command passing.
- Do not re-litigate stack picks; if a package will not install, use the stated fallback and add a DEVIATIONS.md line.
- Reviewers for each group write `.agents/tasks/g<N>-verdict.json` as `{"verdict":"APPROVED"|"CHANGES_REQUESTED","findings":[...],"reviewDoc":"path"}` (existing loop contract; unchanged).
