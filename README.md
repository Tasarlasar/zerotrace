# ZeroTrace

Complaint-to-batch traceability, guided investigation and customer resolution for ABT-CPD.
Specification: `ZeroTrace_TRD.md` (one level above this folder). Plan: `.agents/tasks/plan.md`.

**Status: M1 to M8 built as a prototype on synthetic data.** Ingestion and classification, incident
correlation and traceability, investigation check engine, risk, customer resolution, REST API, React UI,
KPIs, Pareto/trend/chronic analytics, a recurring-risk checklist generator and an advisory predictive model.
What is covered, partial or deferred per requirement is in `docs/FR_COVERAGE.md`; departures from the TRD are
in `docs/DEVIATIONS.md`; what was run is in `docs/VERIFICATION_G1.md` to `docs/VERIFICATION_G5.md`.
Results on synthetic data show that the mechanics work. They are not evidence of real-world accuracy.

## Hard gates built into the foundation

| Gate | Where it is enforced now |
|---|---|
| Human approves money, quarantine, safety | RBAC matrix in `rbac.py` (TRD 13.1), no self-approval, approval tasks. The only "send" writes an `.eml` file after a recorded approver; no outbound client exists (tested). |
| Hypotheses stay separate from verified findings | Separate `hypothesis`/`evidence` tables. DB `CHECK`: state `verified` needs `verified_by` and `verified_at`; evidence needs a non-empty `source_ref`. |
| Every complaint-to-batch link is traceable | `complaint_batch_link` stores method, score, alternatives, evidence references, decider. |
| Ambiguous matches are never silently chosen | DB `CHECK`: status `confirmed` needs `decided_by` and `decided_at`. The loader creates **no** links. |
| Missing data stays NULL | Blank source fields load as NULL. No imputation, no scoring at load time. |

## Requirements

- Python 3.12 (`/opt/homebrew/bin/python3.12` on this Mac; override with `make setup PY=python3.12`)
- SQLite 3 (bundled with Python). Node 20+ and npm are needed for the web UI (`make web-setup`).
- Docker is **not** required (see "Docker" below).

## Run without Docker (supported and tested path)

```bash
cd zerotrace
make setup        # creates backend/.venv, installs requirements, installs the package
make test         # runs the test suite (about 2 minutes; slow benchmarks are excluded)
make lint         # ruff
make generate     # writes the deterministic dataset to data/synthetic/ (seed 42)
make seed         # builds data/zerotrace.db and loads the dataset (drops and rebuilds)
```

Equivalent direct commands:

```bash
backend/.venv/bin/zerotrace-cli generate --seed 42            # full volume: 24,000 complaints
backend/.venv/bin/zerotrace-cli generate --small              # 1,500 complaints for quick runs
backend/.venv/bin/zerotrace-cli seed --scenario all --reset   # background + scenario 1 + scenario 2
backend/.venv/bin/zerotrace-cli seed --scenario background    # or s1 / s2, one at a time
backend/.venv/bin/zerotrace-cli seed-users                    # one demo user per role (demo password only)
backend/.venv/bin/zerotrace-cli verify-audit                  # check the audit hash chain
```

`seed` without `--reset` refuses to load a scenario that is already loaded.

Environment variables: `ZT_DB_URL` (default `sqlite:///data/zerotrace.db`), `ZT_DATA_DIR`, `ZT_CONFIG_DIR`.

Slow benchmarks and the held-out correlation check: `cd backend && .venv/bin/pytest -m slow` (they use
`data/zerotrace.db` for the latency tests, so run `make prepare` first). Web UI tests: `make web-test`.

## Recurring-risk checklists and prediction (M8)
A QM or QI generates a draft checklist for a line, the QM publishes it, and a PS ticks items with a note:
`POST /api/v1/checklists/generate {"line": "L3"}`, `POST /api/v1/checklists/{id}/publish`,
`POST /api/v1/checklists/items/{item_id}/done {"note": "..."}`, `GET /api/v1/checklists`.
There is no UI page for them. The monthly risk estimate is `GET /api/v1/analytics/predictions`, or
`zerotrace-cli eval-predictive [--report file.md]` for the metrics against the seasonal-naive baseline.
`GET /api/v1/analytics/risk-ranking` ranks products, lines and suppliers by a visible weighted sum of counts (no UI panel).
The prediction result says "not better than baseline" and returns baseline numbers only when it does not beat it.

## Known gaps
- No rate-anomaly alert (FR-025) and no nightly reconciliation (FR-026). The risk trend term T stays 0, and nothing flags a rising complaint rate. Deferred by the build orchestrator to protect the validated incident ranking; pending owner confirmation.
- Risk ranking (FR-074), checklists and predictions have API and CLI only, no UI page.
- Full list: `docs/FR_COVERAGE.md` and `docs/DEVIATIONS.md`.

## Docker (optional, not verified)

The TRD selects Docker Compose for deployment (D16). `docker-compose.yml` generates and seeds the same
SQLite database inside a volume. Docker is not installed on the development machine, so this file has
**not been run**. The no-Docker path above is the verified one. See `docs/DEVIATIONS.md`.

```bash
docker compose up --build seed
```

## Layout

```
backend/src/zerotrace/   models.py db.py audit.py auth.py rbac.py config.py errors.py cli.py
                         ingestion/  mapping, normalise, dq, entity_resolution, importer
                         nlp/        taxonomy, rules, classifier, extract_ids, embeddings, vector_index,
                                     review, pipeline (process_complaint, model lifecycle)
                         correlation/ scorer, incidents, novelty, curation, recurrence
                         investigation/ plan, hypotheses, capa, state, tasks, learning
                         resolution/ policy, remedies, drafts, sla, safety
                         risk/       scoring
                         analytics/  pareto, kpis, ranking, checklist, predictive
                         api/        FastAPI app, routers/
                         trace/      genealogy, batch_candidates, serials, scope, exports
                         synth/      generator, scenarios, loader, textgen
backend/config/          risk, correlation, policy, taxonomy, rules (YAML, versioned in config_version)
backend/tests/           unit/ integration/ acceptance/
frontend/                React + Vite UI (`make web`, `make web-test`)
scripts/                 demo replay, live verification, service start/stop
data/                    generated files and the database (git-ignored)
docs/                    ENVIRONMENT.md DEVIATIONS.md FR_COVERAGE.md VERIFICATION_G1..G5.md reviews/ screenshots/
```

## Schema and migrations

`models.py` implements the TRD 5.1 entity model. `db.init_db()` creates all tables, the SQLite triggers
(append-only audit log, immutable complaint `raw_text`) and a `schema_version` row. There is no Alembic
(see `docs/DEVIATIONS.md`); `seed --reset` drops and rebuilds. SQLite runs with `foreign_keys=ON` and WAL.

## Synthetic data (TRD section 14)

`generate` writes CSV files, two replay lists and two expected-result files to `data/synthetic/`:

- Background: 19 years, 24,000 complaints, 40 products in 6 families, 300 customers, 4 lines, 12 suppliers,
  about 6,000 batches and 79,000 delivery lines. Messy dates, product references, batch text, typos,
  noisy casing, blank descriptions. 30% missing batch, 8% wrong legacy labels, three injected chronic problems.
- `s1_replay.json`: scenario 1 (shared lot L-7701, supplier S-07, five complaints, C-S1-4 has no batch), two
  negative controls and 30 unrelated complaints. `s2_replay.json`: scenario 2 (batch B310, serials Z-004000 to
  Z-004999, capper torque log, 12 bystander customers).
- `ground_truth.json` and `expected_*.json` hold the answers. They are never loaded into the database.
- Scenario complaints are replay lists so tests and the demo can feed them one at a time.
- The same seed and parameters give byte-identical files (`manifest.json` stores parameters and SHA-256 hashes).

## Demo accounts

`seed-users` creates users `qm`, `qi`, `ps`, `csa`, `exec`, `da` with a fixed demo password defined in
`cli.py`. Local demo use only.

## Ingest, classify, correlate (M3, M4)
Run these after `make setup`. `make prepare` does the same steps (plus `seed-users`) in one command.
```bash
B=backend/.venv/bin/zerotrace-cli
$B generate --seed 42
$B seed --scenario all --reset --no-complaints     # reference data only
$B import --file data/synthetic/complaints.csv --profile synthetic   # mapping profile, rejects, DQ score
$B train-models        # embeddings (offline TF-IDF+SVD), novelty threshold, classifier, per-class metrics
$B replay              # feed scenario 1 and 2 complaints one at a time; prints incidents with explanations
```
Embeddings use TF-IDF+SVD by default (no download). `train-models --embedding bge` tries
`bge-small-en-v1.5` only if it is already on disk and otherwise falls back and records why.
A batch is never chosen for a complaint: `trace/batch_candidates.confirm_batch_link` is the only writer of
`status='confirmed'` and needs a QI, QM or CSA with a reason.

## Run the API and UI (M7)
`make prepare` (data, models, users), `make demo` (starts API :8000 and UI :5173 in the background and replays both scenarios), `make verify-live`, `make screenshots`, `make stop`. Log in as `qm`, `qi`, `ps`, `csa`, `exec` or `da` with password `ChangeMe-demo1` (demo only). See `docs/VERIFICATION_G4.md`.

**Demo notes.** Open the incident marked `novel` with 5 complaints (row 1 after `make demo`). SLA clocks and KPIs K7 to K10 read "breached" for replayed complaints because their 2025 dates are older than today; this is a demo-data artifact. Risk-config and policy editing is read-only in this release (DEVIATIONS G4-3).
