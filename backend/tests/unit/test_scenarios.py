import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from zerotrace.synth.generator import FMT

EXPECTED_DIR = Path(__file__).resolve().parents[2] / "src" / "zerotrace" / "synth" / "expected"


def rows(d, name):
    with open(d / f"{name}.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def replay(d, key):
    return json.loads((d / f"{key}_replay.json").read_text())


@pytest.fixture(scope="module")
def D(synth_dir):
    return datetime.strptime(json.loads((synth_dir / "manifest.json").read_text())["params"]["demo_day"], FMT)


def at(r):
    return datetime.strptime(r["received_at"], FMT)


# ---------------------------------------------------------------- scenario 1
def test_s1_five_complaints_with_relative_times_and_blank_batch(synth_dir, D):
    by_id = {r["source_id"]: r for r in replay(synth_dir, "s1")}
    want = {"C-S1-1": timedelta(hours=8), "C-S1-2": timedelta(hours=15, minutes=30),
            "C-S1-3": timedelta(days=1, hours=9, minutes=10),
            "C-S1-4": timedelta(days=1, hours=14, minutes=45),
            "C-S1-5": timedelta(days=2, hours=10, minutes=20)}
    for sid, off in want.items():
        assert at(by_id[sid]) == D + off
    assert [by_id[f"C-S1-{i}"]["batch_text"] for i in range(1, 6)] == ["B401", "B402", "B205", "", "B206"]
    assert by_id["C-S1-4"]["product_ref"] == "X"
    assert "B402" not in json.dumps(by_id["C-S1-4"])  # truth is not leaked into the replay


def test_s1_replay_is_time_ordered_and_has_controls_and_30_background(synth_dir):
    r = replay(synth_dir, "s1")
    assert [x["received_at"] for x in r] == sorted(x["received_at"] for x in r)
    ids = {x["source_id"] for x in r}
    assert {"C-S1-NC1", "C-S1-NC2"} <= ids
    assert len([i for i in ids if "-BG-" in i]) == 30


def test_s1_scenario_complaints_not_preloaded_in_complaints_csv(synth_dir):
    assert not [c for c in rows(synth_dir, "complaints") if c["source_id"].startswith("C-S")]
    assert all(c["scenario"] == "" for c in rows(synth_dir, "complaints"))


def _trace_from_lot(d, lot):
    runs = {m["run_ref"] for m in rows(d, "run_materials") if m["lot_code"] == lot}
    batches = {(b["product_code"], b["batch_code"]) for b in rows(d, "batches")
               if b["run_ref"] in runs}
    deliv = {x["delivery_ref"]: x["customer_ref"] for x in rows(d, "deliveries")}
    custs = {deliv[x["delivery_ref"]] for x in rows(d, "delivery_lines")
             if (x["product_code"], x["batch_code"]) in batches}
    return runs, batches, custs


def test_s1_forward_trace_from_l7701_is_exact(synth_dir):
    runs, batches, custs = _trace_from_lot(synth_dir, "L-7701")
    assert runs == {"R-L1-0912", "R-L2-0455"}
    assert batches == {("X", "B401"), ("X", "B402"), ("Y", "B205"), ("Y", "B206")}
    assert custs == {f"CUST-S1-{c}" for c in "ABCDE"}
    lot = next(x for x in rows(synth_dir, "lots") if x["lot_code"] == "L-7701")
    assert lot["supplier_code"] == "S-07"


def test_s1_customer_d_delivery_history(synth_dir, D):
    deliv = {x["delivery_ref"]: x for x in rows(synth_dir, "deliveries")}
    days = {}
    for x in rows(synth_dir, "delivery_lines"):
        d = deliv[x["delivery_ref"]]
        if d["customer_ref"] == "CUST-S1-D":
            days[x["batch_code"]] = (D - datetime.strptime(d["ship_date"], FMT)).days
    assert days == {"B402": 10, "B380": 45}


def test_s1_b380_is_not_in_the_lot_trace(synth_dir):
    _, batches, _ = _trace_from_lot(synth_dir, "L-7701")
    assert ("X", "B380") not in batches


def test_s1_change_notice_is_in_separate_file_only(synth_dir):
    sc = rows(synth_dir, "supplier_changes")
    assert len(sc) == 1 and sc[0]["supplier_code"] == "S-07"
    lot = next(x for x in rows(synth_dir, "lots") if x["lot_code"] == "L-7701")
    assert lot["change_notes"] == ""  # not recorded on the lot itself


def test_s1_no_residue_test_exists(synth_dir):
    assert not [t for t in rows(synth_dir, "quality_tests") if "residue" in t["parameter"]]


def test_s1_negative_controls_do_not_share_the_lot(synth_dir):
    _, traced, custs = _trace_from_lot(synth_dir, "L-7701")
    by_id = {r["source_id"]: r for r in replay(synth_dir, "s1")}
    nc1, nc2 = by_id["C-S1-NC1"], by_id["C-S1-NC2"]
    assert nc1["product_ref"] == "Z" and nc1["customer_ref"] not in custs
    assert nc2["product_ref"] == "X" and nc2["customer_ref"] not in custs
    runs = {b["batch_code"]: b["run_ref"] for b in rows(synth_dir, "batches")
            if b["product_code"] in ("X", "Z")}
    run_line = {r["run_ref"]: r["line_code"] for r in rows(synth_dir, "runs")}
    assert run_line[runs["B300"]] == "L3"
    assert run_line[runs["B395"]] == "L1" and runs["B395"] != runs["B402"]
    assert ("X", "B395") not in traced and ("Z", "B300") not in traced


def test_s1_background_complaints_avoid_xyz_and_scenario_customers(synth_dir):
    for r in replay(synth_dir, "s1"):
        if "-BG-" in r["source_id"]:
            assert r["product_ref"] not in ("X", "Y", "Z")
            assert not r["customer_ref"].startswith("CUST-S")


# ---------------------------------------------------------------- scenario 2
def test_s2_replay_and_batch_serials(synth_dir, D):
    by_id = {r["source_id"]: r for r in replay(synth_dir, "s2")}
    assert at(by_id["C-S2-1"]) == D + timedelta(days=10, hours=9)
    assert at(by_id["C-S2-4"]) == D + timedelta(days=15, hours=10, minutes=5)
    assert by_id["C-S2-4"]["serial_text"] == "" and by_id["C-S2-4"]["batch_text"] == "B310"
    assert by_id["C-S2-N"]["batch_text"] == "B290" and by_id["C-S2-N"]["serial_text"] == "1200"
    sr = next(s for s in rows(synth_dir, "serial_ranges") if s["batch_code"] == "B310")
    assert (sr["serial_from"], sr["serial_to"]) == ("4000", "4999")


def test_s2_single_line_run_and_negative_control_batch(synth_dir):
    runs = {r["run_ref"]: r for r in rows(synth_dir, "runs")}
    b = {x["batch_code"]: x for x in rows(synth_dir, "batches") if x["product_code"] == "Z"}
    assert runs[b["B310"]["run_ref"]]["line_code"] == "L3"
    assert runs[b["B310"]["run_ref"]]["shift"] == "B"
    assert runs[b["B290"]["run_ref"]]["line_code"] != "L3"
    assert b["B290"]["run_ref"] != b["B310"]["run_ref"]
    # no shared material lot or supplier with scenario 1
    s1_lots = {m["lot_code"] for m in rows(synth_dir, "run_materials")
               if m["run_ref"] in ("R-L1-0912", "R-L2-0455")}
    s2_lots = {m["lot_code"] for m in rows(synth_dir, "run_materials") if m["run_ref"] == "R-L3-1207"}
    assert not s1_lots & s2_lots and "S-07" not in {
        m["supplier_code"] for m in rows(synth_dir, "run_materials") if m["run_ref"] == "R-L3-1207"}


def test_s2_torque_log_below_spec_only_14_02_to_14_41(synth_dir):
    log = [t for t in rows(synth_dir, "quality_tests")
           if t["run_ref"] == "R-L3-1207" and t["parameter"] == "capper_head_4_torque"]
    assert log
    low = [datetime.strptime(t["tested_at"], FMT) for t in log if float(t["value"]) < float(t["spec_min"])]
    assert min(low).strftime("%H:%M") == "14:02" and max(low).strftime("%H:%M") == "14:41"
    others = [t for t in rows(synth_dir, "quality_tests")
              if t["run_ref"] == "R-L3-1207" and t["parameter"] != "capper_head_4_torque"]
    assert all(float(t["value"]) >= float(t["spec_min"]) for t in others)


def test_s2_log_does_not_contain_the_serial_mapping(synth_dir):
    assert not [t for t in rows(synth_dir, "quality_tests") if "serial" in t["parameter"].lower()]
    exp = json.loads((synth_dir / "expected_s2.json").read_text())
    assert "generator_only_serial_time_mapping" in exp  # truth lives only in expected_*.json


def test_s2_twelve_bystander_customers_in_range_without_complaint(synth_dir):
    deliv = {x["delivery_ref"]: x["customer_ref"] for x in rows(synth_dir, "deliveries")}
    complained = {r["customer_ref"] for r in replay(synth_dir, "s2")}
    inrange = set()
    for x in rows(synth_dir, "delivery_lines"):
        if x["batch_code"] == "B310" and x["serial_from"]:
            if int(x["serial_from"]) <= 4730 and int(x["serial_to"]) >= 4410:
                inrange.add(deliv[x["delivery_ref"]])
    extra = inrange - complained
    assert len(extra) == 12
    exp = json.loads((synth_dir / "expected_s2.json").read_text())
    assert set(exp["proactive_outreach_customers"]) == extra


def test_s2_complaint_serials_fall_in_their_customers_ranges(synth_dir):
    deliv = {x["delivery_ref"]: x["customer_ref"] for x in rows(synth_dir, "deliveries")}
    rng = {}
    for x in rows(synth_dir, "delivery_lines"):
        if x["batch_code"] == "B310":
            rng[deliv[x["delivery_ref"]]] = (int(x["serial_from"]), int(x["serial_to"]))
    for sid, serial in (("C-S2-1", 4412), ("C-S2-2", 4590), ("C-S2-3", 4701)):
        r = next(x for x in replay(synth_dir, "s2") if x["source_id"] == sid)
        assert rng[r["customer_ref"]][0] <= serial <= rng[r["customer_ref"]][1]


def test_s2_batch_units_fully_partitioned(synth_dir):
    spans = sorted((int(x["serial_from"]), int(x["serial_to"])) for x in rows(synth_dir, "delivery_lines")
                   if x["batch_code"] == "B310" and x["serial_from"])
    assert spans[0][0] == 4000 and spans[-1][1] == 4999
    assert all(b[0] == a[1] + 1 for a, b in zip(spans, spans[1:], strict=False))


def test_scenarios_share_no_customers(synth_dir):
    c1 = {r["customer_ref"] for r in replay(synth_dir, "s1")}
    c2 = {r["customer_ref"] for r in replay(synth_dir, "s2")}
    assert not c1 & c2


def test_expected_files_exist_and_match_committed_copy(synth_dir):
    for key in ("s1", "s2"):
        generated = json.loads((synth_dir / f"expected_{key}.json").read_text())
        committed = json.loads((EXPECTED_DIR / f"{key}.json").read_text())
        assert generated == committed
    s1 = json.loads((synth_dir / "expected_s1.json").read_text())
    assert len(s1["acceptance"]) == 12
    assert len(json.loads((synth_dir / "expected_s2.json").read_text())["acceptance"]) == 7
