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
    result = seed(engine, args.scenario, reset=args.reset, directory=directory)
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
    s.set_defaults(fn=cmd_seed)

    u = sub.add_parser("seed-users", help="create one demo user per role")
    u.set_defaults(fn=cmd_seed_users)

    v = sub.add_parser("verify-audit", help="verify the audit hash chain")
    v.set_defaults(fn=cmd_verify_audit)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except ZeroTraceError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
