"""Incident command centre: ranked list, detail, members, explanation, scope, state changes, dossier."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from zerotrace.api import views
from zerotrace.api.deps import models as get_models
from zerotrace.api.deps import need, page, read, write
from zerotrace.correlation import curation
from zerotrace.correlation.scorer import ProfileBuilder
from zerotrace.investigation import capa as capa_mod
from zerotrace.investigation import containment
from zerotrace.investigation import state as sm
from zerotrace.models import AuditEvent, Capa, Incident, MaterialLot
from zerotrace.rbac import require
from zerotrace.risk.scoring import store_incident_score
from zerotrace.trace import exports
from zerotrace.trace import genealogy as gen
from zerotrace.trace.scope import build_scope

router = APIRouter()
OPEN_EXCLUDED = ("merged",)


class TransitionIn(BaseModel):
    to: str
    reason: str


class MergeIn(BaseModel):
    source_id: str
    reason: str


class SplitIn(BaseModel):
    complaint_ids: list[str]
    reason: str


class RemoveIn(BaseModel):
    complaint_id: str
    reason: str


class DecideIn(BaseModel):
    approve: bool
    reason: str


@router.get("/incidents")
def list_incidents(request: Request, status: str | None = None, limit: int | None = None, offset: int | None = None,
                   include_closed: bool = False, user: dict = require("dashboard.read")):
    """Ranked by risk + 10 x uncertainty. Risk and uncertainty are separate fields."""
    limit, offset = page(limit, offset)
    with read(request) as s:
        q = select(Incident).where(Incident.status.notin_(OPEN_EXCLUDED))
        if status:
            q = q.where(Incident.status == status)
        elif not include_closed:
            q = q.where(Incident.status.notin_(("closed", "dismissed")))
        rows = [views.incident_summary(s, i, user["role"]) for i in s.scalars(q)]
        rows.sort(key=lambda r: (-(r["sort_key"] if r["sort_key"] is not None else -1), r["created_at"]))
        return {"total": len(rows), "limit": limit, "offset": offset, "items": rows[offset:offset + limit],
                "ranking": "risk + 10 x uncertainty (risk and uncertainty are shown separately)"}


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str, request: Request, user: dict = require("dashboard.read")):
    with read(request) as s:
        inc = need(s.get(Incident, incident_id), "incident")
        return views.incident_detail(s, inc, user["role"])


@router.get("/incidents/{incident_id}/members")
def members(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        return {"incident_id": incident_id, "members": views.members_view(s, incident_id, user["role"])}


@router.get("/incidents/{incident_id}/explanation")
def explanation(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        inc = need(s.get(Incident, incident_id), "incident")
        return {"incident_id": incident_id, "novel": bool(inc.novelty_flag), "links": views.pair_links(s, incident_id),
                "members": [{"source_id": m["source_id"], "membership": m["membership"], "link_score": m["link_score"],
                             "summary": (m["link_explanation"] or {}).get("summary"),
                             "terms": (m["link_explanation"] or {}).get("terms")}
                            for m in views.members_view(s, incident_id, user["role"])]}


@router.get("/incidents/{incident_id}/scope")
def scope(incident_id: str, request: Request, user: dict = require("incident.view")):
    """Recomputes the derived scope rows from the current links, then returns them grouped."""
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        sc = build_scope(s, incident_id)
        return views.scope_view(s, incident_id, sc, user["role"])


@router.get("/incidents/{incident_id}/export")
def export_affected(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        text, counts = exports.export_affected_csv(s, incident_id, user["role"])
        return {"counts": counts, "csv": text}


@router.post("/incidents/{incident_id}/transition")
def transition(incident_id: str, body: TransitionIn, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        inc = sm.transition(s, incident_id, body.to, user["username"], user["role"], body.reason)
        return views.incident_detail(s, inc, user["role"])


@router.post("/incidents/{incident_id}/rescore")
def rescore(incident_id: str, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        store_incident_score(s, incident_id, user["username"])
        return views.incident_detail(s, s.get(Incident, incident_id), user["role"])


@router.post("/incidents/{incident_id}/merge")
def merge(incident_id: str, body: MergeIn, request: Request, user: dict = require("incident.write")):
    m = get_models(request)
    with write(request) as s:
        builder = ProfileBuilder(s, m.index, m.tax)
        curation.merge_incidents(s, incident_id, body.source_id, body.reason, user["username"], user["role"], builder)
        return views.incident_detail(s, s.get(Incident, incident_id), user["role"])


@router.post("/incidents/{incident_id}/split")
def split(incident_id: str, body: SplitIn, request: Request, user: dict = require("incident.write")):
    m = get_models(request)
    with write(request) as s:
        builder = ProfileBuilder(s, m.index, m.tax)
        res = curation.split_incident(s, incident_id, body.complaint_ids, body.reason, user["username"],
                                      user["role"], builder, m.cfg)
        return {"result": {k: v for k, v in res.items() if isinstance(v, str | int | list)},
                "incident": views.incident_detail(s, s.get(Incident, incident_id), user["role"])}


@router.post("/incidents/{incident_id}/remove-member")
def remove_member(incident_id: str, body: RemoveIn, request: Request, user: dict = require("incident.write")):
    m = get_models(request)
    with write(request) as s:
        builder = ProfileBuilder(s, m.index, m.tax)
        curation.remove_member(s, incident_id, body.complaint_id, body.reason, user["username"], user["role"],
                               builder, m.cfg)
        return views.incident_detail(s, s.get(Incident, incident_id), user["role"])


# ------------------------------------------------------------------ containment (a recommendation, never an action)
@router.get("/incidents/{incident_id}/containment")
def get_containment(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        need(s.get(Incident, incident_id), "incident")
        return {"tasks": [t for t in views.approval_tasks_view(s, incident_id, None, None) if t["kind"] == "containment"]}


@router.post("/incidents/{incident_id}/containment/recommend")
def recommend_containment(incident_id: str, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        t = containment.recommend_containment(s, incident_id, user["username"])
        return {"task_id": t.id, "status": t.status, "summary": t.summary, "payload": t.payload}


@router.post("/approval-tasks/{task_id}/containment")
def decide_containment(task_id: str, body: DecideIn, request: Request, user: dict = require("containment.approve")):
    """A QM approves or rejects the hold. ZeroTrace changes no stock status anywhere."""
    with write(request) as s:
        t = containment.decide_containment(s, task_id, body.approve, user["username"], user["role"], body.reason)
        return {"id": t.id, "status": t.status, "decided_by": t.decided_by}


@router.get("/approval-tasks")
def approval_tasks(request: Request, status: str | None = "pending", user: dict = require("dashboard.read")):
    with read(request) as s:
        return {"tasks": views.approval_tasks_view(s, None, user["role"], status)}


# ------------------------------------------------------------------ CAPA
class CapaIn(BaseModel):
    description: str
    owner: str
    due: str
    rationale: str
    scope: str
    verification_method: str
    effectiveness_review_date: str
    hypothesis_id: str | None = None
    acknowledge_prior_failures: bool = False


@router.get("/incidents/{incident_id}/capas")
def capas(incident_id: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        rows = s.scalars(select(Capa).where(Capa.incident_id == incident_id).order_by(Capa.created_at))
        return {"capas": [{"id": c.id, "description": c.description, "owner": c.owner, "due": c.due, "status": c.status,
                           "scope": c.scope, "verification_method": c.verification_method,
                           "effectiveness_review_date": c.effectiveness_review_date, "effectiveness": c.effectiveness,
                           "approved_by": c.approved_by} for c in rows]}


@router.post("/incidents/{incident_id}/capas")
def create_capa(incident_id: str, body: CapaIn, request: Request, user: dict = require("capa.write")):
    from datetime import datetime
    with write(request) as s:
        need(s.get(Incident, incident_id), "incident")
        spec = body.model_dump(exclude={"acknowledge_prior_failures"})
        for k in ("due", "effectiveness_review_date"):
            spec[k] = datetime.fromisoformat(spec[k])
        c = capa_mod.create_capa(s, incident_id, spec, user["username"], user["role"], body.acknowledge_prior_failures)
        return {"id": c.id, "status": c.status}


@router.post("/capas/{capa_id}/approve")
def approve_capa(capa_id: str, body: DecideIn, request: Request, user: dict = require("capa.approve")):
    with write(request) as s:
        c = capa_mod.approve_capa(s, capa_id, user["username"], user["role"], body.reason)
        return {"id": c.id, "status": c.status}


# ------------------------------------------------------------------ trace and dossier
@router.get("/trace/lot/{lot_code}")
def trace_lot(lot_code: str, request: Request, user: dict = require("incident.view")):
    with read(request) as s:
        lot = need(s.scalars(select(MaterialLot).where(MaterialLot.lot_code == lot_code)).first(), "material lot")
        fwd = gen.forward_from_lot(s, lot.id)
        return {"lot_code": lot_code,
                "batches": [{k: b[k] for k in ("product_code", "batch_code") if k in b} for b in fwd["batches"]],
                "customers": sorted({c["customer_ref"] for c in fwd["customers"].values()}),
                "deliveries": len(fwd["deliveries"])}


@router.get("/incidents/{incident_id}/dossier")
def dossier(incident_id: str, request: Request, user: dict = require("incident.view")):
    """Everything known about one incident as one JSON document (NFR-025)."""
    with write(request) as s:
        inc = need(s.get(Incident, incident_id), "incident")
        sc = build_scope(s, incident_id)
        events = s.scalars(select(AuditEvent).where(AuditEvent.entity == f"incident:{incident_id}")
                           .order_by(AuditEvent.id))
        return {
            "incident": views.incident_detail(s, inc, user["role"]),
            "members": views.members_view(s, incident_id, user["role"]),
            "explanation": views.pair_links(s, incident_id),
            "scope": views.scope_view(s, incident_id, sc, user["role"]),
            "check_plan": views.plan_view(s, incident_id),
            "investigation": views.hypotheses_view(s, incident_id),
            "approval_tasks": views.approval_tasks_view(s, incident_id, None, None),
            "resolutions": views.resolutions_view(s, incident_id, user["role"]),
            "audit": [{"at": e.at, "actor": e.actor, "action": e.action, "after": e.after} for e in events],
        }
