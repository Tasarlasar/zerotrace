# Foundations and deterministic synthetic data with scenarios 1 and 2 (M1+M2)

This change adds the SQLite schema (40 tables), a hash-chained audit log, local auth with Argon2 and 30-minute idle expiry, deny-by-default RBAC, versioned YAML config, a seeded 24,000-complaint generator, scenario 1 and 2 reference data with ground truth held outside the DB, and a `seed` loader. The evidence in `docs/VERIFICATION_G1.md` comes from a fresh clone: ruff clean, 119 tests passing, generation in 1.5 s, byte-identical output across two runs at seed 42, and a seed run that completes. HEAD differs from the verified commit 8ce6ffd only by the verification doc.

Watch for: acceptance tests AT-S1/S2 do not exist yet (expected, per the plan, and covered by later groups) (confirmed); `docker-compose.yml` was never run (confirmed, disclosed).

**Verdict**: APPROVED

## High-level view

The hard gates that belong to this milestone are enforced in the database. A confirmed batch link requires `decided_by` and `decided_at` via a CHECK constraint, and the loader creates 0 links. Verified hypotheses require a verifier. Evidence requires a non-empty `source_ref`. Blank batch text loads as NULL, and `dq_score` stays NULL. Gates that need application logic (H1 confirm function, H2 approvals, H3 QM-only verification) are correctly deferred to G2 and G3.

Scenario ground truth (the true batch of C-S1-4, the torque-window mapping) lives in `synth/expected/*.json`. Replay lists and the DB hold none of it, and tests assert this. Scenario data matches TRD 14.2 and 14.3: lot L-7701, batches B401, B402, B205, B206, customer D with B402 at D-10 and B380 at D-45, 12 bystander customers, and a torque log from 14:02 to 14:41.

The seed is deterministic (identical manifest hashes), missing-data rates are within 2 points of spec, and loading twice without `--reset` is refused. The audit chain verifies, and UPDATE/DELETE are blocked by triggers.

<details>
<summary>Issues (3)</summary>

1. **Acceptance tests absent** — `tests/acceptance/` is empty; G2 and G3 must add AT-S1/AT-S2 against `expected/*.json` (low, planned).
2. **Compose and Docker unverified** — `docker-compose.yml` never run; keep labelled unverified in the README (low, disclosed in DEVIATIONS).
3. **`make test` output silent** — stacked `-q` flags hide counts; drop the duplicate flag (low, cosmetic).

</details>

<details>
<summary>Details</summary>

## Gate enforcement at the schema level

Gates H1, H3 and H5 are enforced by CHECK constraints and NULL handling in the schema, so later code cannot bypass them through a bad insert. The application-level halves (a single `confirm_batch_link` function limited to QI, QM or CSA, and QM-only Verified) are not yet written. The G2 and G3 reviews must check that no other path writes `status='confirmed'` (confirmed as pending work, not a defect here).

## Ground-truth separation in scenarios

`C-S1-4` has a blank batch, and its true batch B402 appears only in the expected file together with the ranked candidates (B402, then B380). The loader keeps scenario complaints out of the DB. Tests cover "replay holds no truth" and "no serial/time mapping in the database data" for scenario 2. The claim that the change notice stays in a separate file is also tested. This keeps G2 from trivially passing by reading the answer.

## Evidence quality

The evidence was produced in a clean clone with measured numbers: coverage of 100% for audit and rbac, 98% for auth, and 97% for config. It lists five failures found and fixed, and says no test was weakened. Delivery lines total 79,392 against "about 80,000", and the verification doc notes this. DEVIATIONS.md lists seven substitutions, each with a reason and consequence.

</details>

<details>
<summary>File map</summary>

Schema in `models.py` and `db.py`. `audit.py`, `auth.py`, `rbac.py`, `errors.py` cover the foundations. `config.py` plus `backend/config/*.yaml` hold versioned config. `synth/{generator,scenarios,textgen,loader}.py` and `synth/expected/*.json` produce the data. `cli.py` and the `Makefile` provide the commands. `backend/tests/` holds 9 test files. `docs/` holds ENVIRONMENT, DEVIATIONS and VERIFICATION_G1. Full diff: `git -C zerotrace diff c2b7aaa HEAD`.

</details>
