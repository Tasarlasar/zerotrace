"""Post the scenario complaints one at a time through the running API (as the CSA demo user).
Lives outside the zerotrace package on purpose: the package must contain no outbound HTTP client.
Usage: backend/.venv/bin/python scripts/demo_replay.py [--scenario s1|s2|all] [--base-url URL] [--speed SECONDS]
"""
import argparse
import json
import time
from pathlib import Path

import httpx

PW = "ChangeMe-demo1"
ap = argparse.ArgumentParser()
ap.add_argument("--scenario", choices=["s1", "s2", "all"], default="all")
ap.add_argument("--base-url", default="http://localhost:8000")
ap.add_argument("--user", default="csa")
ap.add_argument("--speed", type=float, default=0.0)
ap.add_argument("--dir", default=str(Path(__file__).resolve().parents[1] / "data" / "synthetic"))
args = ap.parse_args()
base = args.base_url.rstrip("/") + "/api/v1"
with httpx.Client(timeout=60) as http:
    r = http.post(f"{base}/auth/login", json={"username": args.user, "password": PW})
    r.raise_for_status()
    headers = {"authorization": f"Bearer {r.json()['token']}"}
    for tag in ("s1", "s2") if args.scenario == "all" else (args.scenario,):
        rows = json.loads((Path(args.dir) / f"{tag}_replay.json").read_text())
        for row in sorted(rows, key=lambda x: (x["received_at"], x["source_id"])):
            resp = http.post(f"{base}/complaints", json={
                "source_id": row["source_id"], "received_at": row["received_at"],
                "customer_ref": row.get("customer_ref"), "product_ref": row.get("product_ref"),
                "batch_text": row.get("batch_text") or None, "serial_text": row.get("serial_text") or None,
                "channel": row.get("channel"), "description": row["text"]}, headers=headers)
            resp.raise_for_status()
            out = resp.json()
            corr, inc = out.get("correlation") or {}, out.get("incident") or {}
            print(f"{row['source_id']:14s} {out['status']:9s} {corr.get('action', '-'):13s} "
                  f"incident={(inc.get('id') or '-')[:8]} band={inc.get('band')} novel={out['complaint']['novel']}")
            if args.speed:
                time.sleep(args.speed)
