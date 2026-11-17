"""zerotrace-cli: generate synthetic data, initialise and seed the database, seed users."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace import audit, auth, config
from zerotrace.db import init_db, make_engine, session_scope
from zerotrace.errors import ZeroTraceError

DEFAULT_PASSWORD = "ChangeMe-demo1"  # demo accounts only; never use outside the local demo


def cmd_generate(args: argparse.Namespace) -> int:
    from zerotrace.synth.generator import Params, generate

    params = Params(seed=args.seed, n_complaints=args.complaints)
    if args.small:
        params = Params.small(args.complaints, args.seed)
    out = Path(args.out) if args.out else config.SYNTH_DIR
    t0 = time.time()
    manifest = generate(out, params)
    print(f"generated into {out} in {time.time() - t0:.1f}s (seed={args.seed})")
    for name, n in manifest["row_counts"].items():
        print(f"  {name:20s} {n:>8d}")
    return 0


def cmd_init_db(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    init_db(engine)
    with session_scope(engine) as s:
        for name in config.CONFIG_NAMES:
            config.register_config(s, name, reason="init-db")
    print(f"database ready: {engine.url}")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    from zerotrace.synth.loader import seed

    engine = make_engine(args.db)
    directory = Path(args.dir) if args.dir else config.SYNTH_DIR
    result = seed(engine, args.scenario, reset=args.reset, directory=directory,
                  with_complaints=not args.no_complaints)
    with session_scope(engine) as s:
        for name in config.CONFIG_NAMES:
            config.register_config(s, name, reason="seed")
    print("loaded rows per scenario:")
    for tag, counts in result["loaded"].items():
        print(f"  [{tag}]")
        for name, n in counts.items():
            print(f"    {name:20s} {n:>8d}")
    print("generated row counts (from manifest, includes all scenarios):")
    for name, n in result["generated"].items():
        print(f"  {name:20s} {n:>8d}")
    for p in result["replay_files"] + result["expected_files"]:
        print(f"file: {p}")
    return 0


SYNTHETIC_PROFILE = {
    "source_system": "synthetic-csv", "date_order": "iso",
    "columns": {"source_id": "source_id", "received_at": "received_at", "customer_ref": "customer_ref",
                "product_ref": "product_ref", "batch_text": "batch_text", "serial_text": "serial_text",
                "channel": "channel", "severity_reported": "severity_reported",
                "description": "description", "legacy_label": "category_label"}}


def cmd_import(args: argparse.Namespace) -> int:
    import json

    from zerotrace.ingestion import mapping
    from zerotrace.ingestion.importer import import_complaints
    if not args.file and not (args.sql_url and args.query):
        print("give --file, or --sql-url together with --query")
        return 2
    engine = make_engine(args.db)
    init_db(engine)
    with Session(engine) as s:
        if args.mapping:
            profile = json.loads(Path(args.mapping).read_text())
            mapping.save_profile(s, args.profile, profile)
            s.commit()
        elif args.profile == "synthetic":
            mapping.save_profile(s, "synthetic", SYNTHETIC_PROFILE)
            s.commit()
        profile = mapping.load_profile(s, args.profile)
        if args.sql_url:
            from zerotrace.ingestion.importer import import_complaints_sql
            rep = import_complaints_sql(s, args.sql_url, args.query, profile, actor="cli")
        else:
            rep = import_complaints(s, Path(args.file), profile, actor="cli")
    print(f"read={rep.read} loaded={rep.loaded} updated={rep.updated} unchanged={rep.unchanged} "
          f"rejected={rep.rejected} reconciles={rep.reconciles} seconds={rep.seconds}")
    print(f"dq_mean={rep.dq_mean} batch_completeness={rep.batch_completeness} job={rep.job_id}")
    return 0 if rep.reconciles else 1


def cmd_import_related(args: argparse.Namespace) -> int:
    from zerotrace.ingestion.related import import_related, resolve_pending
    engine = make_engine(args.db)
    init_db(engine)
    with Session(engine) as s:
        if args.resolve:
            print(resolve_pending(s, actor="cli"))
            return 0
        if not args.kind or not args.file:
            print("give --kind and --file, or --resolve")
            return 2
        rep = import_related(s, args.kind, Path(args.file), actor="cli")
    print(f"kind={rep.kind} read={rep.read} loaded={rep.loaded} unchanged={rep.unchanged} held={rep.held} "
          f"rejected={rep.rejected} loaded_with_unresolved={rep.loaded_with_unresolved} reconciles={rep.reconciles}")
    return 0 if rep.reconciles else 1
def cmd_train_models(args: argparse.Namespace) -> int:
    from zerotrace.nlp import classifier as clf_mod
    from zerotrace.nlp.pipeline import build_models, classify_all
    engine = make_engine(args.db)
    with Session(engine) as s:
        m, report = build_models(s, prefer=args.embedding)
        n = classify_all(s, m)
        s.commit()
        print(f"embedding {m.provider.version} (fallback: {m.provider.fallback_reason}); "
              f"novelty threshold {m.novelty.threshold:.4f} (p{m.novelty.percentile}, n={m.novelty.n_reference})")
        print(f"classified {n} historical complaints")
    for key in ("validation", "test_vs_training_labels", "test_vs_ground_truth"):
        if key in report:
            print(f"{key}: macro-F1 {report[key]['macro_f1']:.4f} accuracy {report[key]['accuracy']:.4f} "
                  f"n={report[key]['n']}")
            for c, v in report[key]["per_class"].items():
                print(f"   {c:28s} P={v['precision']:.3f} R={v['recall']:.3f} F1={v['f1']:.3f} support={v['support']}")
    out = Path(args.report) if args.report else config.ROOT / "docs" / "reviews" / "classifier_report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(clf_mod.report_markdown(report, m.classifier))
    print(f"report: {out}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    import json
    import time

    import numpy as np

    from zerotrace.correlation.incidents import incident_members, incident_score
    from zerotrace.models import Complaint, Incident, Resolution
    from zerotrace.nlp.pipeline import ingest_and_process, load_models
    engine = make_engine(args.db)
    secs: list[float] = []
    with Session(engine) as s:
        m = load_models(s)
        for tag in ("s1", "s2") if args.scenario == "all" else (args.scenario,):
            rows = json.loads((config.SYNTH_DIR / f"{tag}_replay.json").read_text())
            for r in sorted(rows, key=lambda r: r["received_at"]):
                t0 = time.perf_counter()
                out = ingest_and_process(s, r, m, source_system=f"replay-{tag}")
                secs.append(time.perf_counter() - t0)
                o = out.get("outcome")
                print(f"{r['source_id']:14s} {out['status']:9s} "
                      f"{(o.action if o else '-'):13s} novel={out.get('novel')} review={out.get('needs_review')}")
        for inc in s.scalars(__import__("sqlalchemy").select(Incident)):
            ms = [s.get(Complaint, x.complaint_id).source_id + ("*" if x.membership == "pending_batch" else "")
                  for x in incident_members(s, inc.id)]
            print(f"incident {inc.id[:8]} score={incident_score(s, inc.id)} novel={inc.novelty_flag} members={sorted(ms)}")
            if any(x.startswith("C-S") and "-BG-" not in x for x in ms):
                print(f"    risk={inc.risk_score} band={inc.risk_band} uncertainty={inc.uncertainty} "
                      f"(config v{inc.risk_config_version}, remedies proposed and blocked: "
                      f"{s.scalar(select(func.count()).select_from(Resolution).where(Resolution.incident_id == inc.id))})")
                for x in incident_members(s, inc.id):
                    print(f"    {s.get(Complaint, x.complaint_id).source_id:8s} {x.membership:13s} "
                          f"{x.link_score}  {(x.explanation or {}).get('summary')}")
    print(f"per-complaint seconds: n={len(secs)} median={np.median(secs):.3f} "
          f"p95={np.percentile(secs, 95):.3f} max={max(secs):.3f}")
    return 0


def cmd_seed_users(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    init_db(engine)
    with session_scope(engine) as s:
        for role in auth.ROLES:
            name = role.lower()
            exists = s.scalar(select(func.count()).select_from(auth.User)
                              .where(auth.User.username == name))
            if not exists:
                auth.create_user(s, name, DEFAULT_PASSWORD, role)
                print(f"created user {name} ({role})")
    return 0


def cmd_verify_audit(args: argparse.Namespace) -> int:
    engine = make_engine(args.db)
    with Session(engine) as s:
        ok, bad = audit.verify_chain(s)
    print("audit chain OK" if ok else f"audit chain BROKEN at event {bad}")
    return 0 if ok else 1


def cmd_eval_predictive(args: argparse.Namespace) -> int:
    from zerotrace.analytics.predictive import evaluate
    engine = make_engine(args.db)
    with Session(engine) as s:
        r = evaluate(s, with_predictions=False)
    if r["status"] != "ok":
        print(r["label"])
        return 0
    m, sp = r["metrics"], r["split"]
    lines = ["# Predictive model report (FR-077)", "",
             f"Result: **{r['label']}**", "",
             f"Train months {sp['train_months'][0]} to {sp['train_months'][1]} ({sp['train_rows']} rows). "
             f"Test months {sp['test_months'][0]} to {sp['test_months'][1]} ({sp['test_rows']} rows). "
             f"{sp['series']} product-category series.", "",
             "| Metric | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in m.items()]
    lines += ["", "Limits:"] + [f"- {x}" for x in r["limits"]]
    text = "\n".join(lines) + "\n"
    print(text)
    if args.report:
        Path(args.report).write_text(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zerotrace-cli")
    ap.add_argument("--db", default=None, help="SQLAlchemy URL (default ZT_DB_URL)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write the deterministic synthetic dataset")
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--complaints", type=int, default=24000)
    g.add_argument("--small", action="store_true", help="reduced volume for quick runs")
    g.add_argument("--out", default=None)
    g.set_defaults(fn=cmd_generate)

    i = sub.add_parser("init-db", help="create schema and register config versions")
    i.set_defaults(fn=cmd_init_db)

    s = sub.add_parser("seed", help="load synthetic data into the database")
    s.add_argument("--scenario", choices=["background", "s1", "s2", "all"], default="all")
    s.add_argument("--reset", action="store_true", help="drop and rebuild the schema first")
    s.add_argument("--dir", default=None, help="synthetic data directory")
    s.add_argument("--no-complaints", action="store_true",
                   help="load reference data only (complaints come from `import`)")
    s.set_defaults(fn=cmd_seed)
    im = sub.add_parser("import", help="import complaints from CSV/XLSX through a mapping profile")
    im.add_argument("--file", default=None, help="CSV/XLSX file (or use --sql-url and --query)")
    im.add_argument("--sql-url", default=None, help="SQLAlchemy URL of a SQL source")
    im.add_argument("--query", default=None, help="read-only SELECT whose columns the profile maps")
    im.add_argument("--profile", default="synthetic")
    im.add_argument("--mapping", default=None, help="JSON mapping to save under --profile")
    im.set_defaults(fn=cmd_import)
    ir = sub.add_parser("import-related", help="import lots, runs, batches, deliveries, tests or "
                                               "corrective actions; unresolved references are kept")
    ir.add_argument("--kind", choices=["material_lot", "production_run", "batch", "delivery",
                                       "delivery_line", "quality_test", "corrective_action"])
    ir.add_argument("--file")
    ir.add_argument("--resolve", action="store_true", help="retry all unresolved links instead")
    ir.set_defaults(fn=cmd_import_related)
    tm = sub.add_parser("train-models", aliases=["train-classifier"],
                        help="fit embeddings, novelty and classifier; print per-class metrics")
    tm.add_argument("--embedding", default=None, help="tfidf (default) or bge (falls back offline)")
    tm.add_argument("--report", default=None)
    tm.set_defaults(fn=cmd_train_models)
    rp = sub.add_parser("replay", help="feed scenario complaints one at a time through the pipeline")
    rp.add_argument("--scenario", choices=["s1", "s2", "all"], default="all")
    rp.set_defaults(fn=cmd_replay)

    u = sub.add_parser("seed-users", help="create one demo user per role")
    u.set_defaults(fn=cmd_seed_users)

    v = sub.add_parser("verify-audit", help="verify the audit hash chain")
    v.set_defaults(fn=cmd_verify_audit)

    ep = sub.add_parser("eval-predictive", help="time-split evaluation of the monthly risk model vs baseline")
    ep.add_argument("--report", default=None)
    ep.set_defaults(fn=cmd_eval_predictive)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except ZeroTraceError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
