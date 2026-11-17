"""Quality overview: Pareto, trends, recurring issues, KPIs."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request

from zerotrace import rbac
from zerotrace.analytics import kpis as kpi_mod
from zerotrace.analytics import pareto as pareto_mod
from zerotrace.analytics import ranking as ranking_mod
from zerotrace.api.deps import read
from zerotrace.errors import ValidationFailed
from zerotrace.rbac import require

router = APIRouter()


def _d(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationFailed(f"bad date {value!r}; use YYYY-MM-DD") from exc


@router.get("/analytics/pareto")
def pareto(request: Request, dimension: str = "category", start: str | None = None, end: str | None = None,
           user: dict = require("dashboard.read")):
    if dimension not in ("category", "product", "customer"):
        raise ValidationFailed("dimension must be category, product or customer")
    with read(request) as s:
        return pareto_mod.pareto(s, dimension, _d(start), _d(end),
                                 redact_customers=not rbac.can(user["role"], "complaint.view"))


@router.get("/analytics/trends")
def trends(request: Request, category: str | None = None, start: str | None = None, end: str | None = None,
           user: dict = require("dashboard.read")):
    with read(request) as s:
        return pareto_mod.trends(s, _d(start), _d(end), category)


@router.get("/analytics/chronic")
def chronic(request: Request, user: dict = require("dashboard.read")):
    with read(request) as s:
        return pareto_mod.chronic(s)


@router.get("/analytics/risk-ranking")
def risk_ranking(request: Request, limit: int = 10, user: dict = require("dashboard.read")):
    with read(request) as s:
        return ranking_mod.risk_ranking(s, limit=max(1, min(limit, 100)))
@router.get("/kpis")
def kpis(request: Request, months: int = 12, user: dict = require("dashboard.read")):
    with read(request) as s:
        return kpi_mod.compute_kpis(s, months=max(1, min(months, 240)))
