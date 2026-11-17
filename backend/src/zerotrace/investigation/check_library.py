"""Check library (TRD 8.2, FR-041): seed from YAML, then the database is the source of truth.

`sync_library` inserts checks that are missing and never overwrites a row a QM has edited.
Library edits are versioned and audited. Retired checks stay on old plans (tasks keep their own
copy of title and domain).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit, config, rbac
from zerotrace.errors import ConfigInvalid, ValidationFailed
from zerotrace.models import CheckTemplate

LIBRARY_FILE = "check_library"
REQUIRED = ("code", "domain", "title", "owner_role", "evidence_required", "expected_result")


def load_library_file(directory=None) -> dict:
    path = (directory or config.CONFIG_DIR) / f"{LIBRARY_FILE}.yaml"
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigInvalid(f"cannot load {path.name}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise ConfigInvalid("check_library.yaml needs a `checks` list")
    domains = set(data.get("domain_order", []))
    seen = set()
    for c in data["checks"]:
        miss = [k for k in REQUIRED if not c.get(k)]
        if miss:
            raise ConfigInvalid(f"check {c.get('code')} missing {miss}")
        if c["code"] in seen:
            raise ConfigInvalid(f"duplicate check code {c['code']}")
        seen.add(c["code"])
        if domains and c["domain"] not in domains:
            raise ConfigInvalid(f"check {c['code']} has unknown domain {c['domain']}")
    return data


def domain_order(directory=None) -> list[str]:
    return list(load_library_file(directory).get("domain_order", []))


def data_owners(directory=None) -> dict[str, str]:
    return dict(load_library_file(directory).get("data_owners", {}))


def sync_library(session: Session, actor: str = "system", directory=None) -> int:
    """Insert seed checks that are not in the database yet. Returns the number inserted."""
    data = load_library_file(directory)
    have = set(session.scalars(select(CheckTemplate.code)))
    added = 0
    for c in data["checks"]:
        if c["code"] in have:
            continue
        session.add(CheckTemplate(
            code=c["code"], domain=c["domain"], title=c["title"],
            applicability={"when": c.get("applicability"), "why_if": c.get("why_if") or []},
            expected_result=c["expected_result"], status="approved",
            owner_role=c["owner_role"], evidence_required=c["evidence_required"],
            typical_minutes=c.get("typical_minutes"), effort=float(c.get("effort", 0.5)),
            source="standard", version=1, symptoms=c.get("symptoms") or {"*": 0.3},
            scope_entities=c.get("scope_entities") or [], data_source=c.get("data_source"),
            data_owner=data.get("data_owners", {}).get(c.get("data_source") or ""),
            why=c.get("why"), yield_prior=float(c.get("yield_prior", 0.3)),
            broad_sweep=bool(c.get("broad_sweep", False))))
        added += 1
    if added:
        audit.record(session, actor, "library.seed", "check_library", None, {"added": added})
    session.flush()
    return added


def active_templates(session: Session) -> list[CheckTemplate]:
    return list(session.scalars(select(CheckTemplate).where(CheckTemplate.status == "approved")
                                .order_by(CheckTemplate.code)))


def effective_yield(t: CheckTemplate, pseudo_uses: int = 5) -> float:
    """Share of uses that found a verified cause, blended with the seed prior (TRD 8.3)."""
    return (t.found + t.yield_prior * pseudo_uses) / (t.uses + pseudo_uses)


class SafeDict(defaultdict):
    def __missing__(self, key):
        return "none recorded"


def fill(text: str, facts: dict[str, Any]) -> str:
    """Fill {placeholders} from facts; lists are joined, missing values read 'none recorded'."""
    flat = SafeDict()
    for k, v in facts.items():
        flat[k] = ", ".join(map(str, v)) or "none recorded" if isinstance(v, list) else v
    try:
        return text.format_map(flat)
    except (KeyError, IndexError, ValueError):
        return text


# ----------------------------------------------------------------- QM edits (FR-041)
def edit_template(session: Session, code: str, actor: str, role: str, reason: str,
                  **changes: Any) -> CheckTemplate:
    rbac.assert_permitted(role, "library.write")
    if not reason:
        raise ValidationFailed("a reason is required for a library change")
    t = session.scalars(select(CheckTemplate).where(CheckTemplate.code == code)).one()
    allowed = {"title", "owner_role", "evidence_required", "expected_result", "effort",
               "typical_minutes", "symptoms", "scope_entities", "why", "yield_prior"}
    bad = set(changes) - allowed
    if bad:
        raise ValidationFailed(f"cannot edit {sorted(bad)}")
    before = {k: getattr(t, k) for k in changes}
    for k, v in changes.items():
        setattr(t, k, v)
    t.version += 1
    audit.record(session, actor, "library.edit", f"check_template:{code}", before,
                 {**changes, "version": t.version, "reason": reason})
    return t


def retire_template(session: Session, code: str, actor: str, role: str, reason: str) -> CheckTemplate:
    rbac.assert_permitted(role, "library.write")
    if not reason:
        raise ValidationFailed("a reason is required to retire a check")
    t = session.scalars(select(CheckTemplate).where(CheckTemplate.code == code)).one()
    t.status = "retired"
    t.version += 1
    audit.record(session, actor, "library.retire", f"check_template:{code}", {"status": "approved"},
                 {"status": "retired", "reason": reason})
    return t


def add_template(session: Session, actor: str, role: str, spec: dict[str, Any]) -> CheckTemplate:
    """A QM adds a check; it appears in the next generated plan (FR-041)."""
    rbac.assert_permitted(role, "library.write")
    miss = [k for k in REQUIRED if not spec.get(k)]
    if miss:
        raise ValidationFailed(f"missing {miss}")
    if session.scalars(select(CheckTemplate).where(CheckTemplate.code == spec["code"])).first():
        raise ValidationFailed(f"check {spec['code']} already exists")
    t = CheckTemplate(
        code=spec["code"], domain=spec["domain"], title=spec["title"],
        applicability={"when": spec.get("applicability"), "why_if": spec.get("why_if") or []},
        expected_result=spec["expected_result"], status="approved", owner_role=spec["owner_role"],
        evidence_required=spec["evidence_required"], effort=float(spec.get("effort", 0.5)),
        typical_minutes=spec.get("typical_minutes"), source=spec.get("source", f"added by {actor}"),
        symptoms=spec.get("symptoms") or {"*": 0.3}, scope_entities=spec.get("scope_entities") or [],
        data_source=spec.get("data_source"), why=spec.get("why") or "Added by the quality manager.",
        yield_prior=float(spec.get("yield_prior", 0.3)))
    session.add(t)
    audit.record(session, actor, "library.add", f"check_template:{spec['code']}", None, {"title": t.title})
    session.flush()
    return t
