# Deviations from the TRD

Only substitutions forced by the environment (`docs/ENVIRONMENT.md`) or by the milestone scope. Later groups append here.

| # | TRD item | What was built instead | Reason | Consequence |
|---|---|---|---|---|
| 1 | D1 PostgreSQL 16 (+ pgvector) | SQLite, WAL, foreign keys ON. JSON columns instead of JSONB. | Postgres not installed. | NFR-003/004 (scale/latency) are not tested against Postgres. Triggers and CHECK constraints are SQLite syntax. Models use the portable SQLAlchemy layer, but a Postgres port needs the trigger DDL rewritten. |
| 2 | D16 / NFR-021 Docker Compose | `docker-compose.yml` is provided but **unverified**; the verified path is `make` targets without Docker. | Docker not installed. | Compose file has never been run. |
| 3 | WBS 1 migrations | `Base.metadata.create_all` plus a `schema_version` row. No Alembic. | Time to demo, single-file database. | Schema changes need `seed --reset` or a manual script until Alembic is added. |
| 4 | Python 3.11 | Python 3.12 venv at `backend/.venv`. | 3.12 is installed; 3.14 default risks missing wheels. | None known. |
| 5 | Synthetic generator (14.1) | Delivery lines are single-line deliveries in the background data (one delivery per line). Complaints are not generated in the first 60 days of history (no batches exist yet). Category proportions are matched on the total including the injected chronic problems. | Simplicity. | Multi-line deliveries only appear in the scenario data when added later. |
| 6 | 14.2 background complaints | The 30 unrelated complaints in the scenario week exclude products X, Y and Z. | Keeps the negative-control ground truth unambiguous. | Tests that need accidental X/Y/Z noise must add it. |
| 7 | 14.1 "19 years ending on the demo date" | History ends 4 days before the fixed demo day (2025-06-02). Scenario complaints are replayed after that. | Scenario week must not overlap preloaded history. | `--demo-day` can be changed via `Params.demo_day`. |
