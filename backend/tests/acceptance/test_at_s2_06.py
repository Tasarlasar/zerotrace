"""AT-S2-06 end to end: scenario 2 replayed, taken through the real workflow to closure, then the Line 3
checklist is generated (TRD 14.3). Only people move the incident; each step uses the role the TRD names."""
from datetime import datetime

import pytest
from sqlalchemy import select

from zerotrace.analytics import checklist as cl
from zerotrace.errors import Conflict, PermissionDenied
from zerotrace.investigation import capa as capa_mod
from zerotrace.investigation import hypotheses as hyp
from zerotrace.investigation import plan as plan_mod
from zerotrace.investigation import state as sm
from zerotrace.investigation.log_evidence import attach_log_window
from zerotrace.models import Hypothesis, Incident, Resolution
from zerotrace.resolution import remedies

ITEM = "capper head torque verification after changeover"


@pytest.fixture(scope="module")
def closed(replayed):
    s, inc = replayed.s, replayed.incident_of("C-S2-1")
    sm.transition(s, inc, "triage", "qi.rao", "QI", "opened")
    sm.transition(s, inc, "investigating", "qm.nair", "QM", "investigate")
    plan_mod.create_plan(s, inc, "qi.rao", "QI")
    ev = attach_log_window(s, inc, "R-L3-1207", "capper_head_4_torque", "qi.rao", "QI")
    ev.weight = "high"                       # a person's judgement of the log; the QM verifies it below
    h = s.scalars(select(Hypothesis).where(Hypothesis.incident_id == inc, Hypothesis.domain == "equipment")).one()
    hyp.set_state(s, h.id, "investigating", "qi.rao", "QI", "log shows a torque excursion")
    hyp.link_evidence(s, h.id, ev.id, "supports", "qi.rao", "QI", weight="high")
    hyp.propose_cause(s, h.id, "qi.rao", "QI", "head 4 torque below spec 14:02-14:41")
    hyp.verify_hypothesis(s, h.id, "qm.nair", "QM", "torque log matches the complaint serial range")
    c = capa_mod.create_capa(s, inc, {
        "description": ITEM, "owner": "ps.kumar", "due": datetime(2025, 8, 1), "scope": "Line 3 capper",
        "verification_method": "torque log after next changeover", "rationale": "head 4 drifted after changeover",
        "effectiveness_review_date": datetime(2025, 12, 1), "hypothesis_id": h.id}, "qi.rao", "QI",
        acknowledge_prior_failures=True)
    capa_mod.approve_capa(s, c.id, "qm.nair", "QM", "approved")
    capa_mod.verify_actions(s, c.id, "qm.nair", "QM", "torque verified at 1.4 after changeover")
    capa_mod.sign_off_effectiveness(s, c.id, "effective", "qm.nair", "QM", {"note": "demo sign-off"})
    for r in s.scalars(select(Resolution).where(Resolution.incident_id == inc)):
        if r.status not in sm.TERMINAL_RESOLUTION:
            remedies.waive(s, r.id, "qm.nair", "QM", "scenario test: no remedy needed")
    sm.transition(s, inc, "closed", "qm.nair", "QM", "effectiveness confirmed")
    assert s.get(Incident, inc).status == "closed"
    return s, inc


def test_at_s2_06_line3_checklist_cites_the_incident_and_only_qm_publishes(closed):
    s, inc = closed
    c = cl.generate(s, "L3", "qi.rao", "QI", "2025-09")
    v = cl.view(s, c)
    top = v["items"][0]
    assert top["text"] == ITEM and top["source_incident_id"] == inc and top["basis"] == "verified"
    assert top["ranking"]["incident_title"] and top["ranking"]["verified_cause"] is True
    other = cl.view(s, cl.generate(s, "L1", "qi.rao", "QI", "2025-09"))["items"]
    assert not [i for i in other if i["basis"] == "verified"]                            # L1 has no verified cause
    with pytest.raises(Conflict):
        cl.mark_done(s, top["id"], "ps.kumar", "PS", "checked")                          # draft cannot be ticked
    with pytest.raises(PermissionDenied):
        cl.publish(s, c.id, "qi.rao", "QI")
    cl.publish(s, c.id, "qm.nair", "QM")
    done = cl.mark_done(s, top["id"], "ps.kumar", "PS", "torque 1.4 on all heads")
    assert done.done_by == "ps.kumar"
