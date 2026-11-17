"""Related-file import: lots, runs, batches, deliveries, delivery lines, quality tests and
corrective actions (FR-003). Column names follow the synthetic file layouts.

Each file type loads independently. A reference that does not resolve is never dropped:
* required reference (the row cannot exist without it): the whole row is held in
  `unresolved_link` with its content and loaded by `resolve_pending` once the target arrives;
* optional reference: the row loads with the field NULL and an `unresolved_link` record
  names the missing reference, so the gap is visible and can be filled later.
Counts reconcile: read = loaded + unchanged + held + rejected.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.normalise import normalise_batch_code, normalise_product_ref, parse_datetime
from zerotrace.models import (
    Batch,
    Complaint,
    Customer,
    Delivery,
    DeliveryLine,
    ImportJob,
    Line,
    MaterialLot,
    Product,
    ProductionRun,
    QualityTest,
    Supplier,
    UnresolvedLink,
)

KINDS = ("material_lot", "production_run", "batch", "delivery", "delivery_line", "quality_test",
         "corrective_action")
REQUIRED_COLUMNS = {
    "material_lot": ["lot_code", "supplier_code"], "production_run": ["run_ref", "line_code"],
    "batch": ["product_code", "batch_code"], "delivery": ["delivery_ref", "customer_ref", "ship_date"],
    "delivery_line": ["delivery_ref", "product_code", "batch_code"],
    "quality_test": ["parameter"], "corrective_action": ["complaint_source_id"],
}
def _s(v) -> str | None:
    v = None if v is None else str(v).strip()
    return v or None
def _f(v) -> float | None:
    v = _s(v)
    return float(v) if v is not None else None
def _i(v) -> int | None:
    v = _f(v)
    return int(v) if v is not None else None
def _d(v) -> datetime | None:
    v = _s(v)
    return parse_datetime(v) if v else None
class Lookups:
    """Natural-key lookups, cached; new entities are added so later rows resolve."""
    def __init__(self, session: Session):
        self.s = session
        self.supplier = {c: i for i, c in session.execute(select(Supplier.id, Supplier.code))}
        self.line = {c: i for i, c in session.execute(select(Line.id, Line.code))}
        self.product = {c: i for i, c in session.execute(select(Product.id, Product.code))}
        self.customer = {c: i for i, c in session.execute(select(Customer.id, Customer.source_ref))}
        self.lot = {(sid, c): i for i, sid, c in session.execute(
            select(MaterialLot.id, MaterialLot.supplier_id, MaterialLot.lot_code))}
        self.run = {c: i for i, c in session.execute(select(ProductionRun.id, ProductionRun.run_ref))}
        self.batch = {(p, c): i for i, p, c in session.execute(
            select(Batch.id, Batch.product_id, Batch.batch_code))}
        self.delivery = {c: i for i, c in session.execute(select(Delivery.id, Delivery.delivery_ref))}
        self.complaint = {(sys, sid): i for i, sys, sid in session.execute(
            select(Complaint.id, Complaint.source_system, Complaint.source_id))}
        self.complaint_by_sid: dict[str, list[str]] = {}
        for (_, sid), i in self.complaint.items():
            self.complaint_by_sid.setdefault(sid, []).append(i)
    def get_product(self, code):
        return self.product.get(normalise_product_ref(code) or "")
    def get_batch(self, product_code, batch_code):
        pid = self.get_product(product_code)
        norm = normalise_batch_code(batch_code)
        return self.batch.get((pid, norm)) if pid and norm else None
    def get_lot(self, supplier_code, lot_code):
        sid = self.supplier.get(_s(supplier_code) or "")
        return self.lot.get((sid, _s(lot_code))) if sid else None
    def get_complaint(self, sid):
        ids = self.complaint_by_sid.get(_s(sid) or "", [])
        return ids[0] if len(ids) == 1 else None
@dataclass
class RelatedReport:
    job_id: str
    kind: str
    read: int = 0
    loaded: int = 0
    unchanged: int = 0
    held: int = 0                 # required reference unresolved: row stored in unresolved_link
    rejected: int = 0
    loaded_with_unresolved: int = 0   # subset of loaded: an optional reference is missing
    @property
    def reconciles(self) -> bool:
        return self.read == self.loaded + self.unchanged + self.held + self.rejected
class Hold(Exception):
    def __init__(self, field: str, ref: str | None):
        self.field, self.ref = field, ref
class Reject(Exception):
    pass
def _need(value, field: str, ref) -> str:
    if value is None:
        raise Hold(field, _s(ref))
    return value
def _load(session: Session, kind: str, r: dict, L: Lookups, system: str, job_id: str | None,
          sid: str) -> tuple[str, str | None, list[tuple[str, str | None]]]:
    """Return (status, entity_id, optional-unresolved [(field, ref)]). Raises Hold/Reject."""
    meta = {"source_system": system, "source_id": sid, "import_job_id": job_id}
    missing: list[tuple[str, str | None]] = []
    if kind == "material_lot":
        supplier = _need(L.supplier.get(_s(r.get("supplier_code")) or ""), "supplier_id", r.get("supplier_code"))
        code = _s(r.get("lot_code"))
        if (supplier, code) in L.lot:
            return "unchanged", L.lot[(supplier, code)], missing
        e = MaterialLot(lot_code=code, supplier_id=supplier, material=_s(r.get("material")),
                        received_at=_d(r.get("received_at")), change_notes=_s(r.get("change_notes")), **meta)
        session.add(e)
        session.flush()
        L.lot[(supplier, code)] = e.id
    elif kind == "production_run":
        line = _need(L.line.get(_s(r.get("line_code")) or ""), "line_id", r.get("line_code"))
        ref = _s(r.get("run_ref"))
        if ref in L.run:
            return "unchanged", L.run[ref], missing
        e = ProductionRun(run_ref=ref, line_id=line, equipment=_s(r.get("equipment")),
                          shift=_s(r.get("shift")), start=_d(r.get("start")), end=_d(r.get("end")), **meta)
        session.add(e)
        session.flush()
        L.run[ref] = e.id
    elif kind == "batch":
        pid = _need(L.get_product(r.get("product_code")), "product_id", r.get("product_code"))
        code = normalise_batch_code(_s(r.get("batch_code")))
        if code is None:
            raise Reject("blank batch code")
        if (pid, code) in L.batch:
            return "unchanged", L.batch[(pid, code)], missing
        run_ref = _s(r.get("run_ref"))
        run_id = L.run.get(run_ref) if run_ref else None
        if run_ref and run_id is None:
            missing.append(("production_run_id", run_ref))
        e = Batch(batch_code=code, raw_batch_code=_s(r.get("raw_batch_code")) or _s(r.get("batch_code")),
                  product_id=pid, production_run_id=run_id, produced_at=_d(r.get("produced_at")),
                  qty_units=_i(r.get("qty_units")), status=_s(r.get("status")) or "released", **meta)
        session.add(e)
        session.flush()
        L.batch[(pid, code)] = e.id
    elif kind == "delivery":
        cust = _need(L.customer.get(_s(r.get("customer_ref")) or ""), "customer_id", r.get("customer_ref"))
        ref = _s(r.get("delivery_ref"))
        ship = _d(r.get("ship_date"))
        if ship is None:
            raise Reject(f"unparseable ship_date {r.get('ship_date')!r}")
        if ref in L.delivery:
            return "unchanged", L.delivery[ref], missing
        e = Delivery(delivery_ref=ref, customer_id=cust, ship_date=ship, **meta)
        session.add(e)
        session.flush()
        L.delivery[ref] = e.id
    elif kind == "delivery_line":
        did = _need(L.delivery.get(_s(r.get("delivery_ref")) or ""), "delivery_id", r.get("delivery_ref"))
        bid = _need(L.get_batch(r.get("product_code"), r.get("batch_code")), "batch_id",
                    f"{r.get('product_code')}/{r.get('batch_code')}")
        if session.scalars(select(DeliveryLine.id).where(DeliveryLine.delivery_id == did,
                                                          DeliveryLine.batch_id == bid)).first():
            return "unchanged", None, missing
        e = DeliveryLine(delivery_id=did, batch_id=bid, qty=_i(r.get("qty")), value=_f(r.get("value")),
                         serial_from=_i(r.get("serial_from")), serial_to=_i(r.get("serial_to")), **meta)
        session.add(e)
        session.flush()
    elif kind == "quality_test":
        if session.scalars(select(QualityTest.id).where(
                QualityTest.source_system == system, QualityTest.source_id == sid)).first():
            return "unchanged", None, missing
        refs = {}
        for attr, ok, ref in (
                ("batch_id", L.get_batch(r.get("product_code"), r.get("batch_code")),
                 f"{r.get('product_code')}/{r.get('batch_code')}" if _s(r.get("batch_code")) else None),
                ("material_lot_id", L.get_lot(r.get("supplier_code"), r.get("lot_code")),
                 f"{r.get('supplier_code')}/{r.get('lot_code')}" if _s(r.get("lot_code")) else None),
                ("production_run_id", L.run.get(_s(r.get("run_ref")) or ""), _s(r.get("run_ref")))):
            if ref and ok is None:
                missing.append((attr, ref))
            refs[attr] = ok
        if not _s(r.get("batch_code")) and not _s(r.get("lot_code")) and not _s(r.get("run_ref")):
            raise Reject("quality test names no batch, lot or run")
        e = QualityTest(kind=_s(r.get("kind")) or "test", parameter=_s(r.get("parameter")),
                        value=_f(r.get("value")), unit=_s(r.get("unit")), spec_min=_f(r.get("spec_min")),
                        spec_max=_f(r.get("spec_max")), tested_at=_d(r.get("tested_at")),
                        context=({"serial_at": _i(r.get("serial_at"))} if _s(r.get("serial_at")) else None),
                        **refs, **meta)
        session.add(e)
        session.flush()
    elif kind == "corrective_action":
        cid = _need(L.get_complaint(r.get("complaint_source_id")), "complaint_id", r.get("complaint_source_id"))
        c = session.get(Complaint, cid)
        new = {"root_cause_text": _s(r.get("root_cause")), "corrective_action_text": _s(r.get("corrective_action"))}
        eff = (_s(r.get("effective")) or "").casefold()
        if eff in ("yes", "y", "true", "1"):
            new["action_effective"] = True
        elif eff in ("no", "n", "false", "0"):
            new["action_effective"] = False
        diff = {k: v for k, v in new.items() if v is not None and v != getattr(c, k)}
        if not diff:
            return "unchanged", cid, missing
        audit.record(session, "import", "complaint.corrective_action_import", f"complaint:{cid}",
                     {k: str(getattr(c, k)) for k in diff}, {k: str(v) for k, v in diff.items()})
        for k, v in diff.items():
            setattr(c, k, v)
        return "loaded", cid, missing
    else:
        raise ValidationFailed(f"unknown related-file kind {kind!r}")
    return "loaded", e.id, missing
def _sid(kind: str, r: dict) -> str:
    return hashlib.sha1((kind + "|" + "|".join(f"{k}={r[k]}" for k in sorted(r) if k != "scenario"))
                        .encode()).hexdigest()[:20]
def import_related(session: Session, kind: str, path: Path, *, source_system: str = "related_csv",
                   actor: str = "system") -> RelatedReport:
    """Load one related file. One transaction for the file; rejects are recorded, never silent."""
    if kind not in KINDS:
        raise ValidationFailed(f"kind must be one of {KINDS}")
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        absent = [c for c in REQUIRED_COLUMNS[kind] if c not in (rd.fieldnames or [])]
        if absent:
            raise ValidationFailed(f"required columns missing from file: {absent}", {"missing": absent})
        rows = list(rd)
    job = ImportJob(kind=f"related:{kind}", source_system=source_system, status="running",
                    params={"file": str(path)})
    session.add(job)
    session.flush()
    rep, L = RelatedReport(job.id, kind), Lookups(session)
    from zerotrace.models import ImportReject
    for n, r in enumerate(rows, start=2):
        rep.read += 1
        sid = _sid(kind, r)
        try:
            with session.begin_nested():
                status, eid, missing = _load(session, kind, r, L, source_system, job.id, sid)
                for attr, ref in missing:
                    session.add(UnresolvedLink(kind=kind, row_number=n, missing_field=attr, ref_value=ref,
                                               raw_row=dict(r), resolved_entity_id=eid,
                                               source_system=source_system, source_id=sid,
                                               import_job_id=job.id))
            if status == "loaded":
                rep.loaded += 1
                rep.loaded_with_unresolved += bool(missing)
            else:
                rep.unchanged += 1
        except Hold as h:
            session.add(UnresolvedLink(kind=kind, row_number=n, missing_field=h.field, ref_value=h.ref,
                                       raw_row=dict(r), source_system=source_system, source_id=sid,
                                       import_job_id=job.id))
            rep.held += 1
        except (Reject, ValueError) as e:
            session.add(ImportReject(import_job_id=job.id, row_number=n, reason=str(e)[:200],
                                     raw_row={k: _s(v) for k, v in r.items()}, source_system=source_system))
            rep.rejected += 1
    job.status = "done" if rep.reconciles else "failed"
    job.finished_at = datetime.now()
    job.counts = {"read": rep.read, "loaded": rep.loaded, "unchanged": rep.unchanged, "held": rep.held,
                  "rejected": rep.rejected, "loaded_with_unresolved": rep.loaded_with_unresolved}
    audit.record(session, actor, f"import.related.{kind}", f"import_job:{job.id}", None, job.counts)
    session.commit()
    return rep
def resolve_pending(session: Session, actor: str = "system") -> dict:
    """Retry every unresolved link after new reference data arrived. Held rows are loaded when
    their reference now resolves; optional references are filled on the existing row."""
    L = Lookups(session)
    done = still = 0
    for u in list(session.scalars(select(UnresolvedLink).where(UnresolvedLink.status == "unresolved"))):
        if u.resolved_entity_id is None:                      # held row
            try:
                with session.begin_nested():
                    status, eid, missing = _load(session, u.kind, u.raw_row, L, u.source_system or "related_csv",
                                                 u.import_job_id, u.source_id)
                    for attr, ref in missing:
                        session.add(UnresolvedLink(kind=u.kind, row_number=u.row_number, missing_field=attr,
                                                   ref_value=ref, raw_row=u.raw_row, resolved_entity_id=eid,
                                                   source_system=u.source_system, source_id=u.source_id,
                                                   import_job_id=u.import_job_id))
                u.status, u.resolved_entity_id = "resolved", eid
                done += 1
            except Hold as h:
                u.missing_field, u.ref_value = h.field, h.ref
                still += 1
            except (Reject, ValueError):
                still += 1
            continue
        model = {"batch": Batch, "quality_test": QualityTest}.get(u.kind)
        target = {"production_run_id": L.run.get(u.ref_value or "")}.get(u.missing_field)
        if u.kind == "quality_test" and u.missing_field == "batch_id":
            pc, _, bc = (u.ref_value or "").partition("/")
            target = L.get_batch(pc, bc)
        elif u.kind == "quality_test" and u.missing_field == "material_lot_id":
            sc, _, lc = (u.ref_value or "").partition("/")
            target = L.get_lot(sc, lc)
        if model is not None and target is not None:
            setattr(session.get(model, u.resolved_entity_id), u.missing_field, target)
            u.status = "resolved"
            done += 1
        else:
            still += 1
    audit.record(session, actor, "import.resolve_pending", "unresolved_link", None,
                 {"resolved": done, "still_unresolved": still})
    session.commit()
    return {"resolved": done, "still_unresolved": still}
