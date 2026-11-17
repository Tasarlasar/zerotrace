"""Impact scoping for an incident (FR-032, FR-034, FR-037; TRD 5.4 step 5).

Statuses: confirmed = backed by a source record that states it (customer-stated batch or human
confirmation); potential = inferred downstream or from a pending batch; unverified = only a
candidate that nothing else supports. `potential` and `unverified` never enter confirmed
totals. Every row lists its basis (source record references). Hypotheses are not stored here.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from zerotrace.correlation.incidents import incident_members
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintBatchLink,
    Customer,
    Evidence,
    IncidentScope,
    MaterialLot,
    Product,
    Supplier,
)
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace import genealogy as gen
from zerotrace.trace.serials import suspect_range

RANK = {"confirmed": 3, "potential": 2, "unverified": 1}


def _best(cur: str | None, new: str) -> str:
    return new if cur is None or RANK[new] > RANK[cur] else cur


def build_scope(session: Session, incident_id: str) -> dict:
    """Recompute the derived incident_scope rows and return them with gaps."""
    members = incident_members(session, incident_id)
    complaints = {m.complaint_id: session.get(Complaint, m.complaint_id) for m in members}
    pending = {m.complaint_id for m in members if m.membership == "pending_batch"}

    firm_by_c: dict[str, list[str]] = {cid: bc.firm_batch_ids(session, cid) for cid in complaints}
    firm_basis: dict[str, list[str]] = defaultdict(list)
    for cid, bids in firm_by_c.items():
        for b in bids:
            firm_basis[b].append(f"complaint:{cid}")
    cand_by_batch: dict[str, list[dict]] = defaultdict(list)
    for cid in complaints:
        if firm_by_c[cid]:
            continue
        for lk in bc.candidate_links(session, cid):
            cand_by_batch[lk.batch_id].append({"complaint": cid, "link": lk.id, "score": lk.score})

    rows: list[dict] = []

    def add(etype: str, eid: str, status: str, basis: dict) -> None:
        rows.append({"entity_type": etype, "entity_id": eid, "impact_status": status, "basis": basis})

    for cid, c in complaints.items():
        add("complaint", cid, "confirmed" if firm_by_c[cid] else "potential",
            {"source_id": c.source_id, "pending_batch": cid in pending,
             "basis": [f"complaint:{cid}"]})

    batch_status: dict[str, str] = {}
    for b in firm_basis:
        batch_status[b] = "confirmed"
    for b in cand_by_batch:
        batch_status.setdefault(b, "unverified")

    # suspect upstream: lots shared by several firm batches; only the highest coverage leads
    firm_batches = list(firm_basis)
    lot_cov: dict[str, set[str]] = defaultdict(set)
    lot_codes: dict[str, str] = {}
    sup_of_lot: dict[str, str] = {}
    runs: dict[str, str] = {}
    for b in firm_batches:
        up = gen.upstream_profile(session, b)
        for lid, code in up["lots"].items():
            lot_cov[lid].add(b)
            lot_codes[lid] = code
        for sid, code in up["suppliers"].items():
            sup_of_lot[sid] = code
        if up["run"]:
            runs[up["run"][0]] = up["run"][1]
    ranked = sorted(lot_cov.items(), key=lambda kv: -len(kv[1]))
    lead_cov = len(ranked[0][1]) if ranked else 0
    lead_lots = [lid for lid, bs in ranked if len(bs) == lead_cov and lead_cov >= 2]
    for lid, bs in ranked:
        if len(bs) < 2:
            continue
        lot = session.get(MaterialLot, lid)
        add("material_lot", lid, "potential" if lid in lead_lots else "unverified",
            {"lot_code": lot_codes[lid], "coverage": f"{len(bs)}/{len(firm_batches)} batches",
             "lead_suspect": lid in lead_lots, "supplier_id": lot.supplier_id,
             "basis": [f"material_lot:{lid}"] + [f"batch:{b}" for b in sorted(bs)],
             "note": "hypothesis about origin, not a verified cause"})
        if lid in lead_lots:
            sup = session.get(Supplier, lot.supplier_id)
            add("supplier", sup.id, "potential",
                {"supplier_code": sup.code, "via_lot": lot_codes[lid],
                 "basis": [f"material_lot:{lid}", f"supplier:{sup.id}"]})
    for rid, ref in runs.items():
        add("production_run", rid, "potential", {"run_ref": ref, "basis": [f"production_run:{rid}"]})

    forward: dict = {"batches": [], "deliveries": [], "customers": {}}
    for lid in lead_lots:
        f = gen.forward_from_lot(session, lid)
        forward["batches"] += f["batches"]
        for b in f["batches"]:
            batch_status.setdefault(b["batch_id"], "potential")
    for bid, st in batch_status.items():
        basis = {"basis": firm_basis.get(bid, []) or [f"batch:{bid}"]}
        if st == "unverified":
            basis["candidate_for"] = cand_by_batch[bid]
            basis["basis"] = [f"complaint_batch_link:{x['link']}" for x in cand_by_batch[bid]]
        elif st == "potential":
            basis["via"] = "downstream of lead suspect lot " + ", ".join(lot_codes.get(x, x) for x in lead_lots)
        b = session.get(Batch, bid)
        basis["batch_code"] = b.batch_code
        basis["product_id"] = b.product_id
        add("batch", bid, st, basis)

    # serial ranges (FR-034). A process-log window attached as evidence by a person widens the
    # potential range; everything outside it stays unverified, never cleared.
    log_windows = [e for e in session.scalars(select(Evidence).where(
        Evidence.incident_id == incident_id, Evidence.source_kind == "process_log"))
        if (e.data or {}).get("serial_from") is not None]
    serial_info = []
    for bid in firm_batches:
        cs = [complaints[c] for c, bs in firm_by_c.items() if bid in bs]
        sr = suspect_range(session, bid, cs)
        if sr:
            wins = [e for e in log_windows if e.data.get("run_id") == sr["run_id"]]
            sr["potential_from"] = min([sr["from"]] + [e.data["serial_from"] for e in wins])
            sr["potential_to"] = max([sr["to"]] + [e.data["serial_to"] for e in wins])
            sr["widened_by"] = [e.id for e in wins]
            serial_info.append(sr)
            pf, pt = sr["potential_from"], sr["potential_to"]
            note = ("min..max of customer-reported serials; units outside stay unverified" if not wins else
                    "complaint serials widened by the attached process-log window; units outside stay unverified")
            add("serial_range", bid, "potential",
                {**sr, "complaint_from": sr["from"], "complaint_to": sr["to"], "from": pf, "to": pt,
                 "basis": sr["basis"] + [f"evidence:{e.id}" for e in wins], "note": note})
            lo, hi = sr["batch_range"]
            if pf > lo:
                add("serial_range", bid, "unverified", {"from": lo, "to": pf - 1,
                                                         "batch_code": sr["batch_code"],
                                                         "basis": [f"batch:{bid}"]})
            if pt < hi:
                add("serial_range", bid, "unverified", {"from": pt + 1, "to": hi,
                                                         "batch_code": sr["batch_code"],
                                                         "basis": [f"batch:{bid}"]})

    # deliveries and customers
    fwd = gen.forward_from_batches(session, list(batch_status))
    complaint_customers = {c.customer_id: cid for cid, c in complaints.items() if c.customer_id}
    cust_status: dict[str, str] = {}
    exposure: Counter = Counter()
    for d in fwd["deliveries"]:
        bst = batch_status[d["batch_id"]]
        cid = complaint_customers.get(d["customer_id"])
        complained_on_it = cid is not None and d["batch_id"] in firm_by_c.get(cid, [])
        dst = "confirmed" if complained_on_it else ("potential" if bst in ("confirmed", "potential")
                                                    else "unverified")
        sr = next((x for x in serial_info if x["batch_id"] == d["batch_id"]), None)
        if sr and d["serial_from"] is not None and not complained_on_it and (
                d["serial_to"] < sr["potential_from"] or d["serial_from"] > sr["potential_to"]):
            dst = "unverified"          # outside the suspect serial range: not cleared, not implicated
        add("delivery", d["delivery_line_id"], dst,
            {"delivery_ref": d["delivery_ref"], "customer_ref": d["customer_ref"],
             "batch_code": d["batch_code"], "qty": d["qty"], "serial_from": d["serial_from"],
             "serial_to": d["serial_to"], "basis": d["basis"]})
        cust_status[d["customer_id"]] = _best(cust_status.get(d["customer_id"]), dst)
        exposure[dst] += d["qty"] or 0
    for cust_id, st in cust_status.items():
        cid = complaint_customers.get(cust_id)
        if st == "confirmed" and cid in pending:   # complained, but batch not confirmed
            st = "potential"
        cust = session.get(Customer, cust_id)
        add("customer", cust_id, st, {"customer_ref": cust.source_ref,
                                      "basis": fwd["customers"][cust_id]["basis"]})

    gaps = find_gaps(session, incident_id, complaints, firm_by_c)
    session.execute(delete(IncidentScope).where(IncidentScope.incident_id == incident_id))
    for r in rows:
        session.add(IncidentScope(incident_id=incident_id, **r))
    session.flush()
    totals = Counter()
    for r in rows:
        totals[(r["entity_type"], r["impact_status"])] += 1
    return {"incident_id": incident_id, "rows": rows, "gaps": gaps,
            "lead_suspect_lots": [lot_codes[x] for x in lead_lots],
            "serial_ranges": serial_info,
            "units_exposed": {"confirmed": exposure["confirmed"], "potential": exposure["potential"],
                              "unverified": exposure["unverified"]},
            "counts": {f"{a}:{b}": n for (a, b), n in sorted(totals.items())}}


def scope_entities(session: Session, incident_id: str, entity_type: str,
                   status: str | None = None) -> list[IncidentScope]:
    q = select(IncidentScope).where(IncidentScope.incident_id == incident_id,
                                    IncidentScope.entity_type == entity_type)
    if status:
        q = q.where(IncidentScope.impact_status == status)
    return list(session.scalars(q))


def find_gaps(session: Session, incident_id: str, complaints: dict[str, Complaint],
              firm_by_c: dict[str, list[str]]) -> list[dict]:
    """Traceability gaps with a suggested data request (FR-037)."""
    gaps = []
    for cid, c in complaints.items():
        if c.product_id is None or c.customer_id is None:
            gaps.append({"kind": "unresolved_reference", "complaint": c.source_id,
                         "why": "product or customer not resolved, so deliveries cannot be matched",
                         "request": {"who": "data admin", "what": "resolve the entity alias"}})
        if not firm_by_c[cid]:
            cands = bc.candidate_links(session, cid)
            if cands:
                gaps.append({"kind": "batch_unconfirmed", "complaint": c.source_id,
                             "why": f"{len(cands)} candidate batch(es), none confirmed",
                             "candidates": [{"batch_id": x.batch_id, "score": x.score} for x in cands],
                             "request": {"who": "customer service / QI",
                                         "what": f"ask the customer for the batch code printed on the pack "
                                                 f"for complaint {c.source_id}, then confirm a candidate"}})
            else:
                gaps.append({"kind": "no_candidate_batch", "complaint": c.source_id,
                             "why": "no delivery of this product to this customer in the window",
                             "request": {"who": "logistics",
                                         "what": f"delivery records for customer of {c.source_id}"}})
        elif c.reported_batch_text and not c.reported_serial_text:
            prod = session.get(Product, c.product_id)
            if prod is not None and prod.carries_serials:
                gaps.append({"kind": "serial_unconfirmed", "complaint": c.source_id,
                             "why": "product carries serials but the complaint has none",
                             "request": {"who": "customer service",
                                         "what": f"ask the customer for the serial number ({c.source_id})"}})
        for bid in firm_by_c[cid]:
            g = gen.backward(session, bid)
            for x in g["gaps"]:
                gaps.append({"kind": "genealogy_gap", "complaint": c.source_id, "why": x["gap"],
                             "ref": x["ref"], "request": {"who": "production planning",
                                                         "what": "run and material lot records"}})
    return gaps


def link_audit_rows(session: Session, complaint_id: str) -> list[ComplaintBatchLink]:
    return list(session.scalars(select(ComplaintBatchLink).where(
        ComplaintBatchLink.complaint_id == complaint_id)))
