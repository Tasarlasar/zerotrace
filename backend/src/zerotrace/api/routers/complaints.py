"""Complaint intake, batch candidates and the human batch decision, review queue and labels."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from zerotrace.api import views
from zerotrace.api.deps import models as get_models
from zerotrace.api.deps import need, page, read, write
from zerotrace.correlation.incidents import memberships
from zerotrace.correlation.scorer import ProfileBuilder
from zerotrace.errors import ValidationFailed
from zerotrace.models import Complaint, Incident
from zerotrace.nlp import pipeline, review
from zerotrace.notifications.alerts import raise_alert
from zerotrace.rbac import require
from zerotrace.resolution import sla
from zerotrace.resolution.policy import load_policy
from zerotrace.risk.scoring import store_incident_score
from zerotrace.trace import batch_candidates as bc

router = APIRouter()


class ComplaintIn(BaseModel):
    source_id: str = Field(min_length=1, max_length=128, description="idempotency key from the source system")
    received_at: str = Field(description="ISO date or date-time")
    customer_ref: str | None = None
    product_ref: str | None = None
    batch_text: str | None = None
    serial_text: str | None = None
    channel: str | None = None
    severity_reported: str | None = None
    description: str = Field(min_length=1)


class BatchDecisionIn(BaseModel):
    decision: Literal["confirm", "cannot_determine"] = "confirm"
    batch_id: str | None = None
    reason: str


class LabelIn(BaseModel):
    label: str


def _open_bands(s) -> dict[str, str | None]:
    return {i.id: i.risk_band for i in s.scalars(select(Incident).where(
        Incident.status.notin_(("closed", "dismissed", "merged"))))}


@router.post("/complaints")
def post_complaint(body: ComplaintIn, request: Request, user: dict = require("complaint.write")):
    """Create (idempotently) and process one complaint. A repeat of the same source_id returns the
    stored complaint. Alerts: new candidate incident, risk band change, batch needs a human."""
    m = get_models(request)
    with write(request) as s:
        before = _open_bands(s)
        builder = ProfileBuilder(s, m.index, m.tax)
        out = pipeline.ingest_and_process(s, body.model_dump(), m, builder, source_system="api",
                                          actor=user["username"])
        if out["status"] == "rejected":
            raise ValidationFailed(f"complaint rejected: {out['reason']}", {"reason": out["reason"]})
        c = s.get(Complaint, out["complaint_id"])
        res = {"status": out["status"], "complaint": views.complaint_view(s, c, user["role"])}
        if out["status"] != "loaded":
            res["duplicate"] = True
            res["incidents"] = [views.incident_summary(s, s.get(Incident, mm.incident_id), user["role"])
                                for mm in memberships(s, c.id)]
            return res
        o = out["outcome"]
        inc = s.get(Incident, o.incident_id) if o.incident_id else None
        res["correlation"] = {"action": o.action, "links": o.links, "ambiguous_incidents": o.ambiguous_incidents}
        res["incident"] = views.incident_summary(s, inc, user["role"]) if inc else None
        res["recurrence"] = out["recurrence"]
        res["reported_batch_note"] = out["reported_batch_note"]
        if inc is not None:
            if inc.id not in before:
                raise_alert(s, "incident_candidate", "warning",
                            f"New candidate incident: {inc.title} (risk {inc.risk_band}, from complaint {c.source_id})",
                            incident_id=inc.id, complaint_id=c.id, dedupe_key=f"incident_new:{inc.id}")
            elif before.get(inc.id) != inc.risk_band:
                raise_alert(s, "risk_band_change", "warning",
                            f"Risk band of '{inc.title}' changed from {before.get(inc.id)} to {inc.risk_band}",
                            incident_id=inc.id, complaint_id=c.id,
                            dedupe_key=f"band:{inc.id}:{inc.risk_band}")
        if res["complaint"]["batch"]["needs_human_confirmation"]:
            raise_alert(s, "batch_confirmation_needed", "info",
                        f"Complaint {c.source_id} has no confirmed batch; candidates are ranked for a person to decide",
                        incident_id=inc.id if inc else None, complaint_id=c.id, target_role=None,
                        dedupe_key=f"batch_confirm:{c.id}")
        if c.safety_flag:
            res["safety_review_required"] = True
        s.flush()
        return res


@router.get("/complaints/{complaint_id}")
def get_complaint(complaint_id: str, request: Request, user: dict = require("complaint.view")):
    with read(request) as s:
        c = need(s.get(Complaint, complaint_id), "complaint")
        d = views.complaint_view(s, c, user["role"])
        d["incidents"] = [{"incident_id": mm.incident_id, "membership": mm.membership, "link_score": mm.link_score}
                          for mm in memberships(s, c.id)]
        return d


@router.get("/complaints/{complaint_id}/batch-candidates")
def batch_candidates(complaint_id: str, request: Request, user: dict = require("complaint.view")):
    with read(request) as s:
        need(s.get(Complaint, complaint_id), "complaint")
        return views.batch_candidates(s, complaint_id)


@router.get("/complaints/{complaint_id}/similar")
def similar(complaint_id: str, request: Request, k: int = 10, user: dict = require("complaint.view")):
    m = get_models(request)
    with read(request) as s:
        need(s.get(Complaint, complaint_id), "complaint")
        return {"similar": review.similar_complaints(s, m.index, complaint_id, k=min(max(k, 1), 25))}


@router.post("/complaints/{complaint_id}/batch-decision")
def batch_decision(complaint_id: str, body: BatchDecisionIn, request: Request,
                   user: dict = require("batch.confirm")):
    """The only way a batch becomes confirmed: a QI, QM or CSA chooses it and gives a reason."""
    m = get_models(request)
    with write(request) as s:
        need(s.get(Complaint, complaint_id), "complaint")
        if body.decision == "cannot_determine":
            bc.mark_cannot_determine(s, complaint_id, user["username"], user["role"], body.reason)
        else:
            if not body.batch_id:
                raise ValidationFailed("batch_id is required to confirm a batch")
            builder = ProfileBuilder(s, m.index, m.tax)
            pipeline.confirm_batch(s, m, complaint_id, body.batch_id, user["username"], user["role"],
                                   body.reason, builder)
        for mm in memberships(s, complaint_id):
            store_incident_score(s, mm.incident_id, user["username"])
        return {"batch": views.batch_candidates(s, complaint_id),
                "incidents": [views.incident_summary(s, s.get(Incident, mm.incident_id), user["role"])
                              for mm in memberships(s, complaint_id)]}


@router.post("/complaints/{complaint_id}/acknowledge")
def acknowledge(complaint_id: str, request: Request, user: dict = require("remedy.manage")):
    with write(request) as s:
        c = sla.acknowledge(s, complaint_id, user["username"], user["role"])
        return {"complaint_id": c.id, "acknowledged_at": c.acknowledged_at, "acknowledged_by": c.acknowledged_by,
                "sla": sla.sla_clock(s, c.id, load_policy(s))}


@router.get("/review-queue")
def review_queue(request: Request, limit: int | None = None, user: dict = require("complaint.view")):
    limit, _ = page(limit, 0)
    with read(request) as s:
        rows = review.review_queue(s, limit)
        return {"items": [views.complaint_view(s, c, user["role"], with_batch=False) for c in rows]}


@router.post("/complaints/{complaint_id}/labels")
def correct_label(complaint_id: str, body: LabelIn, request: Request, user: dict = require("complaint.view")):
    m = get_models(request)
    with write(request) as s:
        need(s.get(Complaint, complaint_id), "complaint")
        lab = review.record_correction(s, m.tax, complaint_id, body.label, user["username"], user["role"])
        return {"complaint_id": complaint_id, "label": lab.label, "reviewer": lab.reviewer}
