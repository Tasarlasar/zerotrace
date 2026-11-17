"""Deterministic synthetic background dataset (TRD 14.1).

Same seed and parameters give byte-identical files. Ground truth (true batch for every
complaint, true category, which labels are noisy) is written to ground_truth.json and is
never loaded into the application database.
"""
from __future__ import annotations

import bisect
import csv
import hashlib
import json
import math
import random
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from zerotrace.ingestion.normalise import normalise_batch_code
from zerotrace.synth.textgen import CATEGORIES, CATEGORY_MIX, make_text

DEMO_DAY = datetime(2025, 6, 2)
FMT = "%Y-%m-%d %H:%M:%S"

FIELDS: dict[str, list[str]] = {
    "products": ["code", "name", "family", "pack_type", "unit_value", "carries_serials",
                 "primary_line", "scenario"],
    "lines": ["code", "name", "scenario"],
    "suppliers": ["code", "name", "material", "scenario"],
    "supplier_changes": ["supplier_code", "material", "notice_ref", "effective_date",
                         "description", "scenario"],
    "customers": ["source_ref", "name", "region", "contact", "segment", "scenario"],
    "lots": ["lot_code", "supplier_code", "material", "received_at", "change_notes", "scenario"],
    "runs": ["run_ref", "line_code", "equipment", "shift", "start", "end", "scenario"],
    "run_materials": ["run_ref", "lot_code", "supplier_code", "qty", "scenario"],
    "batches": ["product_code", "batch_code", "raw_batch_code", "run_ref", "produced_at",
                "qty_units", "status", "scenario"],
    "serial_ranges": ["product_code", "batch_code", "prefix", "serial_from", "serial_to",
                      "scenario"],
    "deliveries": ["delivery_ref", "customer_ref", "ship_date", "scenario"],
    "delivery_lines": ["delivery_ref", "product_code", "batch_code", "qty", "value",
                       "serial_from", "serial_to", "scenario"],
    "quality_tests": ["kind", "product_code", "batch_code", "lot_code", "supplier_code",
                      "run_ref", "parameter", "value", "unit", "spec_min", "spec_max",
                      "tested_at", "serial_at", "scenario"],
    "complaints": ["source_id", "received_at", "customer_ref", "product_ref", "batch_text",
                   "serial_text", "channel", "severity_reported", "category_label",
                   "description", "scenario"],
    "corrective_actions": ["complaint_source_id", "root_cause", "corrective_action",
                           "effective", "scenario"],
    "units_shipped": ["product_code", "period", "units"],
}
FILES = {k: f"{k}.csv" for k in FIELDS}

FAMILIES = ["Dry mixes", "Bottled liquids", "Sauces", "Snacks", "Supplements", "Bakery"]
REGIONS = ["North", "South", "East", "West", "Central", "Export"]
SEGMENTS = ["retail", "wholesale", "food service", "industrial"]
CHANNELS = ["email", "phone", "web", "letter", "sales rep"]
SHIFTS = ["A", "B", "C"]

LEGACY_LABELS = {
    "product_quality_deviation": ["Quality deviation", "QUALITY - SPEC", "out of spec"],
    "physical_defect": ["Physical defect", "Defect - physical", "damaged product"],
    "packaging": ["Packaging", "Pack damage", "pkg issue"],
    "contamination": ["Contamination", "Foreign matter", "FM"],
    "infestation": ["Infestation", "Insects", "pest"],
    "sensory": ["Sensory", "Taste/smell", "organoleptic"],
    "weight_quantity": ["Weight/quantity", "Short weight", "qty issue"],
    "process_related": ["Process", "Process defect", "production issue"],
    "customer_specific": ["Customer specific", "Cust spec", "special requirement"],
}
ROOT_CAUSES = {
    "product_quality_deviation": ["Raw material variation", "Formulation drift", "Lab method difference"],
    "physical_defect": ["Handling damage", "Mould wear", "Packing pressure"],
    "packaging": ["Seal temperature drift", "Carton supplier quality", "Pallet stacking"],
    "contamination": ["Supplier material", "Line cleaning gap", "Personnel practice"],
    "infestation": ["Warehouse pest control", "Transport hygiene", "Supplier storage"],
    "sensory": ["Ingredient ageing", "Storage temperature", "Cross odour"],
    "weight_quantity": ["Filler calibration", "Count error at packing", "Scale drift"],
    "process_related": ["Torque setting", "Coder misconfigured", "Operator changeover error"],
    "customer_specific": ["Spec not communicated to plant", "Artwork version", "Order entry error"],
}
CORRECTIVE_ACTIONS = [
    "Recalibrated equipment", "Operator retraining", "Supplier notified",
    "Checklist updated", "Maintenance performed", "Process parameter limits tightened",
]
CHRONIC = [
    {"name": "C1_packaging_seal_P007", "category": "packaging", "share": 0.03,
     "years": (2, 7), "product": "P007"},
    {"name": "C2_contamination_supplier_S-03", "category": "contamination", "share": 0.03,
     "years": (7, 12), "supplier": "S-03"},
    {"name": "C3_process_line_L4", "category": "process_related", "share": 0.03,
     "years": (10, 16), "line": "L4"},
]
FAMILY_TESTS = {
    "Dry mixes": [("moisture", "%", 2.0, 5.0), ("bulk_density", "g/ml", 0.5, 0.7),
                  ("ph", "pH", 5.5, 7.0)],
    "Bottled liquids": [("ph", "pH", 4.0, 6.0), ("fill_volume", "ml", 495, 515),
                        ("brix", "Brix", 8.0, 12.0)],
    "Sauces": [("viscosity", "cP", 800, 1400), ("ph", "pH", 3.5, 4.6), ("salt", "%", 1.0, 2.5)],
    "Snacks": [("moisture", "%", 1.0, 3.0), ("net_weight", "g", 98, 110),
               ("fat", "%", 18, 26)],
    "Supplements": [("assay", "%", 95, 105), ("moisture", "%", 1.0, 4.0),
                    ("net_weight", "g", 245, 260)],
    "Bakery": [("moisture", "%", 10, 14), ("protein", "%", 10, 13), ("ash", "%", 0.4, 0.7)],
}
PROCESS_PARAMS = [("fill_temp", "C", 60, 80), ("line_speed", "units/min", 40, 70)]


@dataclass
class Params:
    seed: int = 42
    n_complaints: int = 24000
    years: int = 19
    demo_day: str = DEMO_DAY.strftime(FMT)
    n_products: int = 40
    n_customers: int = 300
    n_lines: int = 4
    n_suppliers: int = 12
    lots_per_year: int = 90
    n_batches: int = 6000
    avg_lines_per_batch: float = 14.8
    missing_batch: float = 0.30
    root_cause: float = 0.40
    corrective_action: float = 0.30
    effectiveness: float = 0.10
    label_noise: float = 0.08
    blank_description: float = 0.002
    missing_customer: float = 0.02
    batch_typo: float = 0.03
    scenarios: bool = True
    extra: dict = field(default_factory=dict)

    @classmethod
    def small(cls, n_complaints: int = 1500, seed: int = 42) -> Params:
        return cls(seed=seed, n_complaints=n_complaints, n_customers=80, avg_lines_per_batch=8.0)

    @property
    def demo(self) -> datetime:
        return datetime.strptime(self.demo_day, FMT)


@dataclass
class Dataset:
    params: Params
    tables: dict[str, list[dict]]
    truth: dict
    replay: dict[str, list[dict]] = field(default_factory=dict)
    expected: dict[str, dict] = field(default_factory=dict)
    # internal lookups used by scenarios
    ctx: dict = field(default_factory=dict)


def _fmt(dt: datetime) -> str:
    return dt.strftime(FMT)


def _weighted_cum(weights: list[float]) -> list[float]:
    cum, t = [], 0.0
    for w in weights:
        t += w
        cum.append(t)
    return cum


def _pick(rng: random.Random, cum: list[float]) -> int:
    return min(bisect.bisect(cum, rng.random() * cum[-1]), len(cum) - 1)


def build_background(p: Params) -> Dataset:
    rng = random.Random(p.seed)
    demo = p.demo
    start = demo.replace(year=demo.year - p.years)
    hist_end = demo - timedelta(days=4)  # scenario week is replayed, not preloaded
    T: dict[str, list[dict]] = {k: [] for k in FIELDS}

    # --- lines, suppliers
    for i in range(1, p.n_lines + 1):
        T["lines"].append({"code": f"L{i}", "name": f"Line {i}", "scenario": ""})
    materials = ["flour", "sugar", "salt", "closure caps", "bottles", "films", "flavour",
                 "starch", "oil", "cartons", "labels", "gum"]
    supplier_material = {}
    for i in range(1, p.n_suppliers + 1):
        code = f"S-{i:02d}"
        mat = "processing aid PA-7" if code == "S-07" else materials[(i - 1) % len(materials)]
        supplier_material[code] = mat
        T["suppliers"].append({"code": code, "name": f"Supplier {i:02d} Ltd", "material": mat,
                               "scenario": ""})

    # --- products (X, Y, Z first; 6 families)
    named = {"X": ("Product X", "Dry mixes", "L1"), "Y": ("Product Y", "Dry mixes", "L2"),
             "Z": ("Product Z", "Bottled liquids", "L3")}
    products = []
    for code, (name, fam, line) in named.items():
        products.append((code, name, fam, line))
    for i in range(1, p.n_products - 2):
        fam = FAMILIES[i % len(FAMILIES)]
        products.append((f"P{i:03d}", f"{fam.split()[0]} item {i:03d}", fam,
                         f"L{rng.randint(1, p.n_lines)}"))
    prod_weight = {}
    for code, name, fam, line in products:
        prod_weight[code] = 3.0 if code in named else 1.0
        T["products"].append({
            "code": code, "name": name, "family": fam,
            "pack_type": rng.choice(["pouch", "bottle", "carton", "jar", "bag"]),
            "unit_value": round(rng.uniform(2, 60), 2),
            "carries_serials": "1" if code == "Z" else "0", "primary_line": line, "scenario": "",
        })
    prod_info = {r["code"]: r for r in T["products"]}
    prod_names = {r["code"]: r["name"] for r in T["products"]}

    # --- customers
    first = ["Acme", "Delta", "Northern", "Prime", "Sunrise", "Metro", "Harvest", "Blue River"]
    kind = ["Foods", "Trading", "Stores", "Catering", "Distribution", "Bakery"]
    for i in range(1, p.n_customers + 1):
        T["customers"].append({
            "source_ref": f"CUST-{i:04d}", "name": f"{rng.choice(first)} {rng.choice(kind)} {i}",
            "region": rng.choice(REGIONS), "contact": f"buyer@cust{i:04d}.example",
            "segment": rng.choice(SEGMENTS), "scenario": "",
        })
    cust_refs = [r["source_ref"] for r in T["customers"]]
    cust_cum = _weighted_cum([1.0 / (i + 1) ** 0.7 for i in range(len(cust_refs))])

    # --- material lots (~lots_per_year per year)
    n_lots = p.lots_per_year * p.years
    span = (hist_end - start).total_seconds()
    lot_times = sorted(start + timedelta(seconds=rng.random() * span) for _ in range(n_lots))
    lots = []
    for i, t in enumerate(lot_times):
        sup = f"S-{rng.randint(1, p.n_suppliers):02d}"
        lots.append({"lot_code": f"L-{1000 + i}", "supplier_code": sup,
                     "material": supplier_material[sup], "received_at": _fmt(t),
                     "change_notes": "", "scenario": ""})
    T["lots"] = lots
    lot_ts = lot_times

    # --- runs and batches
    prod_codes = [c for c, *_ in products]
    pw = [prod_weight[c] for c in prod_codes]
    n_runs = int(p.n_batches / 1.6)
    raw_runs = []
    for _ in range(n_runs):
        code = rng.choices(prod_codes, pw)[0]
        t = start + timedelta(seconds=rng.random() * (span - 86400 * 5))
        raw_runs.append((t, code))
    raw_runs.sort()
    line_seq: dict[str, int] = defaultdict(int)
    prod_counter: dict[str, int] = defaultdict(int)
    serial_counter = 100000
    batches = []
    runs = []
    for t, code in raw_runs:
        line = prod_info[code]["primary_line"] if rng.random() < 0.9 else f"L{rng.randint(1, p.n_lines)}"
        line_seq[line] += 1
        run_ref = f"R-{line}-H{line_seq[line]:04d}"
        end = t + timedelta(hours=rng.uniform(3, 9))
        shift = SHIFTS[(t.hour // 8) % 3]
        runs.append({"run_ref": run_ref, "line_code": line,
                     "equipment": f"{line}-FILLER-{rng.randint(1, 2)}", "shift": shift,
                     "start": _fmt(t), "end": _fmt(end), "scenario": ""})
        k = rng.choices([1, 2, 3], [0.55, 0.30, 0.15])[0]
        for j in range(k):
            prod_counter[code] += 1
            raw = f"K{prod_counter[code]:05d}"
            qty = rng.randint(600, 1200) if code == "Z" else rng.randint(400, 4000)
            batches.append({"product_code": code, "batch_code": normalise_batch_code(raw),
                            "raw_batch_code": raw, "run_ref": run_ref,
                            "produced_at": _fmt(t + timedelta(minutes=90 * j)),
                            "qty_units": qty, "status": "released", "scenario": ""})
            if code == "Z":
                T["serial_ranges"].append({
                    "product_code": "Z", "batch_code": batches[-1]["batch_code"], "prefix": "Z-",
                    "serial_from": serial_counter, "serial_to": serial_counter + qty - 1,
                    "scenario": ""})
                batches[-1]["_serial_from"] = serial_counter
                serial_counter += qty
    T["runs"] = runs
    T["batches"] = batches
    run_info = {r["run_ref"]: r for r in runs}

    # --- run materials: 1-3 lots received in the 120 days before the run
    run_suppliers: dict[str, set[str]] = defaultdict(set)
    for r in runs:
        rs = datetime.strptime(r["start"], FMT)
        hi = bisect.bisect_right(lot_ts, rs)
        lo = bisect.bisect_left(lot_ts, rs - timedelta(days=120))
        idxs = list(range(lo, hi))
        if not idxs:
            continue
        for i in rng.sample(idxs, min(len(idxs), rng.randint(1, 3))):
            T["run_materials"].append({"run_ref": r["run_ref"], "lot_code": lots[i]["lot_code"],
                                       "supplier_code": lots[i]["supplier_code"],
                                       "qty": rng.randint(20, 500), "scenario": ""})
            run_suppliers[r["run_ref"]].add(lots[i]["supplier_code"])

    # --- deliveries and delivery lines
    batch_lines: dict[int, list[tuple[datetime, str]]] = {}
    batch_index: dict[tuple[str, str], int] = {}
    d_seq = 0
    vol: dict[tuple[str, str], int] = defaultdict(int)
    for bi, b in enumerate(batches):
        batch_index[(b["product_code"], b["batch_code"])] = bi
        pt = datetime.strptime(b["produced_at"], FMT)
        n_lines = int(min(40, max(3, rng.gauss(p.avg_lines_per_batch, 6))))
        custs = sorted({_pick(rng, cust_cum) for _ in range(n_lines)})
        weights = [rng.uniform(0.3, 1.7) for _ in custs]
        scale = 0.9 * b["qty_units"] / sum(weights)
        lines_here = []
        sf = b.get("_serial_from")
        cursor = sf
        for ci, w in zip(custs, weights, strict=True):
            qty = max(1, int(w * scale))
            ship = pt + timedelta(days=rng.randint(1, 30), hours=rng.randint(6, 17))
            if ship > hist_end:
                continue
            d_seq += 1
            ref = f"D-{d_seq:06d}"
            row = {"delivery_ref": ref, "customer_ref": cust_refs[ci], "ship_date": _fmt(ship),
                   "scenario": ""}
            T["deliveries"].append(row)
            s_from = s_to = ""
            if cursor is not None:
                s_from, s_to = cursor, cursor + qty - 1
                cursor += qty
            T["delivery_lines"].append({
                "delivery_ref": ref, "product_code": b["product_code"],
                "batch_code": b["batch_code"], "qty": qty,
                "value": round(qty * float(prod_info[b["product_code"]]["unit_value"]), 2),
                "serial_from": s_from, "serial_to": s_to, "scenario": ""})
            lines_here.append((ship, cust_refs[ci]))
            vol[(b["product_code"], ship.strftime("%Y-%m"))] += qty
        batch_lines[bi] = sorted(lines_here)
    for (pc, per), units in sorted(vol.items()):
        T["units_shipped"].append({"product_code": pc, "period": per, "units": units})

    # --- quality tests and process parameters (some batches/runs have none: stays NULL)
    for b in batches:
        if rng.random() < 0.12:
            continue
        fam = prod_info[b["product_code"]]["family"]
        for name, unit, lo, hi in rng.sample(FAMILY_TESTS[fam], 2):
            mid, sd = (lo + hi) / 2, (hi - lo) / 6
            val = rng.gauss(mid, sd) if rng.random() > 0.02 else hi + rng.uniform(0.1, 0.5) * sd * 3
            T["quality_tests"].append({
                "kind": "test", "product_code": b["product_code"], "batch_code": b["batch_code"],
                "lot_code": "", "supplier_code": "", "run_ref": "", "parameter": name,
                "value": round(val, 3), "unit": unit, "spec_min": lo, "spec_max": hi,
                "tested_at": b["produced_at"], "scenario": ""})
    for r in runs:
        if rng.random() < 0.7:
            continue
        for name, unit, lo, hi in PROCESS_PARAMS:
            T["quality_tests"].append({
                "kind": "process_parameter", "product_code": "", "batch_code": "",
                "lot_code": "", "supplier_code": "", "run_ref": r["run_ref"],
                "parameter": name, "value": round(rng.uniform(lo, hi), 2), "unit": unit,
                "spec_min": lo, "spec_max": hi, "tested_at": r["start"], "scenario": ""})

    ds = Dataset(params=p, tables=T, truth={})
    ds.ctx.update(
        batches=batches, batch_lines=batch_lines, batch_index=batch_index, run_info=run_info,
        run_suppliers=run_suppliers, lots=lots, lot_ts=lot_ts, hist_end=hist_end, start=start,
        prod_names=prod_names, prod_info=prod_info, cust_refs=cust_refs, cust_cum=cust_cum,
        prod_codes=prod_codes, pw=pw, d_seq=d_seq,
    )
    _complaints(ds, rng)
    for b in batches:
        b.pop("_serial_from", None)
    return ds


def _complaints(ds: Dataset, rng: random.Random) -> None:
    p, T, c = ds.params, ds.tables, ds.ctx
    start, hist_end = c["start"], c["hist_end"]
    batches, batch_lines = c["batches"], c["batch_lines"]
    n_days = (hist_end.date() - start.date()).days
    day_w = []
    for d in range(n_days):
        day = start + timedelta(days=d)
        seasonal = 1 + 0.25 * math.sin(2 * math.pi * (day.timetuple().tm_yday - 60) / 365)
        decline = 1.5 - 0.8 * d / n_days
        weekend = 0.25 if day.weekday() >= 5 else 1.0
        day_w.append(0.0 if d < 60 else seasonal * decline * weekend)  # warm-up: no batches yet
    day_cum = _weighted_cum(day_w)

    prod_batch_ix: dict[str, list[int]] = defaultdict(list)
    for bi, b in enumerate(batches):
        prod_batch_ix[b["product_code"]].append(bi)
    prod_times = {k: [datetime.strptime(batches[i]["produced_at"], FMT) for i in v]
                  for k, v in prod_batch_ix.items()}

    def line_for(bi: int, not_after: datetime):
        valid = [x for x in batch_lines[bi] if x[0] <= not_after]
        return rng.choice(valid) if valid else None

    plan = []  # (received_at, product_code, category, batch_idx|None, customer_ref|None, chronic)
    n_chronic = 0
    for ch in CHRONIC:
        lo = start.replace(year=start.year + ch["years"][0])
        hi = min(start.replace(year=start.year + ch["years"][1]), hist_end)
        cand = []
        for bi, b in enumerate(batches):
            t = datetime.strptime(b["produced_at"], FMT)
            if not lo <= t < hi:
                continue
            if "product" in ch and b["product_code"] != ch["product"]:
                continue
            if "supplier" in ch and ch["supplier"] not in c["run_suppliers"].get(b["run_ref"], ()):
                continue
            if "line" in ch and c["run_info"][b["run_ref"]]["line_code"] != ch["line"]:
                continue
            cand.append(bi)
        want = int(ch["share"] * p.n_complaints) if cand else 0
        made = 0
        tries = 0
        while made < want and tries < want * 20:
            tries += 1
            bi = rng.choice(cand)
            ln = rng.choice(batch_lines[bi]) if batch_lines[bi] else None
            if ln is None:
                continue
            rec = ln[0] + timedelta(days=rng.randint(3, 90), hours=rng.randint(8, 17),
                                    minutes=rng.randint(0, 59))
            if rec >= hist_end:
                continue
            plan.append((rec, batches[bi]["product_code"], ch["category"], bi, ln[1], ch["name"]))
            made += 1
        n_chronic += made

    cats = list(CATEGORY_MIX)
    used = defaultdict(int)
    for x in plan:
        used[x[2]] += 1  # chronic complaints already count toward the category mix
    cat_cum = _weighted_cum([max(0.0, CATEGORY_MIX[k] * p.n_complaints - used[k]) + 1e-9
                             for k in cats])
    pw_cum = _weighted_cum(c["pw"])
    while len(plan) < p.n_complaints:
        day = start + timedelta(days=_pick(rng, day_cum))
        rec = day + timedelta(hours=rng.randint(8, 17), minutes=rng.randint(0, 59))
        pc = c["prod_codes"][_pick(rng, pw_cum)]
        cat = cats[_pick(rng, cat_cum)]
        bi, cust = None, c["cust_refs"][_pick(rng, c["cust_cum"])]
        times = prod_times.get(pc, [])
        lo = bisect.bisect_left(times, rec - timedelta(days=200))
        hi = bisect.bisect_right(times, rec - timedelta(days=3))
        if hi > lo:
            bi = prod_batch_ix[pc][rng.randrange(lo, hi)]
            ln = line_for(bi, rec - timedelta(days=1))
            if ln is None:
                bi = None
            else:
                cust = ln[1]
        plan.append((rec, pc, cat, bi, cust, None))
    plan.sort(key=lambda x: (x[0], x[1]))
    n = len(plan)

    # exact-count missing-data sets (deterministic rates)
    no_batch = {i for i, x in enumerate(plan) if x[3] is None}
    with_batch = [i for i in range(n) if i not in no_batch]
    target_blank = round(p.missing_batch * n)
    blank = set(no_batch) | set(rng.sample(with_batch, max(0, target_blank - len(no_batch))))
    typo_pool = [i for i in range(n) if i not in blank]
    typo = set(rng.sample(typo_pool, round(p.batch_typo * n)))
    noisy = set(rng.sample(range(n), round(p.label_noise * n)))
    root = set(rng.sample(range(n), round(p.root_cause * n)))
    ca = set(rng.sample(range(n), round(p.corrective_action * n)))
    eff = set(rng.sample(sorted(ca), round(p.effectiveness * n)))
    blank_desc = set(rng.sample(range(n), round(p.blank_description * n)))
    no_cust = set(rng.sample(range(n), round(p.missing_customer * n)))

    truth = {}
    for i, (rec, pc, cat, bi, cust, chronic) in enumerate(plan):
        sid = f"HC-{i + 1:06d}"
        b = batches[bi] if bi is not None else None
        if i in blank or b is None:
            btext = ""
        else:
            raw = b["raw_batch_code"]
            if i in typo:
                digits = list(raw[1:])
                k = rng.randrange(len(digits))
                digits[k] = str((int(digits[k]) + 1) % 10)
                raw = raw[0] + "".join(digits)
            btext = rng.choice([raw, raw.lower(), f"{raw[0]}-{raw[1:]}", f"Batch {raw}",
                                f" {raw[0]} {raw[1:]} ", raw + "."])
        label = cat
        if i in noisy:
            label = rng.choice([x for x in CATEGORIES if x != cat])
        pname = c["prod_names"][pc]
        pref = rng.choice([pc, pc.lower(), f"Product {pc}", f" {pc} ",
                           pc if len(pc) == 1 else f"{pc[0]}-{pc[1:]}"])
        r = rng.random()
        if r < 0.6:
            rtxt = rec.strftime("%Y-%m-%d %H:%M")
        elif r < 0.7:
            rtxt = rec.strftime("%Y-%m-%d")
        elif r < 0.85:
            rtxt = rec.strftime("%d-%b-%Y %H:%M")
        else:
            rtxt = rec.strftime("%Y/%m/%d %H:%M")
        T["complaints"].append({
            "source_id": sid, "received_at": rtxt,
            "customer_ref": "" if (i in no_cust or cust is None) else cust,
            "product_ref": pref, "batch_text": btext, "serial_text": "",
            "channel": rng.choice(CHANNELS),
            "severity_reported": rng.choice(["Minor", "Major", "Critical"]),
            "category_label": rng.choice(LEGACY_LABELS[label]),
            "description": "" if i in blank_desc else make_text(rng, cat, pname),
            "scenario": ""})
        if i in root or i in ca or i in eff:
            T["corrective_actions"].append({
                "complaint_source_id": sid,
                "root_cause": rng.choice(ROOT_CAUSES[cat]) if i in root else "",
                "corrective_action": rng.choice(CORRECTIVE_ACTIONS) if i in ca else "",
                "effective": ("yes" if rng.random() > 0.35 else "no") if i in eff else "",
                "scenario": ""})
        truth[sid] = {
            "received_at": _fmt(rec), "product": pc, "true_category": cat,
            "true_batch": None if b is None else [b["product_code"], b["batch_code"]],
            "batch_text_blank": btext == "", "batch_text_typo": i in typo and btext != "",
            "legacy_label_noisy": i in noisy, "chronic_problem": chronic,
            "expected_reject": i in blank_desc,
        }
    ds.truth = {"complaints": truth, "chronic_problems": CHRONIC, "n_chronic_complaints": n_chronic}


def write_dataset(ds: Dataset, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, fields in FIELDS.items():
        rows = ds.tables[name]
        with open(out_dir / FILES[name], "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        counts[name] = len(rows)
    for key, rows in ds.replay.items():
        (out_dir / f"{key}_replay.json").write_text(json.dumps(rows, indent=1, sort_keys=True))
    for key, exp in ds.expected.items():
        (out_dir / f"expected_{key}.json").write_text(json.dumps(exp, indent=1, sort_keys=True))
    (out_dir / "ground_truth.json").write_text(json.dumps(ds.truth, sort_keys=True))
    hashes = {}
    for f in sorted(out_dir.iterdir()):
        if f.name != "manifest.json" and f.is_file():
            hashes[f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    manifest = {"params": asdict(ds.params), "row_counts": counts, "sha256": hashes,
                "note": "ground_truth.json and expected_*.json must never be loaded into the app DB"}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return manifest


def generate(out_dir: Path, params: Params | None = None) -> dict:
    """Build background plus scenarios and write all files. Returns the manifest."""
    p = params or Params()
    ds = build_background(p)
    if p.scenarios:
        from zerotrace.synth.scenarios import add_scenarios

        add_scenarios(ds)
    return write_dataset(ds, Path(out_dir))
