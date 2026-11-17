"""Incident risk and uncertainty (TRD section 10, FR-080..082).

Risk = 100 * (wS*S + wE*E + wR*Rc + wT*T + wA*A), all factors in [0, 1].
Uncertainty U is computed and shown separately. It never lowers Risk (hard gate H5); it only
adds a bounded amount to the queue sort key: sort_key = Risk + queue_sort_u_factor * U.

The weights are a starting assumption from the TRD, not a validated risk model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zerotrace import audit, config
from zerotrace.correlation.incidents import incident_members
from zerotrace.incident_facts import complaint_categories, scope_rows, severity_of
from zerotrace.models import (
    Complaint,
    ComplaintLabel,
    ConfigVersion,
    Incident,
)
from zerotrace.nlp.rules import load_rules
from zerotrace.nlp.taxonomy import load_taxonomy
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace import genealogy as gen
from zerotrace.trace.scope import find_gaps

FACTORS = ("S", "E", "Rc", "T", "A")


@dataclass
class RiskResult:
    risk: float
    band: str
    factors: dict[str, float]
    contributions: dict[str, float]
    override: str | None = None


@dataclass
class Uncertainty:
    value: float
    label: str
    terms: dict[str, float]
    contributions: dict[str, float]
    gaps: list[dict] = field(default_factory=list)


def band_of(risk: float, bands: dict) -> str:
    if risk >= bands["critical"]:
        return "Critical"
    if risk >= bands["high"]:
        return "High"
    if risk >= bands["medium"]:
        return "Medium"
    return "Low"


def exposure_factor(units: float, e_ref: float) -> float:
    return min(1.0, math.log(1 + max(units, 0)) / math.log(1 + e_ref))


def recurrence_factor(n: int) -> float:
    return 1 - math.exp(-max(n, 0) / 3)


def compute_risk(factors: dict[str, float], cfg: dict, safety_flag: bool = False) -> RiskResult:
    """Pure formula from TRD 10.1. Factors outside [0, 1] are rejected, not clipped."""
    for k in FACTORS:
        if not 0.0 <= factors[k] <= 1.0:
            raise ValueError(f"factor {k}={factors[k]} outside [0, 1]")
    w = cfg["weights"]
    contrib = {k: 100 * w[k] * factors[k] for k in FACTORS}
    risk = sum(contrib.values())
    band = band_of(risk, cfg["bands"])
    override = None
    if safety_flag:
        override = "safety-flagged complaint forces Critical regardless of score"
        band = "Critical"
    return RiskResult(round(risk, 2), band, dict(factors),
                      {k: round(v, 2) for k, v in contrib.items()}, override)


def uncertainty_label(u: float, cfg: dict) -> str:
    lab = cfg.get("uncertainty_labels", {"low_below": 0.25, "high_above": 0.5})
    if u < lab["low_below"]:
        return "Low"
    return "High" if u > lab["high_above"] else "Medium"


def compute_uncertainty(terms: dict[str, float], cfg: dict, gaps: list[dict] | None = None) -> Uncertainty:
    w = cfg["uncertainty_weights"]
    for k in w:
        if not 0.0 <= terms[k] <= 1.0:
            raise ValueError(f"uncertainty term {k}={terms[k]} outside [0, 1]")
    contrib = {k: w[k] * terms[k] for k in w}
    u = round(sum(contrib.values()), 4)
    return Uncertainty(u, uncertainty_label(u, cfg), dict(terms),
                       {k: round(v, 4) for k, v in contrib.items()}, gaps or [])


def sort_key(risk: float, u: float, cfg: dict) -> float:
    return round(risk + cfg.get("queue_sort_u_factor", 10) * u, 2)


# ----------------------------------------------------------------- reading the database
def load_risk_cfg(session: Session) -> dict:
    """Load risk.yaml and record its version. An invalid file raises ConfigInvalid and the last
    stored version stays in force (the caller may use `last_valid_risk_cfg`)."""
    data = dict(config.register_config(session, "risk", reason="risk run"))
    last = session.scalars(select(ConfigVersion).where(ConfigVersion.name == "risk")
                           .order_by(ConfigVersion.version.desc())).first()
    data["_version"] = last.version if last else None
    return data


def last_valid_risk_cfg(session: Session) -> dict:
    last = session.scalars(select(ConfigVersion).where(ConfigVersion.name == "risk")
                           .order_by(ConfigVersion.version.desc())).first()
    if last is None:
        raise config.ConfigInvalid("no valid risk configuration stored")
    return {**last.content, "_version": last.version}


def _members(session: Session, incident_id: str) -> list[Complaint]:
    return [session.get(Complaint, m.complaint_id) for m in incident_members(session, incident_id)]


def _recurrence_count(session: Session, complaints: list[Complaint], cats: set[str]) -> int:
    """Similar complaints on the same product in the 24 months before the incident's first one."""
    if not complaints or not cats:
        return 0
    first = min(c.received_at for c in complaints)
    products = {c.product_id for c in complaints if c.product_id}
    own = {c.id for c in complaints}
    q = (select(func.count(func.distinct(Complaint.id)))
         .join(ComplaintLabel, ComplaintLabel.complaint_id == Complaint.id)
         .where(Complaint.product_id.in_(products), ComplaintLabel.label.in_(cats),
                Complaint.received_at < first, Complaint.received_at >= first - timedelta(days=730),
                Complaint.id.notin_(own)))
    return int(session.scalar(q) or 0)


def _units(rows) -> dict[str, int]:
    out = {"confirmed": 0, "potential": 0, "unverified": 0}
    for r in rows:
        if r.entity_type == "delivery":
            out[r.impact_status] += int((r.basis or {}).get("qty") or 0)
    return out


def gather(session: Session, incident_id: str, cfg: dict, trend_signal: float | None = None) -> dict:
    """Read the stored records and return factor inputs, uncertainty inputs and the gap list."""
    tax, rules = load_taxonomy(), load_rules()
    complaints = _members(session, incident_id)
    cats: set[str] = set()
    sev_names = []
    for c in complaints:
        cc = complaint_categories(session, c, rules)
        cats |= cc
        sev_names.append(severity_of(c, cc, tax, cfg))
    scale = cfg["severity_scale"]
    sev = max((scale[s] for s in sev_names), default=0.0)
    rows = scope_rows(session, incident_id)
    units = _units(rows)
    m = cfg["exposure_multipliers"]
    eff_units = sum(units[k] * m[k] for k in units)
    links = [x.link_score for x in incident_members(session, incident_id) if x.link_score is not None]
    firm = {c.id: bc.firm_batch_ids(session, c.id) for c in complaints}
    firm_batches = sorted({b for v in firm.values() for b in v})
    n = max(len(complaints), 1)
    gap_rows = find_gaps(session, incident_id, {c.id: c for c in complaints}, firm)
    dq = [c.dq_score for c in complaints if c.dq_score is not None]
    gen_gaps = no_data = 0
    for b in firm_batches:
        bk = gen.backward(session, b)
        gen_gaps += 1 if bk["gaps"] else 0
        no_data += 0 if bk.get("tests") else 1
    total_units = sum(units.values())
    return {
        "sev_names": sorted(set(sev_names)),
        "factors": {
            "S": sev,
            "E": exposure_factor(eff_units, cfg["e_ref"]),
            "Rc": recurrence_factor(_recurrence_count(session, complaints, cats)),
            "T": 0.0 if trend_signal is None else min(1.0, max(0.0, trend_signal)),
            "A": (sum(links) / len(links)) if links else 0.0,
        },
        "recurrence_n": _recurrence_count(session, complaints, cats),
        "units": units, "effective_units": eff_units,
        "u_terms": {
            "missing_batch_share": sum(1 for c in complaints if not firm[c.id]) / n,
            "unresolved_trace_links_share": (gen_gaps / len(firm_batches)) if firm_batches else 1.0,
            "one_minus_mean_dq": (1 - sum(dq) / len(dq)) if dq else 1.0,
            "missing_test_data_share": (no_data / len(firm_batches)) if firm_batches else 1.0,
            "unverified_exposure_share": (units["unverified"] / total_units) if total_units else 0.0,
        },
        "gaps": [{"kind": g["kind"], "complaint": g.get("complaint"), "why": g["why"]} for g in gap_rows],
        "safety": any(c.safety_flag for c in complaints),
        "trend_note": "no rate baseline yet (anomaly detector not built); T = 0" if trend_signal is None else None,
    }


def score_incident(session: Session, incident_id: str, cfg: dict | None = None,
                   trend_signal: float | None = None) -> dict:
    cfg = cfg or load_risk_cfg(session)
    g = gather(session, incident_id, cfg, trend_signal)
    res = compute_risk(g["factors"], cfg, g["safety"])
    gaps = list(g["gaps"])
    for k, v in g["u_terms"].items():
        if v > 0 and k != "one_minus_mean_dq":
            gaps.append({"kind": k, "complaint": None, "why": f"{k.replace('_', ' ')} = {v:.2f}"})
    unc = compute_uncertainty(g["u_terms"], cfg, gaps)
    return {"risk": res, "uncertainty": unc, "sort_key": sort_key(res.risk, unc.value, cfg),
            "inputs": g, "config_version": cfg.get("_version")}


def store_incident_score(session: Session, incident_id: str, actor: str = "system",
                         cfg: dict | None = None, trend_signal: float | None = None) -> dict:
    """Compute and store the score with the config version used. Old stored scores are never
    changed by editing weights: only this explicit call overwrites an incident's score (FR-082)."""
    out = score_incident(session, incident_id, cfg, trend_signal)
    inc = session.get(Incident, incident_id)
    r, u = out["risk"], out["uncertainty"]
    before = {"risk": inc.risk_score, "band": inc.risk_band, "version": inc.risk_config_version}
    inc.risk_score, inc.uncertainty = r.risk, u.value
    inc.risk_band, inc.risk_config_version = r.band, out["config_version"]
    inc.risk_detail = {
        "risk": {"value": r.risk, "band": r.band, "factors": r.factors,
                 "contributions": r.contributions, "override": r.override},
        "uncertainty": {"value": u.value, "label": u.label, "terms": u.terms,
                        "contributions": u.contributions, "gaps": u.gaps},
        "sort_key": out["sort_key"], "config_version": out["config_version"],
        "units": out["inputs"]["units"], "recurrence_n": out["inputs"]["recurrence_n"],
        "severity_classes": out["inputs"]["sev_names"], "trend_note": out["inputs"]["trend_note"],
    }
    audit.record(session, actor, "risk.score", f"incident:{incident_id}", before,
                 {"risk": r.risk, "band": r.band, "u": u.value, "version": out["config_version"]})
    session.flush()
    return out
