"""Declarative remedy policy (TRD 9.3, FR-051). The engine reads rules, never code.

* Tier rules: first match wins, in file order. No match: Tier 0 plus a manual-review task.
* Flag rules: every match is added; flags inform the approver and never reject (FR-057).
* Event rules (R-040, R-050, R-060): decide whether an outreach draft is due.
* An invalid policy file is refused and the last valid version stays in force (TRD 9.6).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.errors import ConfigInvalid
from zerotrace.expr import RuleError, evaluate, facts_used
from zerotrace.models import ConfigVersion
from zerotrace.notifications.alerts import raise_alert

KNOWN_FACTS = {
    "safety_flag", "incident_open", "batch_impact", "value", "qty", "within_tier1",
    "in_tier2_range", "above_tier2", "claims_90d", "value_mismatch", "incident_in_scope",
    "customer_complained", "cause_verified", "update_due", "value_known",
}
TIERS = ("0", "1", "2", "3", "S")
KINDS = ("tier", "flag", "event")


@dataclass
class Policy:
    data: dict
    version: int | None
    fallback: bool = False
    error: str | None = None

    @property
    def rules(self) -> dict:
        return self.data["rules"]


@dataclass
class Decision:
    rule_id: str | None
    tier: str
    option: str | None
    outcome: dict
    flags: list[dict] = field(default_factory=list)
    matched: bool = True
    text: str = ""


def validate_policy(data: dict) -> None:
    rules = data.get("rules")
    if not isinstance(rules, dict) or not rules:
        raise ConfigInvalid("policy needs a non-empty rules mapping")
    for rid, r in rules.items():
        if r.get("kind") not in KINDS:
            raise ConfigInvalid(f"{rid}: kind must be one of {KINDS}")
        unknown = facts_used(r.get("when")) - KNOWN_FACTS
        if unknown:
            raise ConfigInvalid(f"{rid}: unknown facts {sorted(unknown)}")
        out = r.get("outcome") or {}
        if r["kind"] == "tier" and str(out.get("tier")) not in TIERS:
            raise ConfigInvalid(f"{rid}: tier must be one of {TIERS}")
        if r["kind"] == "flag" and not out.get("flag"):
            raise ConfigInvalid(f"{rid}: flag rules need outcome.flag")
    tiers = data.get("tiers") or {}
    if "1" not in tiers or "cap_value" not in tiers["1"] or "cap_units" not in tiers["1"]:
        raise ConfigInvalid("tier 1 needs cap_value and cap_units")
    if "cap_value" not in tiers.get("2", {}):
        raise ConfigInvalid("tier 2 needs cap_value")


def _last_valid(session: Session) -> ConfigVersion | None:
    return session.scalars(select(ConfigVersion).where(ConfigVersion.name == "policy")
                           .order_by(ConfigVersion.version.desc())).first()


def load_policy(session: Session, directory=None) -> Policy:
    try:
        data = config.load_yaml("policy", directory)
        validate_policy(data)
        data = config.register_config(session, "policy", directory, reason="policy run")
        return Policy(data, _last_valid(session).version)
    except ConfigInvalid as exc:
        last = _last_valid(session)
        if last is None:
            raise
        key = "policy_invalid:" + hashlib.sha256(str(exc).encode()).hexdigest()[:16]
        raise_alert(session, "policy_invalid", "error",
                    f"Policy file refused ({exc}). Version {last.version} stays in force.",
                    target_role="DA", dedupe_key=key)
        return Policy(last.content, last.version, fallback=True, error=str(exc))


def derive_facts(policy: Policy, base: dict) -> dict:
    """Add the value-band facts the rules use, from the tier caps in the policy."""
    t1, t2 = policy.data["tiers"]["1"], policy.data["tiers"]["2"]
    value, qty = base.get("value"), base.get("qty")
    known = value is not None and qty is not None
    f = dict(base)
    f["value_known"] = known
    f["within_tier1"] = known and value <= t1["cap_value"] and qty <= t1["cap_units"]
    f["above_tier2"] = known and value > t2["cap_value"]
    f["in_tier2_range"] = known and not f["above_tier2"] and (
        value > t1["cap_value"] or qty > t1["cap_units"])
    return f


def decide(policy: Policy, facts: dict) -> Decision:
    """Choose the tier and collect flags. Unknown value or no matching rule gives Tier 0 and a
    manual-review task (`matched=False`)."""
    facts = derive_facts(policy, facts)
    tier_rule = None
    flags = []
    for rid, r in policy.rules.items():
        try:
            hit = evaluate(r.get("when"), facts)
        except RuleError as exc:
            raise ConfigInvalid(f"{rid}: {exc}") from exc
        if not hit:
            continue
        if r["kind"] == "tier" and tier_rule is None:
            tier_rule = (rid, r)
        elif r["kind"] == "flag":
            flags.append({"rule_id": rid, "flag": r["outcome"]["flag"], "text": r.get("text", "")})
    if tier_rule is None:
        return Decision(None, "0", "acknowledgement_only", {}, flags, matched=False,
                        text="No rule matched. Tier 0 and a manual review task.")
    rid, r = tier_rule
    out = r["outcome"]
    return Decision(rid, str(out["tier"]), out.get("option"), out, flags, True, r.get("text", ""))


def event_rule(policy: Policy, rule_id: str, facts: dict) -> dict | None:
    """Outcome of an event rule when its condition holds, else None."""
    r = policy.rules.get(rule_id)
    if r is None or r["kind"] != "event":
        return None
    return r["outcome"] if evaluate(r.get("when"), derive_facts(policy, facts)) else None
