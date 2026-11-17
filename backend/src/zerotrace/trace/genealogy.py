"""Backward and forward genealogy (FR-030, FR-031).

The schema links a batch to one production run, a run to the material lots it consumed
(run_material), and a lot to its supplier, so each hop is a join (no batch-to-batch parent
relation exists, so no recursion is needed). Every returned row carries `basis`: the source
records that justify it (TRD D5: the SQL is the explanation).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.models import (
    Batch,
    Customer,
    Delivery,
    DeliveryLine,
    Line,
    MaterialLot,
    Product,
    ProductionRun,
    QualityTest,
    RunMaterial,
    Supplier,
)


def backward(session: Session, batch_id: str) -> dict:
    """Batch -> run -> line/equipment/shift -> material lots -> suppliers, plus tests."""
    b = session.get(Batch, batch_id)
    if b is None:
        return {"batch": None}
    out: dict = {
        "batch": {"id": b.id, "code": b.batch_code, "product_id": b.product_id,
                  "basis": [f"batch:{b.id}"]},
        "run": None, "line": None, "lots": [], "suppliers": [], "tests": [], "gaps": [],
    }
    if b.production_run_id is None:
        out["gaps"].append({"gap": "batch has no production run", "ref": f"batch:{b.id}"})
        return out
    run = session.get(ProductionRun, b.production_run_id)
    line = session.get(Line, run.line_id)
    out["run"] = {"id": run.id, "ref": run.run_ref, "equipment": run.equipment, "shift": run.shift,
                  "start": run.start, "end": run.end, "basis": [f"production_run:{run.id}"]}
    out["line"] = {"id": line.id, "code": line.code, "basis": [f"line:{line.id}"]}
    rows = session.execute(
        select(RunMaterial, MaterialLot, Supplier)
        .join(MaterialLot, RunMaterial.material_lot_id == MaterialLot.id)
        .join(Supplier, MaterialLot.supplier_id == Supplier.id)
        .where(RunMaterial.production_run_id == run.id)
        .order_by(MaterialLot.lot_code)).all()
    seen_sup = set()
    for rm, lot, sup in rows:
        out["lots"].append({"id": lot.id, "code": lot.lot_code, "supplier_id": sup.id,
                            "supplier_code": sup.code, "material": lot.material, "qty": rm.qty,
                            "basis": [f"run_material:{rm.id}", f"material_lot:{lot.id}"]})
        if sup.id not in seen_sup:
            seen_sup.add(sup.id)
            out["suppliers"].append({"id": sup.id, "code": sup.code, "basis": [f"supplier:{sup.id}"]})
    if not rows:
        out["gaps"].append({"gap": "run has no recorded material lots", "ref": f"production_run:{run.id}"})
    tests = session.scalars(select(QualityTest).where(
        (QualityTest.batch_id == b.id) | (QualityTest.production_run_id == run.id)
    ).order_by(QualityTest.tested_at).limit(500))
    out["tests"] = [{"id": t.id, "kind": t.kind, "parameter": t.parameter, "value": t.value,
                     "spec_min": t.spec_min, "spec_max": t.spec_max, "tested_at": t.tested_at,
                     "basis": [f"quality_test:{t.id}"]} for t in tests]
    return out


def upstream_profile(session: Session, batch_id: str) -> dict:
    """Light-weight identifier sets used by the correlation scorer."""
    b = backward(session, batch_id)
    return {
        "lots": {x["id"]: x["code"] for x in b["lots"]},
        "suppliers": {x["id"]: x["code"] for x in b["suppliers"]},
        "run": (b["run"]["id"], b["run"]["ref"]) if b["run"] else None,
        "line": (b["line"]["id"], b["line"]["code"]) if b["line"] else None,
    }


def batches_of_lots(session: Session, lot_ids: list[str]) -> list[dict]:
    rows = session.execute(
        select(Batch, Product.code, ProductionRun.run_ref, RunMaterial.id, RunMaterial.material_lot_id)
        .join(Product, Batch.product_id == Product.id)
        .join(ProductionRun, Batch.production_run_id == ProductionRun.id)
        .join(RunMaterial, RunMaterial.production_run_id == ProductionRun.id)
        .where(RunMaterial.material_lot_id.in_(lot_ids))
        .order_by(Product.code, Batch.batch_code)).all()
    return [{"batch_id": b.id, "product_code": pc, "batch_code": b.batch_code, "run_ref": rr,
             "lot_id": lot, "basis": [f"run_material:{rm}", f"batch:{b.id}"]}
            for b, pc, rr, rm, lot in rows]


def forward_from_batches(session: Session, batch_ids: list[str]) -> dict:
    """Batches -> delivery lines -> deliveries -> customers (with serial ranges and quantities)."""
    if not batch_ids:
        return {"deliveries": [], "customers": {}}
    rows = session.execute(
        select(DeliveryLine, Delivery, Customer, Batch, Product.code)
        .join(Delivery, DeliveryLine.delivery_id == Delivery.id)
        .join(Customer, Delivery.customer_id == Customer.id)
        .join(Batch, DeliveryLine.batch_id == Batch.id)
        .join(Product, Batch.product_id == Product.id)
        .where(DeliveryLine.batch_id.in_(batch_ids))
        .order_by(Delivery.ship_date)).all()
    deliveries, customers = [], {}
    for dl, d, c, b, pcode in rows:
        deliveries.append({
            "delivery_line_id": dl.id, "delivery_ref": d.delivery_ref, "customer_id": c.id,
            "customer_ref": c.source_ref, "batch_id": b.id, "product_code": pcode,
            "batch_code": b.batch_code, "qty": dl.qty, "ship_date": d.ship_date,
            "serial_from": dl.serial_from, "serial_to": dl.serial_to,
            "basis": [f"delivery_line:{dl.id}", f"delivery:{d.id}"]})
        customers.setdefault(c.id, {"customer_id": c.id, "customer_ref": c.source_ref,
                                    "basis": []})["basis"].append(f"delivery:{d.id}")
    return {"deliveries": deliveries, "customers": customers}


def forward_from_lot(session: Session, lot_id: str) -> dict:
    """Lot -> runs -> batches -> deliveries -> customers (FR-031)."""
    batches = batches_of_lots(session, [lot_id])
    fwd = forward_from_batches(session, [b["batch_id"] for b in batches])
    return {"lot_id": lot_id, "batches": batches, **fwd}


def forward_from_run(session: Session, run_id: str) -> dict:
    ids = [b.id for b in session.scalars(select(Batch).where(Batch.production_run_id == run_id))]
    return {"run_id": run_id, "batches": ids, **forward_from_batches(session, ids)}
