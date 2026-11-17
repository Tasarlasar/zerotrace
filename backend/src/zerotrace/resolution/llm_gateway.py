"""LLM gateway (D7, TRD 13.4). The system works fully with no LLM, no network and no keys.

The LLM may only reword a finished template draft. A fact lock then checks the result: every
number, identifier and date in the template must survive, nothing new may appear, and nothing may
assert a cause unless the facts say a cause is verified. Any failure, error or timeout falls back
to the template text. The model is never a source of truth and has no tools.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable
from typing import Protocol

from sqlalchemy.orm import Session

from zerotrace import audit

TOKEN = re.compile(r"[A-Za-z]*[-/.]?\d[\w\-/.:]*")
CAUSE_WORDS = ("caused by", "root cause", "the cause", "because of", "due to a ", "was contaminated",
               "is contaminated", "unsafe", "is safe", "safe to")


class LLMGateway(Protocol):
    name: str

    def reword(self, text: str, facts: dict) -> str | None: ...


class NullGateway:
    """Default: no rewording. Drafts are the deterministic templates."""
    name = "none"

    def reword(self, text: str, facts: dict) -> str | None:
        return None


class StubGateway:
    """Offline stand-in for tests and demos. `fn` maps template text to reworded text."""
    name = "stub"

    def __init__(self, fn: Callable[[str], str]):
        self.fn = fn

    def reword(self, text: str, facts: dict) -> str | None:
        return self.fn(text)


class OllamaGateway:
    """Local model over HTTP on localhost. Off unless ZT_LLM=ollama. Any failure returns None."""
    name = "ollama"

    def __init__(self, url: str | None = None, model: str | None = None, timeout: float = 5.0):
        self.url = url or os.environ.get("ZT_OLLAMA_URL", "http://127.0.0.1:11434/api/generate")
        self.model = model or os.environ.get("ZT_OLLAMA_MODEL", "llama3")
        self.timeout = timeout

    def reword(self, text: str, facts: dict) -> str | None:
        import urllib.request
        prompt = ("Reword this customer message in a warm, plain tone. Keep every number, date and "
                  "identifier exactly. Do not add facts or causes. Message:\n\n" + text)
        req = urllib.request.Request(
            self.url, data=json.dumps({"model": self.model, "prompt": prompt, "stream": False}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310 (localhost)
                return json.loads(r.read()).get("response")
        except Exception:  # offline, refused, timeout, bad JSON: all fall back to the template
            return None


def get_gateway() -> LLMGateway:
    """Kill switch: anything other than ZT_LLM=ollama gives the template-only gateway."""
    return OllamaGateway() if os.environ.get("ZT_LLM", "").lower() == "ollama" else NullGateway()


def tokens(text: str) -> set[str]:
    return {t.strip(".,:;") for t in TOKEN.findall(text)}


def fact_lock(template: str, reworded: str, facts: dict) -> tuple[bool, str]:
    """(ok, reason). Used on any LLM output before it is shown to a person."""
    if not reworded or not reworded.strip():
        return False, "empty output"
    allowed = tokens(template) | tokens(" ".join(str(v) for v in facts.values()))
    extra = tokens(reworded) - allowed
    if extra:
        return False, f"new numbers or identifiers: {sorted(extra)}"
    dropped = tokens(template) - tokens(reworded)
    if dropped:
        return False, f"facts dropped: {sorted(dropped)}"
    if not facts.get("cause_verified"):
        low = reworded.lower()
        hit = [w for w in CAUSE_WORDS if w in low and w not in template.lower()]
        if hit:
            return False, f"asserts a cause or safety status: {hit}"
    return True, "ok"


def render(template_text: str, facts: dict, gateway: LLMGateway | None = None,
           session: Session | None = None, actor: str = "system") -> tuple[str, str, str]:
    """(body, generator, note). Falls back to the template whenever the gateway fails the lock."""
    gw = gateway or get_gateway()
    if isinstance(gw, NullGateway):
        return template_text, "template", "template only"
    try:
        out = gw.reword(template_text, facts)
    except Exception as exc:  # a broken gateway must never block a draft
        return template_text, "template", f"{gw.name} failed: {type(exc).__name__}"
    if out is None:
        return template_text, "template", f"{gw.name} unavailable; template used"
    ok, why = fact_lock(template_text, out, facts)
    if session is not None:
        audit.record(session, actor, "ai.output", "draft", None,
                     {"model": gw.name, "prompt_sha": hashlib.sha256(template_text.encode()).hexdigest()[:16],
                      "output_sha": hashlib.sha256(out.encode()).hexdigest()[:16],
                      "accepted": ok, "reason": why})
    if not ok:
        return template_text, "template", f"{gw.name} output rejected ({why}); template used"
    return out, f"llm:{gw.name}", "AI-generated wording, fact-locked; review before sending"
