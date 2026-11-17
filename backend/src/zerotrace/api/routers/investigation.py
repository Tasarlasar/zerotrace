"""Investigation workspace: check plan, tasks, hypotheses, evidence and verification."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from zerotrace.api import views
from zerotrace.api.deps import models as get_models
from zerotrace.api.deps import need, read, write
from zerotrace.investigation import hypotheses as hyp
from zerotrace.investigation import learning, log_evidence, plan, similar, tasks
from zerotrace.models import ApprovalTask, CheckTask, Evidence, Hypothesis, Incident
from zerotrace.notifications.alerts import raise_alert
from zerotrace.rbac import require
from zerotrace.risk.scoring import store_incident_score

router = APIRouter()


class PlanIn(BaseModel):
    expected_version: int | None = None


class AssignIn(BaseModel):
    owner: str
    due: datetime


class CompleteIn(BaseModel):
    result: str | None = None
    outcome: str | None = None
    not_available_reason: str | None = None


class HypothesisIn(BaseModel):
    statement: str
    domain: str | None = None


class StateIn(BaseModel):
    state: str
    reason: str


class ReasonIn(BaseModel):
    reason: str


class EvidenceIn(BaseModel):
    source_ref: str
    description: str
    weight: str = "low"
    source_kind: str = "other"
    observed_value: str | None = None


class LinkIn(BaseModel):
    evidence_id: str
    direction: str
    weight: str | None = None
    note: str | None = None


class LogWindowIn(BaseModel):
    run_ref: str
    parameter: str


class ProposalDecisionIn(BaseModel):
    approve: bool
    reason: str


@router.get("/incidents/{incident_id}/check-plan")
def get_plan(incident_id: str, request: Request, user: dict = require("task.complete")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        return views.plan_view(s, incident_id)


@router.post("/incidents/{incident_id}/check-plan")
def make_plan(incident_id: str, body: PlanIn, request: Request, user: dict = require("incident.write")):
    """Generate the ordered checks. A stale `expected_version` returns 409 with the current version."""
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        plan.create_plan(s, incident_id, user["username"], user["role"], body.expected_version)
        return views.plan_view(s, incident_id)


@router.post("/incidents/{incident_id}/check-plan/reorder")
def reorder_plan(incident_id: str, body: PlanIn, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        plan.refresh_after_evidence(s, incident_id, user["username"], user["role"], body.expected_version)
        return views.plan_view(s, incident_id)


@router.post("/tasks/{task_id}/assign")
def assign(task_id: str, body: AssignIn, request: Request, user: dict = require("task.assign")):
    with write(request) as s:
        t = tasks.assign_task(s, task_id, body.owner, body.due, user["username"], user["role"])
        return {"id": t.id, "owner": t.owner, "due": t.due, "status": t.status}


@router.post("/tasks/{task_id}/complete")
def complete(task_id: str, body: CompleteIn, request: Request, user: dict = require("task.complete")):
    with write(request) as s:
        need(s.get(CheckTask, task_id), "task")
        t = tasks.complete_task(s, task_id, user["username"], user["role"], body.result, body.outcome,
                                body.not_available_reason)
        return {"id": t.id, "status": t.status, "outcome": t.outcome}


@router.get("/incidents/{incident_id}/investigation")
def investigation(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        return views.hypotheses_view(s, incident_id)


@router.post("/incidents/{incident_id}/hypotheses")
def add_hypothesis(incident_id: str, body: HypothesisIn, request: Request, user: dict = require("hypothesis.write")):
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        h = hyp.create_hypothesis(s, incident_id, body.statement, body.domain, user["username"], user["role"])
        return {"id": h.id, "state": h.state}


@router.post("/hypotheses/{hypothesis_id}/state")
def set_state(hypothesis_id: str, body: StateIn, request: Request, user: dict = require("hypothesis.write")):
    with write(request) as s:
        h = hyp.set_state(s, hypothesis_id, body.state, user["username"], user["role"], body.reason)
        return {"id": h.id, "state": h.state}


@router.post("/hypotheses/{hypothesis_id}/propose-cause")
def propose_cause(hypothesis_id: str, body: ReasonIn, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        h = hyp.propose_cause(s, hypothesis_id, user["username"], user["role"], body.reason)
        return {"id": h.id, "state": h.state, "proposed_cause": h.proposed_cause}


@router.post("/hypotheses/{hypothesis_id}/verify")
def verify(hypothesis_id: str, body: ReasonIn, request: Request, user: dict = require("hypothesis.verify")):
    """QM only. Needs high-weight, source-referenced evidence that does not come from the complaints."""
    with write(request) as s:
        h = hyp.verify_hypothesis(s, hypothesis_id, user["username"], user["role"], body.reason)
        return {"id": h.id, "state": h.state, "verified_by": h.verified_by}


@router.post("/incidents/{incident_id}/evidence")
def add_evidence(incident_id: str, body: EvidenceIn, request: Request, user: dict = require("evidence.write")):
    with write(request) as s:
        ev = hyp.add_evidence(s, incident_id, body.source_ref, body.description, body.weight, body.source_kind,
                              user["username"], user["role"], observed_value=body.observed_value)
        inc = s.get(Incident, incident_id)
        raise_alert(s, "new_evidence", "info", f"New evidence on '{inc.title}': {ev.description[:90]}",
                    incident_id=incident_id, target_role="QM", dedupe_key=f"evidence:{ev.id}")
        return views.evidence_view(ev)


@router.post("/incidents/{incident_id}/evidence/log-window")
def log_window(incident_id: str, body: LogWindowIn, request: Request, user: dict = require("evidence.write")):
    """Attach the out-of-specification window of a process log; widens the suspect serial range."""
    with write(request) as s:
        ev = log_evidence.attach_log_window(s, incident_id, body.run_ref, body.parameter, user["username"], user["role"])
        store_incident_score(s, incident_id, user["username"])
        raise_alert(s, "new_evidence", "info", f"New evidence: {ev.description[:110]}", incident_id=incident_id,
                    target_role="QM", dedupe_key=f"evidence:{ev.id}")
        return views.evidence_view(ev)


@router.post("/hypotheses/{hypothesis_id}/evidence-links")
def link(hypothesis_id: str, body: LinkIn, request: Request, user: dict = require("hypothesis.write")):
    with write(request) as s:
        need(s.get(Hypothesis, hypothesis_id), "hypothesis")
        need(s.get(Evidence, body.evidence_id), "evidence")
        lk = hyp.link_evidence(s, hypothesis_id, body.evidence_id, body.direction, user["username"], user["role"],
                               body.weight, body.note)
        return {"id": lk.id, "direction": lk.direction, "weight": lk.weight}


@router.post("/evidence-links/{link_id}/resolve")
def resolve_contradiction(link_id: str, body: ReasonIn, request: Request, user: dict = require("hypothesis.write")):
    with write(request) as s:
        lk = hyp.resolve_contradiction(s, link_id, user["username"], user["role"], body.reason)
        return {"id": lk.id, "resolved": lk.resolved}


@router.get("/incidents/{incident_id}/similar-incidents")
def similar_incidents(incident_id: str, request: Request, user: dict = require("incident.view")):
    m = get_models(request)
    with read(request) as s:
        inc = need(s.get(Incident, incident_id), "incident")
        text = " ".join(c["text"] for c in views.members_view(s, incident_id, user["role"])[:3]) or inc.title
        return {"similar": [x for x in similar.similar_incidents(s, text, m, k=4) if x.get("incident_id") != incident_id]}


@router.get("/template-proposals")
def proposals(request: Request, user: dict = require("library.approve")):
    with read(request) as s:
        return {"tasks": [t for t in views.approval_tasks_view(s, None, None, "pending") if t["kind"].startswith("library_")]}


@router.post("/template-proposals/{task_id}/decision")
def decide_proposal(task_id: str, body: ProposalDecisionIn, request: Request, user: dict = require("library.approve")):
    with write(request) as s:
        need(s.get(ApprovalTask, task_id), "proposal")
        t = learning.decide_proposal(s, task_id, body.approve, user["username"], user["role"], body.reason)
        return {"id": t.id, "status": t.status}


@router.get("/incidents/{incident_id}/tasks")
def incident_tasks(incident_id: str, request: Request, user: dict = require("task.complete")):
    with read(request) as s:
        rows = s.scalars(select(CheckTask).where(
            CheckTask.incident_id == incident_id, CheckTask.status.in_(("open", "assigned"))))
        return {"tasks": [{"id": t.id, "title": t.title, "owner": t.owner, "due": t.due, "status": t.status} for t in rows]}
