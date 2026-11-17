"""Customer resolution: recommended remedies, drafts and the human approval steps (gate H2)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from zerotrace.api import views
from zerotrace.api.deps import need, read, write
from zerotrace.models import ApprovalTask, Draft, Incident, Resolution
from zerotrace.rbac import require
from zerotrace.resolution import drafts as drafts_mod
from zerotrace.resolution import remedies, safety
from zerotrace.resolution.policy import load_policy

router = APIRouter()


class ReasonIn(BaseModel):
    reason: str


class AdvanceIn(BaseModel):
    to: str
    note: str = ""


class ProposeIn(BaseModel):
    proactive: bool = False


class SafetyAckIn(BaseModel):
    note: str


def _one(s, rid: str, role: str) -> dict:
    r = need(s.get(Resolution, rid), "resolution")
    return views.resolution_view(s, r, role, load_policy(s))


@router.get("/incidents/{incident_id}/resolutions")
def resolutions(incident_id: str, request: Request, user: dict = require("resolution.view")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        return views.resolutions_view(s, incident_id, user["role"])


@router.post("/incidents/{incident_id}/resolutions/propose")
def propose(incident_id: str, body: ProposeIn, request: Request, user: dict = require("remedy.propose")):
    """Create blocked proposals for every complaining customer. `proactive` also proposes outreach to
    customers in scope who have not complained. Nothing is approved, offered or sent."""
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        remedies.propose_for_incident(s, incident_id, load_policy(s), user["username"], proactive=body.proactive)
        return views.resolutions_view(s, incident_id, user["role"])


@router.post("/resolutions/{resolution_id}/approve")
def approve(resolution_id: str, body: ReasonIn, request: Request, user: dict = require("resolution.view")):
    """A person approves. The tier decides who may: CSA tiers 0 and 1, QM all but the commercial part of tier 3."""
    with write(request) as s:
        remedies.approve_resolution(s, resolution_id, user["username"], user["role"], body.reason)
        return _one(s, resolution_id, user["role"])


@router.post("/resolutions/{resolution_id}/reject")
def reject(resolution_id: str, body: ReasonIn, request: Request, user: dict = require("resolution.view")):
    with write(request) as s:
        remedies.reject_resolution(s, resolution_id, user["username"], user["role"], body.reason)
        return _one(s, resolution_id, user["role"])


@router.post("/resolutions/{resolution_id}/advance")
def advance(resolution_id: str, body: AdvanceIn, request: Request, user: dict = require("remedy.manage")):
    with write(request) as s:
        remedies.advance(s, resolution_id, body.to, user["username"], user["role"], body.note)
        return _one(s, resolution_id, user["role"])


@router.post("/resolutions/{resolution_id}/waive")
def waive(resolution_id: str, body: ReasonIn, request: Request, user: dict = require("remedy.waive")):
    with write(request) as s:
        remedies.waive(s, resolution_id, user["username"], user["role"], body.reason)
        return _one(s, resolution_id, user["role"])


@router.post("/drafts/{draft_id}/approve")
def approve_draft(draft_id: str, request: Request, user: dict = require("message.approve")):
    with write(request) as s:
        d = drafts_mod.approve_draft(s, draft_id, user["username"], user["role"])
        return views.draft_view(d)


@router.post("/drafts/{draft_id}/send")
def send_draft(draft_id: str, request: Request, user: dict = require("message.send_approved")):
    """Writes the approved message to the outbox. Refused unless a person approved this draft."""
    with write(request) as s:
        need(s.get(Draft, draft_id), "draft")
        d = drafts_mod.send_approved(s, draft_id, user["username"], user["role"])
        return views.draft_view(d)


@router.post("/approval-tasks/{task_id}/safety-acknowledge")
def acknowledge_safety(task_id: str, body: SafetyAckIn, request: Request, user: dict = require("safety.acknowledge")):
    with write(request) as s:
        need(s.get(ApprovalTask, task_id), "task")
        t = safety.acknowledge_safety(s, task_id, user["username"], user["role"], body.note)
        return {"id": t.id, "status": t.status, "decided_by": t.decided_by}


@router.get("/resolutions")
def my_resolutions(request: Request, status: str = "proposed", limit: int = 50, user: dict = require("resolution.view")):
    with read(request) as s:
        policy = load_policy(s)
        rows = s.scalars(select(Resolution).where(Resolution.status == status).order_by(Resolution.created_at).limit(
            max(1, min(limit, 200))))
        return {"resolutions": [views.resolution_view(s, r, user["role"], policy) for r in rows]}
