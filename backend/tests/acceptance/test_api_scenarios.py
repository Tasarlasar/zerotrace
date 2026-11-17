"""Scenario 1 and 2 through the HTTP API only (M7). One module-wide replay; tests read the result.

Covers: single candidate incident linked by the shared supplier lot with a weighted explanation, ambiguous
candidates for the complaint with no batch number, scope split into confirmed/potential/unverified, ordered
checks, remedies proposed but blocked until a person approves, role limits, alerts, scenario 2.
"""
import shutil

import pytest
from fastapi.testclient import TestClient

from tests.conftest import replay_rows
from zerotrace import auth
from zerotrace.api.main import create_app
from zerotrace.db import make_engine, session_scope

PW = "ChangeMe-demo1"


def _payload(r):
    return {"source_id": r["source_id"], "received_at": r["received_at"], "customer_ref": r["customer_ref"],
            "product_ref": r["product_ref"], "batch_text": r["batch_text"] or None,
            "serial_text": r["serial_text"] or None, "channel": r["channel"], "description": r["text"]}


class Api:
    def __init__(self, client):
        self.c = client
        self.tokens = {}
        self.posted = {}

    def as_(self, role):
        if role not in self.tokens:
            r = self.c.post("/api/v1/auth/login", json={"username": role.lower(), "password": PW})
            assert r.status_code == 200, r.text
            self.tokens[role] = {"authorization": f"Bearer {r.json()['token']}"}
        return self.tokens[role]

    def get(self, role, path, **kw):
        return self.c.get(f"/api/v1{path}", headers=self.as_(role), **kw)

    def post(self, role, path, body=None):
        return self.c.post(f"/api/v1{path}", headers=self.as_(role), json=body or {})


@pytest.fixture(scope="module")
def api(pipeline_base, tmp_path_factory):
    d = tmp_path_factory.mktemp("api")
    shutil.copy(pipeline_base["db"], d / "api.db")
    url = f"sqlite:///{d / 'api.db'}"
    eng = make_engine(url)
    with session_scope(eng) as s:
        for role in auth.ROLES:
            auth.create_user(s, role.lower(), PW, role)
    eng.dispose()
    app = create_app(url, pipeline_base["models"])
    with TestClient(app) as client:
        a = Api(client)
        for tag in ("s1", "s2"):
            for r in replay_rows(pipeline_base["synth"], tag):
                resp = a.post("CSA", "/complaints", _payload(r))
                assert resp.status_code == 200, resp.text
                a.posted[r["source_id"]] = resp.json()
        yield a


def _incident_of(api, source_id):
    iid = api.posted[source_id].get("incident") or {}
    return iid.get("id")


def _s1_incident(api):
    inc = api.posted["C-S1-2"]["incident"]["id"]
    return inc


def _members(api, inc):
    return {m["source_id"]: m for m in api.get("QM", f"/incidents/{inc}/members").json()["members"]}


def test_s1_single_incident_links_all_five_through_shared_lot(api):
    inc = _s1_incident(api)
    assert api.posted["C-S1-2"]["correlation"]["action"] == "created"
    assert api.posted["C-S1-3"]["incident"]["id"] == inc
    mem = _members(api, inc)
    assert {"C-S1-1", "C-S1-2", "C-S1-3", "C-S1-4", "C-S1-5"} <= set(mem)
    live = {k for k, v in mem.items() if v["membership"] in ("member", "pending_batch")}
    assert {"C-S1-1", "C-S1-2", "C-S1-3", "C-S1-4", "C-S1-5"} <= live
    assert not {"C-S1-NC1", "C-S1-NC2"} & live                                  # negative controls are not members
    assert api.get("QM", f"/incidents/{inc}").json()["novel"] is True


def test_s1_explanation_cites_lot_and_supplier_with_weights(api):
    inc = _s1_incident(api)
    ex = api.get("QM", f"/incidents/{inc}/explanation").json()
    link = next(x for x in ex["links"] if {x["a"], x["b"]} == {"C-S1-1", "C-S1-3"})
    terms = {t["term"]: t for t in link["terms"]}
    assert "L-7701" in terms["shared_material_lot"]["shared"] and terms["shared_material_lot"]["weight"] == 0.30
    assert "S-07" in terms["shared_supplier"]["shared"]
    assert terms["text_similarity"]["weight"] == 0.25 and link["kind"] == "incident" and link["config_version"]
    assert "L-7701" in link["summary"] and "S-07" in link["summary"]


def test_s1_missing_batch_complaint_has_ambiguous_candidates_needing_a_person(api):
    r = api.posted["C-S1-4"]
    assert r["correlation"]["action"] == "pending_batch"
    b = r["complaint"]["batch"]
    assert b["needs_human_confirmation"] is True and b["confirmed_batches"] == []
    codes = [c["batch_code"] for c in b["candidates"]]
    assert codes[:2] == ["B402", "B380"]
    assert all(c["status"] == "candidate" and c["decided_by"] is None for c in b["candidates"])
    assert abs(sum(c["probability"] for c in b["candidates"]) - 1.0) < 0.01
    mem = _members(api, _s1_incident(api))["C-S1-4"]
    assert mem["membership"] == "pending_batch"


def test_s1_scope_lists_confirmed_potential_unverified(api):
    inc = _s1_incident(api)
    sc = api.get("QM", f"/incidents/{inc}/scope").json()
    by = lambda lst, st, key: {x[key] for x in lst if x["status"] == st}  # noqa: E731
    assert by(sc["batch"], "confirmed", "batch_code") == {"B401", "B402", "B205", "B206"}
    assert by(sc["batch"], "unverified", "batch_code") == {"B380"}
    assert by(sc["customer"], "confirmed", "customer_ref") == {f"CUST-S1-{x}" for x in "ABCE"}
    assert by(sc["customer"], "potential", "customer_ref") == {"CUST-S1-D"}
    assert sc["lead_suspect_lots"] == ["L-7701"]
    u = sc["units_exposed"]
    assert (u["confirmed"], u["potential"], u["unverified"]) == (800, 150, 100)
    assert any(g["kind"] == "batch_unconfirmed" and g["complaint"] == "C-S1-4" for g in sc["gaps"])
    lot = sc["material_lot"][0]
    assert lot["status"] == "potential" and "not a verified cause" in lot["note"]


def test_s1_check_engine_proposes_ordered_checks_with_reasons(api):
    inc = _s1_incident(api)
    r = api.post("QM", f"/incidents/{inc}/check-plan", {})
    assert r.status_code == 200, r.text
    checks = r.json()["checks"]
    assert [c["rank"] for c in checks] == list(range(1, len(checks) + 1))
    assert all(c["why"] for c in checks[:5])
    top5 = {c["code"] for c in checks[:5]}
    assert top5 & {"SUP-01", "MAT-01"}
    assert any("L-7701" in (c["why"] or "") or "S-07" in (c["why"] or "") for c in checks[:5])
    stale = api.post("QM", f"/incidents/{inc}/check-plan", {"expected_version": 0})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "conflict"
    hyps = api.get("QM", f"/incidents/{inc}/investigation").json()
    assert hyps["hypotheses"] and not hyps["verified_findings"]
    assert all(h["state"] == "proposed" for h in hyps["hypotheses"])


def test_s1_remedies_are_recommended_and_blocked_until_approved(api):
    inc = _s1_incident(api)
    res = api.get("CSA", f"/incidents/{inc}/resolutions").json()["resolutions"]
    assert {r["customer"]["ref"] for r in res} == {f"CUST-S1-{x}" for x in "ABCDE"}
    assert all(r["status"] == "proposed" and r["blocked_reason"] for r in res)
    assert all(r["tier"] == "1" for r in res)
    for r in res:                                                   # nothing was sent
        assert all(d["status"] == "draft" for d in r["drafts"])
    one = res[0]
    offer = next(d for d in one["drafts"] if d["kind"] == "remedy_offer")
    # money cannot move before approval: advance, approve-draft-and-send, and wrong roles all fail
    assert api.post("CSA", f"/resolutions/{one['id']}/advance", {"to": "offered", "note": "x"}).status_code == 403
    assert api.post("CSA", f"/drafts/{offer['id']}/send").status_code == 403
    assert api.post("QI", f"/resolutions/{one['id']}/approve", {"reason": "ok"}).status_code == 403
    assert api.post("EXEC", f"/resolutions/{one['id']}/approve", {"reason": "ok"}).status_code == 403
    assert api.get("CSA", f"/incidents/{inc}/resolutions").json()["resolutions"][0]["status"] == "proposed"
    # a person approves the remedy, then the draft, then sends
    r = api.post("CSA", f"/resolutions/{one['id']}/approve", {"reason": "within tier 1 policy"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert api.post("CSA", f"/drafts/{offer['id']}/send").status_code == 403           # draft itself not approved yet
    assert api.post("CSA", f"/drafts/{offer['id']}/approve").status_code == 200
    sent = api.post("CSA", f"/drafts/{offer['id']}/send")
    assert sent.status_code == 200 and sent.json()["status"] == "sent"
    others = [r for r in api.get("CSA", f"/incidents/{inc}/resolutions").json()["resolutions"] if r["id"] != one["id"]]
    assert all(r["status"] == "proposed" for r in others)


def test_s1_containment_is_a_qm_decision_and_changes_nothing_outside(api):
    inc = _s1_incident(api)
    t = api.post("QM", f"/incidents/{inc}/containment/recommend")
    assert t.status_code == 200 and t.json()["status"] == "pending"
    payload = t.json()["payload"]
    assert {b["batch_code"] for b in payload["batches"]} == {"B401", "B402", "B205", "B206"}
    assert payload["external_write"] is False
    task_id = t.json()["task_id"]
    for role in ("QI", "CSA", "PS", "EXEC", "DA"):
        assert api.post(role, f"/approval-tasks/{task_id}/containment", {"approve": True, "reason": "x"}).status_code == 403


def test_s1_only_a_person_can_confirm_the_batch(api):
    c4 = api.posted["C-S1-4"]["complaint"]["id"]
    b402 = api.posted["C-S1-4"]["complaint"]["batch"]["candidates"][0]["batch_id"]
    body = {"decision": "confirm", "batch_id": b402, "reason": "customer photographed the pack: B402"}
    assert api.post("PS", f"/complaints/{c4}/batch-decision", body).status_code == 403
    assert api.post("EXEC", f"/complaints/{c4}/batch-decision", body).status_code == 403
    assert api.post("QI", f"/complaints/{c4}/batch-decision", {**body, "reason": " "}).status_code == 422
    ok = api.post("QI", f"/complaints/{c4}/batch-decision", body)
    assert ok.status_code == 200, ok.text
    assert ok.json()["batch"]["confirmed_batches"] == ["B402"]
    assert _members(api, _s1_incident(api))["C-S1-4"]["membership"] == "member"
    sc = api.get("QM", f"/incidents/{_s1_incident(api)}/scope").json()
    assert {x["customer_ref"] for x in sc["customer"] if x["status"] == "confirmed"} == {f"CUST-S1-{x}" for x in "ABCDE"}


def test_cause_cannot_be_verified_without_evidence_or_by_a_non_qm(api):
    inc = _s1_incident(api)
    h = api.get("QM", f"/incidents/{inc}/investigation").json()["hypotheses"][0]
    assert api.post("QI", f"/hypotheses/{h['id']}/verify", {"reason": "x"}).status_code == 403
    r = api.post("QM", f"/hypotheses/{h['id']}/verify", {"reason": "looks right"})
    assert r.status_code == 422                                      # not proposed, no independent evidence


def test_alerts_for_new_incidents_and_batch_confirmation(api):
    al = api.get("QM", "/alerts").json()["alerts"]
    kinds = {a["kind"] for a in al}
    assert "incident_candidate" in kinds and "batch_confirmation_needed" in kinds
    assert any("C-S1-4" in a["message"] for a in al if a["kind"] == "batch_confirmation_needed")
    first = al[0]["id"]
    assert api.post("QM", f"/alerts/{first}/acknowledge").json()["acknowledged_by"] == "qm"


def test_duplicate_post_returns_the_same_complaint(api):
    r = replay_rows_one(api, "C-S1-1")
    again = api.post("CSA", "/complaints", r)
    assert again.status_code == 200 and again.json().get("duplicate") is True
    assert again.json()["complaint"]["id"] == api.posted["C-S1-1"]["complaint"]["id"]


def replay_rows_one(api, source_id):
    return {"source_id": source_id, "received_at": "2025-06-02 08:00:00", "description": "Translucent particles appear after mixing",
            "customer_ref": "CUST-S1-A", "product_ref": "X", "batch_text": "B401"}


# ------------------------------------------------------------------ scenario 2
def test_s2_incident_single_line_and_negative_control(api):
    inc = api.posted["C-S2-2"]["incident"]["id"]
    assert api.posted["C-S2-3"]["incident"]["id"] == inc and api.posted["C-S2-4"]["incident"]["id"] == inc
    assert inc != _s1_incident(api)
    mem = _members(api, inc)
    assert {"C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4"} <= {k for k, v in mem.items() if v["membership"] in ("member", "pending_batch")}
    assert mem.get("C-S2-N", {}).get("membership", "watch") == "watch"
    assert not (set(mem) & {"C-S1-1", "C-S1-2"})
    sc = api.get("QM", f"/incidents/{inc}/scope").json()
    assert {x["batch_code"] for x in sc["batch"] if x["status"] == "confirmed"} == {"B310"}
    assert {x["run_ref"] for x in sc["production_run"]} == {"R-L3-1207"}
    rng = {(x["from"], x["to"], x["status"]) for x in sc["serial_range"]}
    assert (4412, 4701, "potential") in rng and (4000, 4411, "unverified") in rng
    assert any(g["kind"] == "serial_unconfirmed" and g["complaint"] == "C-S2-4" for g in sc["gaps"])


def test_s2_check_plan_leads_with_process_checks_and_remedies_blocked(api):
    inc = api.posted["C-S2-2"]["incident"]["id"]
    checks = api.post("QM", f"/incidents/{inc}/check-plan", {}).json()["checks"]
    assert [c["code"] for c in checks[:3]] == ["PRC-01", "PKG-01", "EQP-01"]
    res = api.get("CSA", f"/incidents/{inc}/resolutions").json()["resolutions"]
    assert res and all(r["status"] == "proposed" and r["blocked_reason"] for r in res)
    log = api.post("QI", f"/incidents/{inc}/evidence/log-window", {"run_ref": "R-L3-1207", "parameter": "capper_head_4_torque"})
    assert log.status_code == 200, log.text
    sc = api.get("QM", f"/incidents/{inc}/scope").json()
    assert (4410, 4730, "potential") in {(x["from"], x["to"], x["status"]) for x in sc["serial_range"]}
    assert api.post("EXEC", f"/incidents/{inc}/evidence/log-window",
                    {"run_ref": "R-L3-1207", "parameter": "capper_head_4_torque"}).status_code == 403


def test_s2_proactive_outreach_is_proposed_on_request_and_not_sent(api):
    inc = api.posted["C-S2-2"]["incident"]["id"]
    r = api.post("CSA", f"/incidents/{inc}/resolutions/propose", {"proactive": True}).json()
    pro = [x for x in r["resolutions"] if x["origin"] == "proactive"]
    assert len(pro) == 12
    assert all(x["status"] == "proposed" and all(d["status"] == "draft" for d in x["drafts"]) for x in pro)
