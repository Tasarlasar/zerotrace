from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import select

from zerotrace.models import Complaint, ComplaintBatchLink, ComplaintLabel
from zerotrace.nlp.classifier import time_split
from zerotrace.nlp.pipeline import ingest_and_process
from zerotrace.nlp.taxonomy import NOVEL, load_taxonomy


def test_taxonomy_loads_with_legacy_map():
    tax = load_taxonomy()
    assert NOVEL in tax.categories and NOVEL not in tax.trainable
    assert tax.map_legacy("FM") == "contamination" and tax.map_legacy("pest") == "infestation"
    assert tax.map_legacy("nonsense") is None


def test_time_split_is_ordered_and_covers_everything():
    t0 = datetime(2006, 1, 1)
    times = [t0 + timedelta(days=int(d)) for d in np.linspace(0, 19 * 365, 500)]
    tr, va, te = time_split(times)
    assert len(tr) + len(va) + len(te) == 500
    assert max(times[i] for i in tr) < min(times[i] for i in va) <= max(times[i] for i in va) < min(times[i] for i in te)
    assert 0.74 < len(tr) / 500 < 0.84


def test_report_has_metrics_per_class_with_support(pipeline_base):
    rep = pipeline_base["report"]
    assert set(rep["split"]) == {"train", "validation", "test"}
    r = rep["test_vs_ground_truth"]
    for cat, v in r["per_class"].items():
        assert {"precision", "recall", "f1", "support"} <= set(v), cat
    assert r["macro_f1"] >= 0.85          # TRD FR-010 synthetic target (small 1,500-row dataset)


def test_every_label_has_confidence_and_low_confidence_goes_to_review(env):
    s, m, _ = env
    labels = s.scalars(select(ComplaintLabel).where(ComplaintLabel.source == "model")).all()
    assert labels and all(lk.confidence is not None for lk in labels if lk.label != NOVEL)
    low = s.scalars(select(Complaint).where(Complaint.needs_review.is_(True))).all()
    assert all(c.review_reason for c in low)
    thr = m.tax.review_threshold
    primary_low = {lk.complaint_id for lk in labels if lk.is_primary and lk.confidence < thr}
    assert primary_low <= {c.id for c in low}


def test_safety_keywords_set_safety_flag(env):
    s, m, _ = env
    payload = {"source_id": "SAFE-1", "received_at": "2025-05-30 09:00:00", "customer_ref": "CUST-0001",
               "product_ref": "P001", "text": "My child was sick after eating it, possible allergic reaction"}
    out = ingest_and_process(s, payload, m)
    c = s.get(Complaint, out["complaint_id"])
    assert c.safety_flag is True and c.needs_review and "safety" in c.review_reason


def test_text_batch_mention_is_unconfirmed_candidate_only(env):
    s, m, _ = env
    payload = {"source_id": "EXT-1", "received_at": "2025-05-30 09:00:00", "customer_ref": "CUST-S1-D",
               "product_ref": "X", "batch_text": "", "text": "Cloudy product, the pack says batch B-402"}
    out = ingest_and_process(s, payload, m)
    c = s.get(Complaint, out["complaint_id"])
    assert c.extracted_ids["batch"][0]["normalised"] == "B402"
    assert c.extracted_ids["batch"][0]["confirmed"] is False
    links = s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.complaint_id == c.id)).all()
    assert links and all(lk.status != "confirmed" for lk in links)
    b402 = [lk for lk in links if lk.evidence and lk.evidence.get("text_mentions_batch")]
    assert b402 and b402[0].status == "candidate"          # evidence noted, still unconfirmed
    # a mention of a batch the customer never received is proposed as its own unconfirmed candidate
    out2 = ingest_and_process(s, {**payload, "source_id": "EXT-2", "text": "Cloudy, pack says batch B-205"}, m)
    only = s.scalars(select(ComplaintBatchLink).where(ComplaintBatchLink.complaint_id == out2["complaint_id"])).all()
    assert all(lk.status == "candidate" for lk in only)
