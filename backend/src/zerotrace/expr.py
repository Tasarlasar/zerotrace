"""Small declarative condition language for check applicability and policy rules.

A condition is a mapping, never source code, so nothing is executed with `eval`:
  {"all": [cond, ...]} | {"any": [cond, ...]} | {"not": cond}
  {"fact": "name", "op": "eq|ne|gt|ge|lt|le|in|contains|truthy", "value": x}
A bare `{"fact": "name"}` means truthy. An unknown fact or operator raises RuleError so the caller
can skip the rule and show the error (TRD 8.7, 9.6) instead of guessing.
"""
from __future__ import annotations

from typing import Any


class RuleError(ValueError):
    """The condition is malformed or refers to a fact that does not exist."""


_OPS = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "gt": lambda a, b: a is not None and a > b,
    "ge": lambda a, b: a is not None and a >= b,
    "lt": lambda a, b: a is not None and a < b,
    "le": lambda a, b: a is not None and a <= b,
    "in": lambda a, b: a in b,
    "contains": lambda a, b: a is not None and b in a,
    "truthy": lambda a, _b: bool(a),
}


def evaluate(cond: Any, facts: dict[str, Any]) -> bool:
    if cond is None or cond == {}:
        return True
    if not isinstance(cond, dict):
        raise RuleError(f"condition must be a mapping, got {type(cond).__name__}")
    if "all" in cond:
        return all(evaluate(c, facts) for c in _list(cond["all"]))
    if "any" in cond:
        return any(evaluate(c, facts) for c in _list(cond["any"]))
    if "not" in cond:
        return not evaluate(cond["not"], facts)
    if "fact" in cond:
        name, op = cond["fact"], cond.get("op", "truthy")
        if name not in facts:
            raise RuleError(f"unknown fact {name!r}")
        if op not in _OPS:
            raise RuleError(f"unknown operator {op!r}")
        try:
            return bool(_OPS[op](facts[name], cond.get("value")))
        except TypeError as exc:
            raise RuleError(f"cannot apply {op} to fact {name!r}: {exc}") from exc
    raise RuleError(f"unrecognised condition keys {sorted(cond)}")


def _list(v: Any) -> list:
    if not isinstance(v, list):
        raise RuleError("all/any need a list")
    return v


def facts_used(cond: Any) -> set[str]:
    """Names of facts a condition refers to (for validation without evaluating)."""
    if not isinstance(cond, dict):
        return set()
    out: set[str] = set()
    for key in ("all", "any"):
        for c in cond.get(key, []) or []:
            out |= facts_used(c)
    if "not" in cond:
        out |= facts_used(cond["not"])
    if "fact" in cond:
        out.add(cond["fact"])
    return out
