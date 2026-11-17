"""TRD 14.4 demo script (10 minutes) run programmatically through the HTTP API, in order.
Step 6's checklist generator is a G5 item and is skipped with an explicit marker."""
import shutil

import pytest
from fastapi.testclient import TestClient

from tests.acceptance.test_api_scenarios import PW, Api, _payload
from tests.conftest import replay_rows
from zerotrace import auth
from zerotrace.api.main import create_app
from zerotrace.db import make_engine, session_scope


@pytest.fixture(scope="module")
def demo(pipeline_base, tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    shutil.copy(pipeline_base["db"], d / "demo.db")
    url = f"sqlite:///{d / 'demo.db'}"
    eng = make_engine(url)
    with session_scope(eng) as s:
        for role in auth.ROLES:
            auth.create_user(s, role.lower(), PW, role)
    eng.dispose()
    with TestClient(create_app(url, pipeline_base["models"])) as client:
        a = Api(client)
        a.synth = pipeline_base["synth"]
        yield a
def _replay(a, tag):
    for r in replay_rows(a.synth, tag):
        resp = a.post("CSA", "/complaints", _payload(r))
        assert resp.status_code == 200, resp.text
        a.posted[r["source_id"]] = resp.json()
def test_demo_script_end_to_end(demo):
    a = demo
    # 1. Quality overview: Pareto, trend, chronic list, KPIs on the history
    par = a.get("EXEC", "/analytics/pareto").json()
    assert par["bars"] and par["reconciles"] and a.get("EXEC", "/analytics/trends").status_code == 200
    assert a.get("EXEC", "/analytics/chronic").status_code == 200 and a.get("EXEC", "/kpis").status_code == 200
    # 2. Replay scenario 1: alert, novelty flag, incident formation, explanation
    _replay(a, "s1")
    inc = a.posted["C-S1-2"]["incident"]["id"]
    assert a.get("QM", f"/incidents/{inc}").json()["novel"] is True
    assert "incident_candidate" in {x["kind"] for x in a.get("QM", "/alerts").json()["alerts"]}
    assert a.get("QM", f"/incidents/{inc}/explanation").json()["links"]
    # 3. Scope with confirmed / potential / unverified; a person confirms the missing batch
    sc = a.get("QM", f"/incidents/{inc}/scope").json()
    assert {x["status"] for x in sc["batch"]} >= {"confirmed", "unverified"}
    c4 = a.posted["C-S1-4"]["complaint"]
    assert a.post("QI", f"/complaints/{c4['id']}/batch-decision",
                  {"decision": "confirm", "batch_id": c4["batch"]["candidates"][0]["batch_id"],
                   "reason": "customer photographed the pack"}).status_code == 200
    # 4. Check plan, evidence, QM verifies the cause
    checks = a.post("QM", f"/incidents/{inc}/check-plan", {}).json()["checks"]
    assert checks and checks[0]["rank"] == 1
    hyps = a.get("QM", f"/incidents/{inc}/investigation").json()["hypotheses"]
    sup = next(h for h in hyps if h.get("domain") == "supplier_change_control")
    for role, to in (("QI", "triage"), ("QM", "investigating")):
        assert a.post(role, f"/incidents/{inc}/transition", {"to": to, "reason": "opened for investigation"}).status_code == 200
    rec = a.post("QM", f"/incidents/{inc}/containment/recommend")
    assert a.post("QM", f"/approval-tasks/{rec.json()['task_id']}/containment",
                  {"approve": True, "reason": "hold the batches"}).status_code == 200
    def evidence(ref, desc, weight, kind):
        r = a.post("QI", f"/incidents/{inc}/evidence", {"source_ref": ref, "description": desc, "weight": weight, "source_kind": kind})
        assert r.status_code == 200, r.text
        link = a.post("QI", f"/hypotheses/{sup['id']}/evidence-links", {"evidence_id": r.json()["id"], "direction": "supports"})
        assert link.status_code == 200, link.text
    evidence("supplier_change:SCN-S07-0031", "Supplier changed the manufacturing route of PA-7", "medium", "supplier_change_notice")
    evidence("lab_report:LR-2025-0457", "Residue in retained sample of lot L-7701 matches PA-7 by-product", "high", "lab_report")
    assert a.post("QI", f"/hypotheses/{sup['id']}/propose-cause", {"reason": "notice and lab report"}).status_code == 200
    assert a.post("QI", f"/hypotheses/{sup['id']}/verify", {"reason": "x"}).status_code == 403
    v = a.post("QM", f"/hypotheses/{sup['id']}/verify", {"reason": "Notice SCN-S07-0031 and lab report LR-2025-0457 link lot L-7701"})
    assert v.status_code == 200, v.text
    assert a.get("QM", f"/incidents/{inc}").json()["status"] == "cause_verified"
    # 5. Customer resolution: tier 1 proposals, approval, draft, SLA
    res = a.get("CSA", f"/incidents/{inc}/resolutions").json()["resolutions"]
    one = res[0]
    assert one["status"] == "proposed" and one["blocked_reason"]
    assert a.post("CSA", f"/resolutions/{one['id']}/approve", {"reason": "tier 1 policy"}).status_code == 200
    offer = next(d for d in one["drafts"] if d["kind"] == "remedy_offer")
    assert a.post("CSA", f"/drafts/{offer['id']}/approve").status_code == 200
    assert a.post("CSA", f"/drafts/{offer['id']}/send").json()["status"] == "sent"
    assert "sla" in str(a.get("CSA", f"/incidents/{inc}/resolutions").json()).lower()
    # 6. Scenario 2 as a separate incident (checklist generator: G5, skipped with a marker)
    _replay(a, "s2")
    inc2 = a.posted["C-S2-2"]["incident"]["id"]
    assert inc2 != inc
    assert a.post("QM", f"/incidents/{inc2}/check-plan", {}).json()["checks"][0]["code"] == "PRC-01"
