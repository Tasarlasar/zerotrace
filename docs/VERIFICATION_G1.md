# Verification G1 (M1 Foundations + M2 Synthetic data)

Date of run: 2026-11-17 (machine clock). Commit verified: `8ce6ffd`.
Environment: macOS, Python 3.12.15 venv, SQLite (bundled), no Docker, no Postgres (`docs/ENVIRONMENT.md`).

All commands below were run in a **fresh `git clone`** of the repository at `/tmp/zt_clone`, not in the working tree.

## Commands and results

| # | Command | Result |
|---|---|---|
| 1 | `git clone .../zerotrace /tmp/zt_clone && cd /tmp/zt_clone && make setup` | Passed, 28 s. Created `backend/.venv` with Python 3.12 and installed all of `requirements.txt` (every package had a wheel; no package dropped). |
| 2 | `make lint` (`ruff check backend`) | `All checks passed!` |
| 3 | `cd backend && .venv/bin/pytest -o addopts="" --cov=zerotrace.audit --cov=zerotrace.rbac --cov=zerotrace.auth --cov=zerotrace.config` | **119 passed, 1 warning in 108 s.** Coverage: audit.py 100%, rbac.py 100%, auth.py 98%, config.py 97%. The warning is a Starlette deprecation notice about `httpx` in `TestClient`. |
| 4 | `make test` | Passes (same suite; exit code 0). Output is silent about counts because the Makefile's `-q` and `pytest.ini`'s `-q` stack to `-qq`. |
| 5 | `make generate` (`zerotrace-cli generate --seed 42`) | Passed, **1.5 s** (limit was 2 min). 24,000 complaints. Row counts below. |
| 6 | Second run: `zerotrace-cli generate --seed 42 --out /tmp/zt_full2`, compare `manifest.json` SHA-256 of all 21 files with run 5 | **Identical** (`full-volume files identical across two runs: True`). |
| 7 | `make seed` (`zerotrace-cli seed --scenario all --reset`) | Passed, 9.3 s. Loaded counts below. |
| 8 | `zerotrace-cli seed --scenario background` (second load without `--reset`) | Refused, exit 2: `scenario 'background' already loaded; re-run with --reset to rebuild`. Database unchanged. |
| 9 | `zerotrace-cli seed-users`, then `zerotrace-cli verify-audit` | 6 users created. `audit chain OK`. |
| 10 | `sqlite3 data/zerotrace.db` queries | `complaint`=23,952; `complaint_batch_link`=**0**; `batch`=6,020; `delivery_line`=79,392; `import_reject`=48; `schema_version`=1; `PRAGMA foreign_key_check` returned no rows; `audit_event`=9 (3 loads + 6 users). |
| 11 | Missing-data rates measured from the full-volume files | missing batch 0.300, root cause 0.400, corrective action 0.300, effectiveness 0.100, wrong legacy labels 0.080 (n = 24,000). |

### Generator row counts (full volume, seed 42, includes scenario reference rows)

products 40, lines 4, suppliers 12, customers 334 (300 background + 34 scenario), lots 1,713, runs 3,757,
run_materials 7,568, batches 6,020, serial_ranges 407, deliveries 79,392, delivery_lines 79,392,
quality_tests 13,452, complaints 24,000, corrective_actions 13,919, units_shipped 4,711, supplier_changes 1.

### Loaded rows (background / s1 / s2)

complaints 23,952 + 48 rejected = 24,000 (matches generator). batches 6,011 / 7 / 2 = 6,020. customers 300 / 7 / 27 = 334.
delivery_lines 79,358 / 8 / 26 = 79,392. quality_tests 12,830 / 14 / 608 = 13,452. The 48 rejects are the rows the
generator deliberately gave a blank description; they are stored in `import_reject` with a reason, not dropped.

## What the tests prove, by requirement

| Area | Tests |
|---|---|
| Schema (TRD 5.1) | All 38 TRD-listed tables exist (40 tables total, including supplier_change and shipment_volume); provenance columns; FK violation raises; `(product, batch_code)` unique, same code allowed for another product; `(source_system, source_id)` unique on complaint; `raw_text` immutable. |
| Gate: no auto-confirmation | DB CHECK rejects `status='confirmed'` without `decided_by`/`decided_at`. Loader creates 0 links. |
| Gate: hypotheses vs verified | DB CHECK rejects `verified` state without verifier. Evidence with empty `source_ref` rejected. |
| Gate: missing data NULL | Blank batch text loads as NULL (0 empty strings); `dq_score` is NULL after load. |
| Audit (NFR-011) | Chain verifies; UPDATE/DELETE blocked by triggers; tampering detected when triggers are bypassed. |
| Auth/RBAC (NFR-008/009) | Argon2 hash; same error for wrong password and unknown user; 30-minute idle expiry; 20 negative and 11 positive permission cases from the TRD 13.1 matrix; no self-approval; route enforcement returns 401/403 with the standard error body; helper fails on an unprotected route. |
| Config | Shipped YAML loads; risk weights sum to 1; taxonomy has 9 categories + Unclassified/Novel with >= 5 examples each; version row only on content change; invalid file keeps last version. |
| Generator (14.1) | Determinism; different seed differs; parameters in manifest; volumes; 19-year span; missing-data rates within 2 points; label noise 8%; category mix within 2 points of spec; 3 chronic problems; >= 15 phrasings per category; messy data present; deliveries precede complaints for the true batch. |
| Scenario 1 (14.2) | Five complaints at the specified times, C-S1-4 blank; replay holds no truth; forward trace from L-7701 is exactly B401, B402, B205, B206 and customers A to E; customer D has B402 at D-10 and B380 at D-45; B380 not in the trace; change notice only in its own file; no residue test exists; negative controls share no lot; 30 background complaints. |
| Scenario 2 (14.3) | Replay times and blank serial for C-S2-4; B310 on Line 3, shift B, serials 4000 to 4999, contiguous delivery ranges; B290 on another line and run; torque log below spec exactly 14:02 to 14:41 for head 4 only; no serial/time mapping in the database data; exactly 12 bystander customers; complaint serials fall in their customer's range. |
| Loader (FR-102) | Row counts reconcile with the manifest; scenario reference data present; ground truth and scenario complaints not in the DB; FK integrity; audit chain; provenance; refusal without `--reset`; reset reproduces the same counts; scenario loads need background first. |

## Failures found along the way (all fixed before the commit)

1. First generator run produced 9 batches because background batches were never assigned to the output table. Caught by the row-count printout; fixed.
2. Early complaints (first 60 days) had no batch to link to, so customers were blank. Fixed by starting complaint sampling after a 60-day warm-up and assigning a random customer when no delivery is traceable.
3. The first small preset (900 batches) made 59% of complaints batch-less, so the 30% rate could not hold. The preset now keeps the full batch count and only reduces complaints and customers.
4. Chronic problems skewed the category mix beyond 2 points. The remaining draws now subtract chronic complaints per category.
5. Three tests failed on the first suite run (small preset above; a test reused a product code). Fixed; no test was weakened.

## Not verified / known limits

- `docker-compose.yml` and `backend/Dockerfile` were **never run** (Docker not installed).
- Delivery lines total 79,392 against the TRD's "about 80,000". Customers per complaint follow a skewed distribution, not real data.
- `make test` takes about 2 minutes with coverage on this machine (Argon2 hashing and several full database loads).
- Postgres is not used (deviation 1 in `docs/DEVIATIONS.md`); NFR-003/004 scale targets are untested.
- Acceptance tests AT-S1-* and AT-S2-* are **not implemented yet**. This group only produces the data and `expected_*.json` they will check. `tests/acceptance/` is empty by design.
- No complaint classification, correlation, API or dashboard exists yet (later milestones).
