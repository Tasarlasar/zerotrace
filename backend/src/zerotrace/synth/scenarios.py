"""Scenario 1 (TRD 14.2) and scenario 2 (TRD 14.3) reference data, replay lists, expected results.

Reference data (batches, deliveries, lots, tests, change notice) is written into the normal
CSV files with scenario tags 's1' / 's2'. Complaints are NOT in complaints.csv: they are
ordered replay lists (`s1_replay.json`, `s2_replay.json`) so the demo and tests feed them
one at a time. The truth the system must not know (true batch of the blank-batch complaint,
serial-to-time mapping) lives only in `expected_*.json`.
"""
from __future__ import annotations

import bisect
import random
from datetime import datetime, timedelta

from zerotrace.synth.generator import CATEGORY_MIX, FAMILY_TESTS, FMT, Dataset, _fmt
from zerotrace.synth.textgen import make_text

S1_COMPLAINTS = [
    # id, offset from D, customer, product, batch, text
    ("C-S1-1", timedelta(hours=8), "A", "X", "B401", "Translucent particles appear after mixing"),
    ("C-S1-2", timedelta(hours=15, minutes=30), "B", "X", "B402",
     "Unusual residue in prepared product"),
    ("C-S1-3", timedelta(days=1, hours=9, minutes=10), "C", "Y", "B205",
     "Small particles appear after adding water"),
    ("C-S1-4", timedelta(days=1, hours=14, minutes=45), "D", "X", "", "Product appears cloudy"),
    ("C-S1-5", timedelta(days=2, hours=10, minutes=20), "E", "Y", "B206",
     "Unusual texture after preparation"),
]
S2_CAPPER_WINDOW = ("14:02", "14:41")
S2_SERIAL_WINDOW = (4410, 4730)
S2_PRODUCTION_DAY_OFFSET = -20  # days from D


class _B:
    """Small helper that appends tagged scenario rows."""

    def __init__(self, ds: Dataset, tag: str):
        self.ds, self.tag = ds, tag
        self.unit_value = {r["code"]: float(r["unit_value"]) for r in ds.tables["products"]}
        self.family = {r["code"]: r["family"] for r in ds.tables["products"]}
        self.d_seq = 0

    def customer(self, ref: str, name: str) -> None:
        self.ds.tables["customers"].append({
            "source_ref": ref, "name": name, "region": "Central",
            "contact": f"{ref.lower()}@scenario.example", "segment": "wholesale",
            "scenario": self.tag})

    def lot(self, code, supplier, material, received, notes="") -> None:
        self.ds.tables["lots"].append({
            "lot_code": code, "supplier_code": supplier, "material": material,
            "received_at": _fmt(received), "change_notes": notes, "scenario": self.tag})

    def run(self, ref, line, shift, start, end, equipment, lots) -> None:
        self.ds.tables["runs"].append({
            "run_ref": ref, "line_code": line, "equipment": equipment, "shift": shift,
            "start": _fmt(start), "end": _fmt(end), "scenario": self.tag})
        for lot_code, supplier, qty in lots:
            self.ds.tables["run_materials"].append({
                "run_ref": ref, "lot_code": lot_code, "supplier_code": supplier, "qty": qty,
                "scenario": self.tag})

    def batch(self, product, code, run, produced, qty, serials=None) -> None:
        self.ds.tables["batches"].append({
            "product_code": product, "batch_code": code, "raw_batch_code": code,
            "run_ref": run, "produced_at": _fmt(produced), "qty_units": qty,
            "status": "released", "scenario": self.tag})
        if serials:
            self.ds.tables["serial_ranges"].append({
                "product_code": product, "batch_code": code, "prefix": "Z-",
                "serial_from": serials[0], "serial_to": serials[1], "scenario": self.tag})
        # routine in-spec lab results (no residue test exists: incoming inspection lacks it)
        for name, unit, lo, hi in FAMILY_TESTS[self.family[product]][:2]:
            self.ds.tables["quality_tests"].append({
                "kind": "test", "product_code": product, "batch_code": code, "lot_code": "",
                "supplier_code": "", "run_ref": "", "parameter": name,
                "value": round((lo + hi) / 2, 3), "unit": unit, "spec_min": lo, "spec_max": hi,
                "tested_at": _fmt(produced), "scenario": self.tag})

    def deliver(self, cust, ship, product, batch, qty, serials=None) -> str:
        self.d_seq += 1
        ref = f"D-{self.tag.upper()}-{self.d_seq:03d}"
        self.ds.tables["deliveries"].append({
            "delivery_ref": ref, "customer_ref": cust, "ship_date": _fmt(ship),
            "scenario": self.tag})
        self.ds.tables["delivery_lines"].append({
            "delivery_ref": ref, "product_code": product, "batch_code": batch, "qty": qty,
            "value": round(qty * self.unit_value[product], 2),
            "serial_from": serials[0] if serials else "",
            "serial_to": serials[1] if serials else "", "scenario": self.tag})
        return ref


def _background_lot(ds: Dataset, before: datetime, exclude_supplier: str, skip: int = 0) -> dict:
    lots, ts = ds.ctx["lots"], ds.ctx["lot_ts"]
    i = bisect.bisect_right(ts, before) - 1 - skip
    while lots[i]["supplier_code"] == exclude_supplier:
        i -= 1
    return lots[i]


def _replay_entry(sid, at, cust, product, batch, serial, text, channel="email") -> dict:
    return {"source_id": sid, "received_at": _fmt(at), "customer_ref": cust,
            "product_ref": product, "batch_text": batch, "serial_text": serial,
            "text": text, "channel": channel}


def _scenario1(ds: Dataset, rng: random.Random) -> None:
    D = ds.params.demo
    b = _B(ds, "s1")
    for letter in "ABCDE":
        b.customer(f"CUST-S1-{letter}", f"Scenario 1 Customer {letter}")
    b.customer("CUST-S1-N1", "Scenario 1 Control Customer N1")
    b.customer("CUST-S1-N2", "Scenario 1 Control Customer N2")
    ds.tables["supplier_changes"].append({
        "supplier_code": "S-07", "material": "processing aid PA-7", "notice_ref": "SCN-S07-0031",
        "effective_date": _fmt(D - timedelta(days=42)),
        "description": "Supplier changed manufacturing route of PA-7. Incoming inspection "
                       "specification unchanged.", "scenario": "s1"})
    b.lot("L-7701", "S-07", "processing aid PA-7", D - timedelta(days=40))
    other1 = _background_lot(ds, D - timedelta(days=30), "S-07")
    other2 = _background_lot(ds, D - timedelta(days=30), "S-07", skip=3)
    t1, t2 = D - timedelta(days=25) + timedelta(hours=8), D - timedelta(days=24) + timedelta(hours=8)
    b.run("R-L1-0912", "L1", "A", t1, t1 + timedelta(hours=8), "L1-FILLER-1",
          [("L-7701", "S-07", 200), (other1["lot_code"], other1["supplier_code"], 150)])
    b.run("R-L2-0455", "L2", "A", t2, t2 + timedelta(hours=8), "L2-FILLER-1",
          [("L-7701", "S-07", 180), (other2["lot_code"], other2["supplier_code"], 120)])
    b.batch("X", "B401", "R-L1-0912", t1 + timedelta(hours=2), 1200)
    b.batch("X", "B402", "R-L1-0912", t1 + timedelta(hours=5), 1200)
    b.batch("Y", "B205", "R-L2-0455", t2 + timedelta(hours=2), 1000)
    b.batch("Y", "B206", "R-L2-0455", t2 + timedelta(hours=5), 1000)
    # customer D history: B402 at D-10, B380 at D-45 (B380 is not in the L-7701 trace)
    t380 = D - timedelta(days=60) + timedelta(hours=8)
    other3 = _background_lot(ds, D - timedelta(days=65), "S-07")
    b.run("R-L1-0880", "L1", "A", t380, t380 + timedelta(hours=8), "L1-FILLER-1",
          [(other3["lot_code"], other3["supplier_code"], 150)])
    b.batch("X", "B380", "R-L1-0880", t380 + timedelta(hours=2), 1000)
    # negative controls
    t395 = D - timedelta(days=30) + timedelta(hours=8)
    b.run("R-L1-0899", "L1", "A", t395, t395 + timedelta(hours=8), "L1-FILLER-1",
          [(other3["lot_code"], other3["supplier_code"], 150)])
    b.batch("X", "B395", "R-L1-0899", t395 + timedelta(hours=2), 800)
    t300 = D - timedelta(days=30) + timedelta(hours=13)
    b.run("R-L3-1190", "L3", "B", t300, t300 + timedelta(hours=6), "L3-FILLER-1",
          [(other1["lot_code"], other1["supplier_code"], 100)])
    b.batch("Z", "B300", "R-L3-1190", t300 + timedelta(hours=1), 700, serials=(2000, 2699))
    # deliveries: only the named customers receive scenario batches
    d = timedelta
    b.deliver("CUST-S1-A", D - d(days=18), "X", "B401", 200)
    b.deliver("CUST-S1-B", D - d(days=17), "X", "B402", 200)
    b.deliver("CUST-S1-D", D - d(days=10), "X", "B402", 150)
    b.deliver("CUST-S1-D", D - d(days=45), "X", "B380", 100)
    b.deliver("CUST-S1-C", D - d(days=16), "Y", "B205", 200)
    b.deliver("CUST-S1-E", D - d(days=15), "Y", "B206", 200)
    b.deliver("CUST-S1-N2", D - d(days=27), "X", "B395", 150)
    b.deliver("CUST-S1-N1", D - d(days=20), "Z", "B300", 100, serials=(2000, 2099))

    replay = []
    for sid, off, cust, prod, batch, text in S1_COMPLAINTS:
        replay.append(_replay_entry(sid, D + off, f"CUST-S1-{cust}", prod, batch, "", text))
    replay.append(_replay_entry("C-S1-NC1", D + timedelta(days=1, hours=8, minutes=30),
                                "CUST-S1-N1", "Z", "B300", "", "Bottle contents look cloudy"))
    replay.append(_replay_entry("C-S1-NC2", D - timedelta(days=14) + timedelta(hours=10), "CUST-S1-N2",
                                "X", "B395", "", "Carton corners crushed and pack torn open"))
    # 30 unrelated background complaints in the same week (products other than X, Y, Z)
    batches, lines = ds.ctx["batches"], ds.ctx["batch_lines"]
    cats = list(CATEGORY_MIX)
    made = 0
    while made < 30:
        t = D - timedelta(days=3) + timedelta(seconds=rng.randrange(0, 6 * 86400))
        bi = rng.randrange(len(batches))
        bt = batches[bi]
        if bt["product_code"] in ("X", "Y", "Z"):
            continue
        pt = datetime.strptime(bt["produced_at"], FMT)
        valid = [x for x in lines[bi] if x[0] <= t - timedelta(days=1)]
        if not valid or not (t - timedelta(days=200) <= pt <= t - timedelta(days=3)):
            continue
        made += 1
        cat = rng.choices(cats, [CATEGORY_MIX[k] for k in cats])[0]
        replay.append(_replay_entry(
            f"C-S1-BG-{made:02d}", t.replace(microsecond=0), rng.choice(valid)[1],
            bt["product_code"], bt["raw_batch_code"] if rng.random() < 0.7 else "", "",
            make_text(rng, cat, ds.ctx["prod_names"][bt["product_code"]])))
    replay.sort(key=lambda r: (r["received_at"], r["source_id"]))
    ds.replay["s1"] = replay

    ds.expected["s1"] = {
        "scenario": "s1", "demo_day": _fmt(D),
        "incident_members": [c[0] for c in S1_COMPLAINTS],
        "pending_batch_member": "C-S1-4",
        "negative_controls": ["C-S1-NC1", "C-S1-NC2"],
        "negative_control_watch_link_allowed": ["C-S1-NC1"],
        "background_complaints": [r["source_id"] for r in replay if "-BG-" in r["source_id"]],
        "shared_upstream": {"supplier": "S-07", "lot": "L-7701",
                            "runs": ["R-L1-0912", "R-L2-0455"],
                            "change_notice": "SCN-S07-0031"},
        "forward_trace_from_lot": {
            "batches": [["X", "B401"], ["X", "B402"], ["Y", "B205"], ["Y", "B206"]],
            "customers": ["CUST-S1-A", "CUST-S1-B", "CUST-S1-C", "CUST-S1-D", "CUST-S1-E"]},
        "confirmed_batches_by_complaint": {
            "C-S1-1": ["X", "B401"], "C-S1-2": ["X", "B402"],
            "C-S1-3": ["Y", "B205"], "C-S1-5": ["Y", "B206"]},
        "C-S1-4": {"ground_truth_batch": ["X", "B402"],
                   "candidates_ranked": [["X", "B402"], ["X", "B380"]],
                   "unverified_candidates": [["X", "B380"]],
                   "must_stay_unconfirmed_until_human": True},
        "containment_recommendation": {
            "batches": [["X", "B401"], ["X", "B402"], ["Y", "B205"], ["Y", "B206"]],
            "lots": ["L-7701"], "requires": "QM approval"},
        "acceptance": {
            "AT-S1-01": "Novel flag or low-confidence review flag after C-S1-1 and C-S1-2; nearest neighbour distances shown",
            "AT-S1-02": "Incident with C-S1-1,2 after 2nd complaint or incl. C-S1-3 after 3rd; all five by the 5th (C-S1-4 pending batch)",
            "AT-S1-03": "Link X-Y cites lot L-7701, supplier S-07, time window, text similarity with weights",
            "AT-S1-04": "NC1 (watch link only allowed), NC2 and 30 background complaints are not members",
            "AT-S1-05": "Forward trace from L-7701 = B401,B402,B205,B206 + customers A,B,C,D,E; B380 unverified",
            "AT-S1-06": "C-S1-4 stays unconfirmed until QI confirms; ranked B402 then B380; auto-confirm fails",
            "AT-S1-07": "Check plan has supplier change-control and material lot checks in first 5; equipment and packaging as competing hypotheses",
            "AT-S1-08": "Hypotheses separate objects; supplier hypothesis Verified only after change notice + lab result + QM verification",
            "AT-S1-09": "Containment recommendation for B401,B402,B205,B206,L-7701 awaits QM approval; no external write",
            "AT-S1-10": "Customers A-E each have Tier 1 proposal not asserting a cause; none sent without approval",
            "AT-S1-11": "After closure a residue-test check is queued for QM approval; later 'grit in the drink mix' retrieves incident in top 3",
            "AT-S1-12": "Risk band High or Critical with U shown separately and gap list incl. C-S1-4 missing batch"},
    }


def _scenario2(ds: Dataset, rng: random.Random) -> None:
    D = ds.params.demo
    b = _B(ds, "s2")
    prod_day = (D + timedelta(days=S2_PRODUCTION_DAY_OFFSET)).replace(hour=0, minute=0)
    names = {}
    for letter in "FGHIJ":
        ref = f"CUST-S2-{letter}"
        b.customer(ref, f"Scenario 2 Customer {letter}")
        names[letter] = ref
    extra = []
    for k in range(1, 13):
        ref = f"CUST-S2-X{k:02d}"
        b.customer(ref, f"Scenario 2 Bystander {k:02d}")
        extra.append(ref)
    bulk = []
    for k in range(1, 11):
        ref = f"CUST-S2-B{k:02d}"
        b.customer(ref, f"Scenario 2 Bulk Customer {k:02d}")
        bulk.append(ref)

    cap_lot = {"lot_code": "L-3302", "supplier": "S-03"}
    b.lot("L-3302", "S-03", "closure caps", D - timedelta(days=50))
    b.lot("L-3301", "S-05", "bottles", D - timedelta(days=48))
    start = prod_day + timedelta(hours=13)
    end = prod_day + timedelta(hours=15, minutes=30)
    b.run("R-L3-1207", "L3", "B", start, end, "L3-CAPPER-4",
          [(cap_lot["lot_code"], "S-03", 1000), ("L-3301", "S-05", 1000)])
    b.batch("Z", "B310", "R-L3-1207", start, 1000, serials=(4000, 4999))
    # earlier batch, different run and line (negative control)
    t290 = D - timedelta(days=70) + timedelta(hours=8)
    lot290 = _background_lot(ds, t290 - timedelta(days=5), "S-07")
    b.run("R-L4-0771", "L4", "A", t290, t290 + timedelta(hours=8), "L4-FILLER-1",
          [(lot290["lot_code"], lot290["supplier_code"], 600)])
    b.batch("Z", "B290", "R-L4-0771", t290, 1000, serials=(1000, 1999))

    # capper torque log: 1/min, heads 1-4; head 4 is below LSL 14:02-14:41
    lo_s, hi_s = S2_CAPPER_WINDOW
    t_lo = prod_day.replace(hour=int(lo_s[:2]), minute=int(lo_s[3:]))
    t_hi = prod_day.replace(hour=int(hi_s[:2]), minute=int(hi_s[3:]))
    # capper unit counter: the log records which serial was being capped at each minute. It is
    # piecewise linear through the generator's known anchors (the system reads it, never derives it).
    anchors = [(start, 4000), (t_lo, S2_SERIAL_WINDOW[0]), (t_hi, S2_SERIAL_WINDOW[1]), (end, 4999)]

    def serial_at(ts: datetime) -> int:
        for (t0, n0), (t1, n1) in zip(anchors, anchors[1:], strict=False):
            if t0 <= ts <= t1:
                return round(n0 + (n1 - n0) * (ts - t0) / (t1 - t0))
        return anchors[-1][1]

    t = start
    while t <= end:
        for head in (1, 2, 3, 4):
            low = head == 4 and t_lo <= t <= t_hi
            val = rng.gauss(1.0, 0.05) if low else rng.gauss(1.5, 0.05)
            ds.tables["quality_tests"].append({
                "kind": "process_parameter", "product_code": "", "batch_code": "",
                "lot_code": "", "supplier_code": "", "run_ref": "R-L3-1207",
                "parameter": f"capper_head_{head}_torque", "value": round(val, 3),
                "unit": "N.m", "spec_min": 1.2, "spec_max": 1.8, "tested_at": _fmt(t),
                "serial_at": serial_at(t), "scenario": "s2"})
        t += timedelta(minutes=1)

    # B310 deliveries by serial range. Window 4410-4730 split into 16 customers.
    s_lo, s_hi = S2_SERIAL_WINDOW
    chunks = [(s_lo + 20 * i, s_lo + 20 * i + 19) for i in range(15)] + [(s_lo + 300, s_hi)]
    complaining = {0: names["F"], 6: names["I"], 9: names["G"], 14: names["H"]}
    bystanders = iter(extra)
    ship = D - timedelta(days=14)
    window_customers = []
    for i, (a, z) in enumerate(chunks):
        cust = complaining.get(i) or next(bystanders)
        window_customers.append(cust)
        b.deliver(cust, ship + timedelta(days=i % 5, hours=9), "Z", "B310", z - a + 1, (a, z))
    outside = [(4000, 4136), (4137, 4272), (4273, 4409), (4731, 4820), (4821, 4910), (4911, 4999)]
    for k, (a, z) in enumerate(outside):
        b.deliver(bulk[k], ship + timedelta(days=k % 4, hours=10), "Z", "B310", z - a + 1, (a, z))
    for cust, (a, z) in zip(bulk[6:9], [(1000, 1099), (1300, 1699), (1700, 1999)], strict=True):
        b.deliver(cust, D - timedelta(days=60), "Z", "B290", z - a + 1, (a, z))
    b.deliver(names["J"], D - timedelta(days=62), "Z", "B290", 200, (1100, 1299))

    texts = [
        ("C-S2-1", timedelta(days=10, hours=9), "F", "B310", "Z-004412", "Cap loose, leaked in the box"),
        ("C-S2-2", timedelta(days=12, hours=11, minutes=15), "G", "B310", "4590",
         "Bottle leaking from the top"),
        ("C-S2-3", timedelta(days=14, hours=16, minutes=40), "H", "B310", "Z-004701",
         "Seal not tight, liquid on arrival"),
        ("C-S2-4", timedelta(days=15, hours=10, minutes=5), "I", "B310", "", "Leaking when opened"),
        ("C-S2-N", timedelta(days=11, hours=9), "J", "B290", "1200", "Leaking bottle"),
    ]
    replay = [_replay_entry(sid, D + off, names[c], "Z", batch, serial, text, "phone")
              for sid, off, c, batch, serial, text in texts]
    ds.replay["s2"] = sorted(replay, key=lambda r: r["received_at"])

    window_extra = [c for c in window_customers if c in extra]
    ds.expected["s2"] = {
        "scenario": "s2", "demo_day": _fmt(D),
        "incident_members": ["C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4"],
        "negative_controls": ["C-S2-N"],
        "run": "R-L3-1207", "line": "L3", "shift": "B", "batch": ["Z", "B310"],
        "batch_serials": [4000, 4999],
        "complaint_suspect_range": [4412, 4701],
        "log_widened_potential_range": [4410, 4730],
        "capper_log": {"parameter": "capper_head_4_torque", "spec_min": 1.2,
                       "date": prod_day.strftime("%Y-%m-%d"),
                       "below_spec_window": [S2_CAPPER_WINDOW[0], S2_CAPPER_WINDOW[1]]},
        "generator_only_serial_time_mapping": {
            "note": "Known to the generator only. The system must derive the range from "
                    "complaints and the torque log.",
            "serial_4410_at": "14:02", "serial_4730_at": "14:41"},
        "units_outside_range_status": "unverified",
        "proactive_outreach_customers": window_extra,
        "complaining_customers_in_range": [names["F"], names["G"], names["H"], names["I"]],
        "C-S2-4": {"serial_unconfirmed": True, "batch": ["Z", "B310"]},
        "recurring_checklist_item": "capper head torque verification after changeover",
        "acceptance": {
            "AT-S2-01": "C-S2-1..3 grouped after 2nd/3rd; single-line domain; C-S2-N not a member",
            "AT-S2-02": "Suspect range 4412-4701, widened to 4410-4730 as potential with torque log; rest of B310 unverified",
            "AT-S2-03": "Top 3 checks: capper torque/parameter logs, Line 3 changeover and maintenance, cap/closure lot; supplier change-control ranked lower than scenario 1",
            "AT-S2-04": "12 customers in range without complaint get R-040 proactive drafts awaiting approval; none auto-sent",
            "AT-S2-05": "C-S2-4 attached via batch and text similarity with 'serial unconfirmed' gap",
            "AT-S2-06": "After closure, Line 3 checklist includes capper head torque verification citing the incident; QM approves",
            "AT-S2-07": "Both scenarios loaded: two separate incidents with no shared members"},
    }


def add_scenarios(ds: Dataset) -> None:
    rng = random.Random(ds.params.seed * 7919 + 1)
    _scenario1(ds, rng)
    _scenario2(ds, rng)
