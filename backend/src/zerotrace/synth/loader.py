"""Minimal direct-DB loader for synthetic data (FR-102). The full importer arrives in G2.

Loads reference data and historical complaints. It never creates complaint-batch links
(batch matching is a later, human-gated step) and never loads ground_truth/expected files.
"""
from __future__ import annotations

import csv
import json
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.config import SYNTH_DIR
from zerotrace.db import drop_db, init_db
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.normalise import normalise_product_ref, parse_datetime
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintLabel,
    Customer,
    Delivery,
    DeliveryLine,
    ImportJob,
    ImportReject,
    Line,
    MaterialLot,
    Product,
    ProductionRun,
    QualityTest,
    RunMaterial,
    SerialRange,
    ShipmentVolume,
    Supplier,
    SupplierChange,
)
from zerotrace.synth.generator import FIELDS, FILES, FMT

SOURCE = "synthetic"
SCENARIOS = ("background", "s1", "s2")


def _s(v: str | None) -> str | None:
    return v if v not in (None, "") else None


def _i(v: str | None) -> int | None:
    return int(float(v)) if v not in (None, "") else None


def _f(v: str | None) -> float | None:
    return float(v) if v not in (None, "") else None


def _d(v: str | None) -> datetime | None:
    return datetime.strptime(v, FMT) if v not in (None, "") else None


def _read(directory: Path, table: str, tag: str) -> list[dict]:
    path = directory / FILES[table]
    if not path.exists():
        raise ValidationFailed(f"missing {path}; run `zerotrace-cli generate` first")
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if "scenario" not in FIELDS[table]:
        return rows if tag == "background" else []
    return [r for r in rows if r["scenario"] == ("" if tag == "background" else tag)]


def _bulk(session: Session, model, rows: list[dict], job_id: str) -> int:
    for r in rows:
        r.setdefault("id", str(uuid.uuid4()))
        r["source_system"] = SOURCE
        r["import_job_id"] = job_id
    for i in range(0, len(rows), 5000):
        session.execute(insert(model), rows[i:i + 5000])
    return len(rows)


def _ids(session: Session, model, key) -> dict:
    return {key(r): r.id for r in session.scalars(select(model))}


def _load_tag(session: Session, directory: Path, tag: str, job_id: str,
              with_complaints: bool = True) -> dict[str, int]:
    rd = lambda t: _read(directory, t, tag)  # noqa: E731
    counts: dict[str, int] = {}

    def put(name: str, model, rows: list[dict]) -> None:
        counts[name] = _bulk(session, model, rows, job_id)

    put("products", Product, [{
        "code": r["code"], "name": r["name"], "family": r["family"], "pack_type": r["pack_type"],
        "unit_value": _f(r["unit_value"]), "carries_serials": r["carries_serials"] == "1",
        "source_id": r["code"]} for r in rd("products")])
    put("lines", Line, [{"code": r["code"], "name": r["name"], "source_id": r["code"]}
                        for r in rd("lines")])
    put("suppliers", Supplier, [{"code": r["code"], "name": r["name"], "source_id": r["code"]}
                                for r in rd("suppliers")])
    put("customers", Customer, [{
        "source_ref": r["source_ref"], "name": r["name"], "region": r["region"],
        "contact": r["contact"], "segment": r["segment"], "source_id": r["source_ref"]}
        for r in rd("customers")])
    session.flush()
    prod = _ids(session, Product, lambda r: r.code)
    line = _ids(session, Line, lambda r: r.code)
    sup = _ids(session, Supplier, lambda r: r.code)
    cust = _ids(session, Customer, lambda r: r.source_ref)

    put("supplier_changes", SupplierChange, [{
        "supplier_id": sup[r["supplier_code"]], "material": r["material"],
        "notice_ref": r["notice_ref"], "effective_date": _d(r["effective_date"]),
        "description": r["description"], "source_id": r["notice_ref"]}
        for r in rd("supplier_changes")])
    put("lots", MaterialLot, [{
        "lot_code": r["lot_code"], "supplier_id": sup[r["supplier_code"]],
        "material": r["material"], "received_at": _d(r["received_at"]),
        "change_notes": _s(r["change_notes"]), "source_id": r["lot_code"]} for r in rd("lots")])
    put("runs", ProductionRun, [{
        "run_ref": r["run_ref"], "line_id": line[r["line_code"]], "equipment": r["equipment"],
        "shift": r["shift"], "start": _d(r["start"]), "end": _d(r["end"]),
        "source_id": r["run_ref"]} for r in rd("runs")])
    session.flush()
    lot = _ids(session, MaterialLot, lambda r: (r.supplier_id, r.lot_code))
    run = _ids(session, ProductionRun, lambda r: r.run_ref)
    put("run_materials", RunMaterial, [{
        "production_run_id": run[r["run_ref"]],
        "material_lot_id": lot[(sup[r["supplier_code"]], r["lot_code"])],
        "qty": _f(r["qty"]), "source_id": f'{r["run_ref"]}:{r["lot_code"]}'}
        for r in rd("run_materials")])
    put("batches", Batch, [{
        "batch_code": r["batch_code"], "raw_batch_code": r["raw_batch_code"],
        "product_id": prod[r["product_code"]], "production_run_id": run[r["run_ref"]],
        "produced_at": _d(r["produced_at"]), "qty_units": _i(r["qty_units"]),
        "status": r["status"], "source_id": f'{r["product_code"]}:{r["batch_code"]}'}
        for r in rd("batches")])
    session.flush()
    batch = _ids(session, Batch, lambda r: (r.product_id, r.batch_code))

    def bid(r: dict) -> str:
        return batch[(prod[r["product_code"]], r["batch_code"])]

    put("serial_ranges", SerialRange, [{
        "batch_id": bid(r), "prefix": r["prefix"], "serial_from": _i(r["serial_from"]),
        "serial_to": _i(r["serial_to"]),
        "source_id": f'{r["product_code"]}:{r["batch_code"]}'} for r in rd("serial_ranges")])
    put("deliveries", Delivery, [{
        "delivery_ref": r["delivery_ref"], "customer_id": cust[r["customer_ref"]],
        "ship_date": _d(r["ship_date"]), "source_id": r["delivery_ref"]}
        for r in rd("deliveries")])
    session.flush()
    deliv = _ids(session, Delivery, lambda r: r.delivery_ref)
    put("delivery_lines", DeliveryLine, [{
        "delivery_id": deliv[r["delivery_ref"]], "batch_id": bid(r), "qty": _i(r["qty"]),
        "value": _f(r["value"]), "serial_from": _i(r["serial_from"]),
        "serial_to": _i(r["serial_to"]), "source_id": r["delivery_ref"]}
        for r in rd("delivery_lines")])
    tests = []
    for r in rd("quality_tests"):
        sid = sup.get(r["supplier_code"]) if r["supplier_code"] else None
        tests.append({
            "kind": r["kind"],
            "batch_id": bid(r) if r["batch_code"] else None,
            "material_lot_id": lot[(sid, r["lot_code"])] if r["lot_code"] else None,
            "production_run_id": run[r["run_ref"]] if r["run_ref"] else None,
            "parameter": r["parameter"], "value": _f(r["value"]), "unit": _s(r["unit"]),
            "spec_min": _f(r["spec_min"]), "spec_max": _f(r["spec_max"]),
            "tested_at": _d(r["tested_at"]),
            "context": {"serial_at": _i(r["serial_at"])} if _s(r.get("serial_at")) else None})
    put("quality_tests", QualityTest, tests)
    put("shipment_volume", ShipmentVolume, [{
        "product_id": prod[r["product_code"]], "period": r["period"], "units": int(r["units"]),
        "source_id": f'{r["product_code"]}:{r["period"]}'} for r in rd("units_shipped")])
    if tag == "background" and with_complaints:
        counts.update(_load_complaints(session, directory, job_id, prod, cust))
    return counts


def _load_complaints(session, directory, job_id, prod, cust) -> dict[str, int]:
    actions = {r["complaint_source_id"]: r for r in _read(directory, "corrective_actions",
                                                          "background")}
    prod_norm = {normalise_product_ref(code): pid for code, pid in prod.items()}
    rows, labels, rejects = [], [], []
    for n, r in enumerate(_read(directory, "complaints", "background"), start=2):
        reason = None
        when = parse_datetime(r["received_at"])
        pid = prod_norm.get(normalise_product_ref(r["product_ref"]))
        if when is None:
            reason = f"unparseable received_at {r['received_at']!r}"
        elif pid is None:
            reason = f"unresolved product reference {r['product_ref']!r}"
        elif not r["description"].strip():
            reason = "empty description"
        if reason:
            rejects.append({"row_number": n, "reason": reason, "raw_row": r,
                            "source_id": r["source_id"]})
            continue
        a = actions.get(r["source_id"], {})
        eff = a.get("effective", "")
        cid = str(uuid.uuid4())
        rows.append({
            "id": cid, "source_id": r["source_id"], "received_at": when,
            "raw_text": r["description"], "customer_id": cust.get(r["customer_ref"]),
            "product_id": pid, "reported_batch_text": _s(r["batch_text"]),
            "reported_serial_text": _s(r["serial_text"]), "channel": r["channel"],
            "severity_reported": r["severity_reported"],
            "root_cause_text": _s(a.get("root_cause")),
            "corrective_action_text": _s(a.get("corrective_action")),
            "action_effective": None if not eff else eff == "yes"})
        labels.append({"complaint_id": cid, "taxonomy_version": "legacy",
                       "label": r["category_label"], "confidence": None, "source": "historical",
                       "source_id": r["source_id"]})
    _bulk(session, Complaint, rows, job_id)
    _bulk(session, ComplaintLabel, labels, job_id)
    _bulk(session, ImportReject, rejects, job_id)
    return {"complaints": len(rows), "complaint_labels": len(labels),
            "import_rejects": len(rejects)}


def seed(engine: Engine, scenario: str, reset: bool = False,
         directory: Path | None = None, with_complaints: bool = True) -> dict:
    """Load synthetic data. Returns {loaded, generated, expected_files, messages}."""
    directory = directory or SYNTH_DIR
    wanted = list(SCENARIOS) if scenario == "all" else [scenario]
    if any(s not in SCENARIOS for s in wanted):
        raise ValidationFailed(f"unknown scenario {scenario!r}")
    if reset:
        drop_db(engine)
    init_db(engine)
    out: dict = {"loaded": {}, "messages": []}
    with Session(engine) as session:
        done = {j.kind for j in session.scalars(select(ImportJob).where(
            ImportJob.status == "done"))}
        for tag in wanted:
            if f"seed:{tag}" in done:
                raise ValidationFailed(
                    f"scenario {tag!r} already loaded; re-run with --reset to rebuild")
            if tag != "background" and "seed:background" not in done | {
                    f"seed:{t}" for t in wanted[:wanted.index(tag)]}:
                raise ValidationFailed("background data must be loaded before scenarios")
            job = ImportJob(kind=f"seed:{tag}", source_system=SOURCE,
                            params={"directory": str(directory)})
            session.add(job)
            session.flush()
            counts = _load_tag(session, directory, tag, job.id, with_complaints)
            job.status, job.counts, job.finished_at = "done", counts, datetime.now()
            audit.record(session, "system", "seed.load", f"import_job:{job.id}", None,
                         {"scenario": tag, "counts": counts})
            session.commit()
            out["loaded"][tag] = counts
            done.add(f"seed:{tag}")
    manifest = json.loads((directory / "manifest.json").read_text())
    out["generated"] = manifest["row_counts"]
    out["expected_files"] = [str(p) for p in sorted(directory.glob("expected_*.json"))]
    out["replay_files"] = [str(p) for p in sorted(directory.glob("*_replay.json"))]
    return out


def is_seeded(engine: Engine) -> bool:
    with Session(engine) as s:
        try:
            return (s.scalar(select(func.count()).select_from(Product)) or 0) > 0
        except Exception:
            return False
