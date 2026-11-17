import csv
import json
from collections import Counter
from datetime import datetime

from zerotrace.ingestion.normalise import parse_datetime
from zerotrace.synth.generator import Params, generate
from zerotrace.synth.textgen import CATEGORY_MIX, PHRASES


def rows(d, name):
    with open(d / f"{name}.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_same_seed_gives_identical_files(synth_dir, tmp_path):
    m1 = json.loads((synth_dir / "manifest.json").read_text())
    m2 = generate(tmp_path / "again", Params.small(1500))
    assert m1["sha256"] == m2["sha256"]


def test_different_seed_differs(synth_dir, tmp_path):
    m = generate(tmp_path / "other", Params.small(1500, seed=7))
    base = json.loads((synth_dir / "manifest.json").read_text())
    assert m["sha256"]["complaints.csv"] != base["sha256"]["complaints.csv"]


def test_manifest_stores_parameters(synth_dir):
    m = json.loads((synth_dir / "manifest.json").read_text())
    assert m["params"]["seed"] == 42 and m["params"]["years"] == 19


def test_volumes_and_structure(synth_dir):
    assert len(rows(synth_dir, "products")) == 40
    assert len(rows(synth_dir, "lines")) == 4
    assert len(rows(synth_dir, "suppliers")) == 12
    assert len([c for c in rows(synth_dir, "customers") if c["scenario"] == ""]) == 80
    fams = {p["family"] for p in rows(synth_dir, "products")}
    assert len(fams) == 6
    assert {"X", "Y", "Z"} <= {p["code"] for p in rows(synth_dir, "products")}


def test_complaints_span_19_years(synth_dir):
    ts = [parse_datetime(r["received_at"]) for r in rows(synth_dir, "complaints")]
    ts = [t for t in ts if t]
    assert (max(ts) - min(ts)).days > 18 * 365
    assert len(rows(synth_dir, "complaints")) == 1500


def _rate(n, total):
    return n / total


def test_missing_data_rates_within_two_points(synth_dir):
    comp = rows(synth_dir, "complaints")
    n = len(comp)
    assert abs(_rate(sum(1 for r in comp if not r["batch_text"]), n) - 0.30) <= 0.02
    ca = rows(synth_dir, "corrective_actions")
    assert abs(_rate(sum(1 for r in ca if r["root_cause"]), n) - 0.40) <= 0.02
    assert abs(_rate(sum(1 for r in ca if r["corrective_action"]), n) - 0.30) <= 0.02
    assert abs(_rate(sum(1 for r in ca if r["effective"]), n) - 0.10) <= 0.02


def test_label_noise_is_eight_percent_in_ground_truth(synth_dir):
    gt = json.loads((synth_dir / "ground_truth.json").read_text())["complaints"]
    noisy = sum(v["legacy_label_noisy"] for v in gt.values())
    assert abs(noisy / len(gt) - 0.08) <= 0.02


def test_category_mix_close_to_spec(synth_dir):
    gt = json.loads((synth_dir / "ground_truth.json").read_text())["complaints"]
    c = Counter(v["true_category"] for v in gt.values())
    for cat, share in CATEGORY_MIX.items():
        assert abs(c[cat] / len(gt) - share) <= 0.02, cat


def test_three_chronic_problems_injected(synth_dir):
    gt = json.loads((synth_dir / "ground_truth.json").read_text())
    c = Counter(v["chronic_problem"] for v in gt["complaints"].values())
    assert {k for k in c if k} == {ch["name"] for ch in gt["chronic_problems"]}


def test_at_least_15_phrasings_per_category():
    assert all(len(PHRASES[c]) >= 15 for c in CATEGORY_MIX)


def test_ground_truth_true_batch_known_even_when_blank(synth_dir):
    gt = json.loads((synth_dir / "ground_truth.json").read_text())["complaints"]
    blank_with_truth = [v for v in gt.values() if v["batch_text_blank"] and v["true_batch"]]
    assert len(blank_with_truth) > 0.15 * len(gt)


def test_messy_data_present(synth_dir):
    comp = rows(synth_dir, "complaints")
    formats = {len(r["received_at"]) for r in comp}
    assert len(formats) >= 3  # mixed date formats
    texts = [r["description"] for r in comp]
    assert any(t.isupper() for t in texts if t)  # noisy casing
    assert any(not t for t in texts)  # blank descriptions to be rejected
    assert any(r["customer_ref"] == "" for r in comp)


def test_batch_codes_unique_per_product_and_serials_only_for_z(synth_dir):
    keys = [(b["product_code"], b["batch_code"]) for b in rows(synth_dir, "batches")]
    assert len(keys) == len(set(keys))
    assert {s["product_code"] for s in rows(synth_dir, "serial_ranges")} == {"Z"}


def test_deliveries_precede_complaints_for_true_batch(synth_dir):
    gt = json.loads((synth_dir / "ground_truth.json").read_text())["complaints"]
    first_ship = {}
    ships = {d["delivery_ref"]: d["ship_date"] for d in rows(synth_dir, "deliveries")}
    for dl in rows(synth_dir, "delivery_lines"):
        k = (dl["product_code"], dl["batch_code"])
        first_ship[k] = min(first_ship.get(k, "9"), ships[dl["delivery_ref"]])
    for v in gt.values():
        if v["true_batch"]:
            ts = datetime.strptime(v["received_at"], "%Y-%m-%d %H:%M:%S")
            assert first_ship[tuple(v["true_batch"])] <= ts.strftime("%Y-%m-%d %H:%M:%S")
