# ZeroTrace

Complaint-to-batch traceability, guided investigation and customer resolution for ABT-CPD.
Specification: `ZeroTrace_TRD.md` (one level above this folder). Plan: `.agents/tasks/plan.md`.

**Status: milestones M1 (foundations) and M2 (synthetic data) only.** Ingestion, classification,
correlation, investigation, resolution, API and dashboard are later milestones. Evidence of what was
run and what passed is in `docs/VERIFICATION_G1.md`.

## Hard gates built into the foundation

| Gate | Where it is enforced now |
|---|---|
| Human approves money, quarantine, safety | `approval` table, RBAC matrix in `rbac.py` (TRD 13.1), no self-approval helper. No send/write path exists yet. |
| Hypotheses stay separate from verified findings | Separate `hypothesis`/`evidence` tables. DB `CHECK`: state `verified` needs `verified_by` and `verified_at`; evidence needs a non-empty `source_ref`. |
| Every complaint-to-batch link is traceable | `complaint_batch_link` stores method, score, alternatives, evidence references, decider. |
| Ambiguous matches are never silently chosen | DB `CHECK`: status `confirmed` needs `decided_by` and `decided_at`. The loader creates **no** links. |
| Missing data stays NULL | Blank source fields load as NULL. No imputation, no scoring at load time. |

## Requirements

- Python 3.12 (`/opt/homebrew/bin/python3.12` on this Mac; override with `make setup PY=python3.12`)
- SQLite 3 (bundled with Python). Node 20+ is only needed for the later frontend milestone.
- Docker is **not** required (see "Docker" below).

## Run without Docker (supported and tested path)

```bash
cd zerotrace
make setup        # creates backend/.venv, installs requirements, installs the package
make test         # runs the test suite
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
                         ingestion/normalise.py   synth/{generator,scenarios,loader,textgen}.py
                         (other packages are empty placeholders for later milestones)
backend/config/          risk, correlation, policy, taxonomy, rules (YAML, versioned in config_version)
backend/tests/           unit/ integration/ acceptance/ (acceptance is filled in later milestones)
data/                    generated files and the database (git-ignored)
docs/                    ENVIRONMENT.md DEVIATIONS.md VERIFICATION_G1.md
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
