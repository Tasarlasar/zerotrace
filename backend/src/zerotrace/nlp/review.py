"""Human review queue and label corrections (FR-012) and similarity search (FR-014)."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from zerotrace import audit, rbac
from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.models import Complaint, ComplaintLabel
from zerotrace.nlp.taxonomy import Taxonomy
from zerotrace.nlp.vector_index import VectorIndex
from zerotrace.trace import batch_candidates as bc


def review_queue(session: Session, limit: int = 100) -> list[Complaint]:
    """Complaints below the confidence threshold, labelled novel, or safety-flagged, newest first."""
    return list(session.scalars(select(Complaint).where(Complaint.needs_review.is_(True))
                                .order_by(Complaint.received_at.desc()).limit(limit)))


def record_correction(session: Session, tax: Taxonomy, complaint_id: str, label: str,
                      reviewer: str, reviewer_role: str) -> ComplaintLabel:
    """A reviewer sets the primary label. It is stored as a labelled example with reviewer and
    time (training data) and the complaint leaves the queue; earlier machine labels are kept."""
    if not rbac.can(reviewer_role, "complaint.view"):
        raise PermissionDenied(f"role {reviewer_role} cannot correct labels")
    if label not in tax.categories:
        raise ValidationFailed(f"unknown category {label!r}")
    c = session.get(Complaint, complaint_id)
    if c is None:
        raise ValidationFailed("complaint not found")
    session.execute(delete(ComplaintLabel).where(
        ComplaintLabel.complaint_id == complaint_id, ComplaintLabel.source == "human"))
    for old in session.scalars(select(ComplaintLabel).where(
            ComplaintLabel.complaint_id == complaint_id, ComplaintLabel.is_primary.is_(True))):
        old.is_primary = False
    row = ComplaintLabel(complaint_id=complaint_id, taxonomy_version=tax.version, label=label,
                         confidence=1.0, source="human", is_primary=True, reviewer=reviewer)
    session.add(row)
    before = {"needs_review": c.needs_review, "review_reason": c.review_reason}
    c.needs_review, c.review_reason = False, None
    audit.record(session, reviewer, "label.correct", f"complaint:{complaint_id}", before,
                 {"label": label})
    session.flush()
    return row


def similar_complaints(session: Session, index: VectorIndex, complaint_id: str, k: int = 10) -> list[dict]:
    """Top-k similar complaints with the similarity score and the attributes they share."""
    vec = index.vector(complaint_id)
    if vec is None:
        return []
    me = session.get(Complaint, complaint_id)
    my_batches = set(bc.firm_batch_ids(session, complaint_id))
    out = []
    for cid, score in index.top_k(vec, k=k, exclude=complaint_id):
        o = session.get(Complaint, cid)
        shared = []
        if o.product_id and o.product_id == me.product_id:
            shared.append("product")
        if o.customer_id and o.customer_id == me.customer_id:
            shared.append("customer")
        if my_batches & set(bc.firm_batch_ids(session, cid)):
            shared.append("batch")
        out.append({"complaint_id": cid, "source_id": o.source_id, "similarity": round(score, 4),
                    "shared_attributes": shared, "text": o.raw_text[:120]})
    return out
