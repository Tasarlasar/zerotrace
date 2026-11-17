import pytest
from sqlalchemy import select

from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.models import AuditEvent, Complaint, ComplaintLabel
from zerotrace.nlp.review import record_correction, review_queue, similar_complaints


def test_review_queue_and_correction_stored_as_labelled_data(env):
    s, m, _ = env
    queue = review_queue(s, limit=5)
    assert queue and all(c.needs_review for c in queue)
    c = queue[0]
    row = record_correction(s, m.tax, c.id, "contamination", "qi.rao", "QI")
    assert row.source == "human" and row.reviewer == "qi.rao" and row.is_primary and row.created_at
    assert s.get(Complaint, c.id).needs_review is False
    prim = s.scalars(select(ComplaintLabel).where(ComplaintLabel.complaint_id == c.id,
                                                  ComplaintLabel.is_primary.is_(True))).all()
    assert [p.source for p in prim] == ["human"]
    assert any(e.action == "label.correct" and e.actor == "qi.rao" for e in s.scalars(select(AuditEvent)))
    with pytest.raises(ValidationFailed):
        record_correction(s, m.tax, c.id, "not_a_category", "qi.rao", "QI")
    with pytest.raises(PermissionDenied):
        record_correction(s, m.tax, c.id, "sensory", "x", "EXEC")


def test_similar_complaints_have_scores_and_shared_attributes(env):
    s, m, _ = env
    cid = s.scalars(select(Complaint).limit(1)).one().id
    hits = similar_complaints(s, m.index, cid, k=10)
    assert len(hits) == 10 and hits[0]["similarity"] >= hits[-1]["similarity"]
    assert all("shared_attributes" in h and h["source_id"] for h in hits)
