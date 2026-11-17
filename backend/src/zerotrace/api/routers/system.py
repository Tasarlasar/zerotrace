"""Health, login, alerts, audit, model registry, read-only config and nightly-style jobs."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import or_, select

from zerotrace import audit, auth, config, rbac
from zerotrace.api.deps import need, page, read, write
from zerotrace.models import Alert, AuditEvent, CheckTemplate, ConfigVersion, ImportJob, MappingProfile
from zerotrace.rbac import require
from zerotrace.resolution import sla
from zerotrace.resolution.policy import load_policy

router = APIRouter()


class LoginIn(BaseModel):
    username: str
    password: str


@router.get("/health")
def health(request: Request):
    with read(request) as s:
        ok, bad = audit.verify_chain(s)
    return {"status": "ok", "models_loaded": getattr(request.app.state, "models", None) is not None,
            "audit_chain_ok": ok, "time": datetime.now()}


@router.post("/auth/login")
def login(body: LoginIn, request: Request):
    with write(request) as s:
        token = auth.login(s, body.username, body.password)
        user = auth.authenticate(s, token)
        audit.record(s, user.username, "auth.login", f"user:{user.id}", None, {"role": user.role})
        return {"token": token, "username": user.username, "role": user.role,
                "permissions": sorted(rbac.PERMISSIONS[user.role])}


@router.get("/auth/me")
def me(user: dict = require("dashboard.read")):
    return {**user, "permissions": sorted(rbac.PERMISSIONS[user["role"]])}


# ------------------------------------------------------------------ alerts (FR-093)
@router.get("/alerts")
def alerts(request: Request, unacknowledged: bool = False, limit: int | None = None,
           user: dict = require("dashboard.read")):
    limit, _ = page(limit, 0)
    with read(request) as s:
        q = select(Alert).where(or_(Alert.target_role.is_(None), Alert.target_role == user["role"]))
        if unacknowledged:
            q = q.where(Alert.acknowledged_by.is_(None))
        rows = list(s.scalars(q.order_by(Alert.created_at.desc()).limit(limit)))
        unread = sum(1 for a in rows if a.acknowledged_by is None)
        return {"unread": unread, "alerts": [
            {"id": a.id, "kind": a.kind, "severity": a.severity, "message": a.message,
             "incident_id": a.incident_id, "complaint_id": a.complaint_id, "created_at": a.created_at,
             "acknowledged_by": a.acknowledged_by} for a in rows]}


@router.post("/alerts/{alert_id}/acknowledge")
def ack_alert(alert_id: str, request: Request, user: dict = require("dashboard.read")):
    with write(request) as s:
        a = need(s.get(Alert, alert_id), "alert")
        if a.acknowledged_by is None:
            a.acknowledged_by = user["username"]
        return {"id": a.id, "acknowledged_by": a.acknowledged_by}


# ------------------------------------------------------------------ audit, models, config
@router.get("/audit")
def audit_events(request: Request, entity: str | None = None, limit: int | None = None, offset: int | None = None,
                 user: dict = require("audit.read")):
    limit, offset = page(limit, offset)
    with read(request) as s:
        q = select(AuditEvent).order_by(AuditEvent.id.desc())
        if entity:
            q = q.where(AuditEvent.entity == entity)
        rows = list(s.scalars(q.limit(limit).offset(offset)))
        ok, bad = audit.verify_chain(s)
        return {"chain_ok": ok, "first_bad_event": bad, "events": [
            {"id": e.id, "at": e.at, "actor": e.actor, "action": e.action, "entity": e.entity,
             "before": e.before, "after": e.after, "hash": e.hash[:12]} for e in rows]}


@router.get("/models")
def model_registry(request: Request, user: dict = require("dashboard.read")):
    m = getattr(request.app.state, "models", None)
    with read(request) as s:
        versions = [{"name": c.name, "version": c.version, "created_at": c.created_at, "reason": c.reason}
                    for c in s.scalars(select(ConfigVersion).order_by(ConfigVersion.name, ConfigVersion.version))]
    out = {"config_versions": versions, "models": None, "categories": []}
    if m is not None:
        out["models"] = {"embedding": m.provider.version, "classifier": getattr(m.classifier, "version", None),
                         "taxonomy_version": m.tax.version, "novelty_threshold": m.novelty.threshold,
                         "novelty_percentile": m.novelty.percentile, "review_threshold": m.tax.review_threshold,
                         "llm": "off (template drafts only)"}
        out["categories"] = [c for c in m.tax.categories if c != "unclassified_novel"]
    return out


@router.get("/config/risk")
def risk_config(request: Request, user: dict = require("config.view")):
    return config.load_yaml("risk")


@router.get("/config/policy")
def policy_config(request: Request, user: dict = require("config.view")):
    with read(request) as s:
        p = load_policy(s)
        return {"version": p.version, "fallback": p.fallback, "data": p.data}


@router.get("/check-templates")
def check_templates(request: Request, user: dict = require("library.view")):
    with read(request) as s:
        rows = s.scalars(select(CheckTemplate).order_by(CheckTemplate.domain, CheckTemplate.code))
        return {"templates": [{"code": t.code, "domain": t.domain, "title": t.title, "status": t.status,
                               "owner_role": t.owner_role, "yield_prior": t.yield_prior, "uses": t.uses,
                               "found": t.found, "why": t.why, "applicability": t.applicability} for t in rows]}


@router.get("/imports")
def imports(request: Request, user: dict = require("import.write")):
    with read(request) as s:
        jobs = s.scalars(select(ImportJob).order_by(ImportJob.started_at.desc()).limit(50))
        profiles = s.scalars(select(MappingProfile))
        return {"jobs": [{"id": j.id, "kind": j.kind, "status": j.status, "counts": j.counts,
                          "started_at": j.started_at} for j in jobs],
                "mapping_profiles": [{"id": p.id, "name": p.name} for p in profiles]}


# ------------------------------------------------------------------ jobs
@router.post("/jobs/deadline-check")
def deadline_check(request: Request, user: dict = require("task.notify")):
    """SLA warnings and breaches, due-soon and overdue check tasks. Run on demand or from a scheduler."""
    from zerotrace.investigation import tasks
    with write(request) as s:
        made = sla.check_slas(s, load_policy(s))
        due = tasks.notify_due(s)
        return {"sla_alerts": made, "task_alerts": due}
