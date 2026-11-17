"""Recurring-risk checklists (FR-076) and the advisory prediction (FR-077)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from zerotrace.analytics import checklist as cl_mod
from zerotrace.analytics import predictive
from zerotrace.api.deps import need, read, write
from zerotrace.models import Checklist
from zerotrace.rbac import require

router = APIRouter()


class GenerateIn(BaseModel):
    line: str
    period: str | None = None


class DoneIn(BaseModel):
    note: str


@router.get("/checklists")
def list_checklists(request: Request, user: dict = require("dashboard.read")):
    with read(request) as s:
        rows = s.scalars(select(Checklist).order_by(Checklist.created_at.desc()).limit(50))
        return {"checklists": [cl_mod.view(s, c) for c in rows]}


@router.get("/checklists/{checklist_id}")
def get_checklist(checklist_id: str, request: Request, user: dict = require("dashboard.read")):
    with read(request) as s:
        return cl_mod.view(s, need(s.get(Checklist, checklist_id), "checklist"))


@router.post("/checklists/generate")
def generate_checklist(body: GenerateIn, request: Request, user: dict = require("incident.write")):
    with write(request) as s:
        return cl_mod.view(s, cl_mod.generate(s, body.line, user["username"], user["role"], body.period))


@router.post("/checklists/{checklist_id}/publish")
def publish_checklist(checklist_id: str, request: Request, user: dict = require("checklist.publish")):
    with write(request) as s:
        return cl_mod.view(s, cl_mod.publish(s, checklist_id, user["username"], user["role"]))


@router.post("/checklists/items/{item_id}/done")
def item_done(item_id: str, body: DoneIn, request: Request, user: dict = require("task.complete")):
    with write(request) as s:
        cl_mod.mark_done(s, item_id, user["username"], user["role"], body.note)
        item = s.get(cl_mod.ChecklistItem, item_id)
        return cl_mod.view(s, s.get(Checklist, item.checklist_id))


@router.get("/analytics/predictions")
def predictions(request: Request, user: dict = require("dashboard.read")):
    with read(request) as s:
        return predictive.evaluate(s)
