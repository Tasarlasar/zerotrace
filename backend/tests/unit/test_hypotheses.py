"""Hypothesis creation, states and the evidence score terms (FR-042, FR-043, FR-045)."""
import pytest
from sqlalchemy.orm import Session

from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.investigation import hypotheses as hyp
from zerotrace.models import Incident


@pytest.fixture()
def s(engine):
    with Session(engine) as session:
        inc = Incident(title="t", status="investigating")
        session.add(inc)
        session.flush()
        session.info["inc"] = inc.id
        yield session


def test_investigators_add_hypotheses_and_states_move_by_people_only(s):
    inc = s.info["inc"]
    with pytest.raises(PermissionDenied):
        hyp.create_hypothesis(s, inc, "worn head", "equipment", "ps.kumar", "PS")
    with pytest.raises(ValidationFailed):
        hyp.create_hypothesis(s, inc, "  ", "equipment", "qi.rao", "QI")
    h = hyp.create_hypothesis(s, inc, "Capper head 4 worn", "equipment", "qi.rao", "QI")
    assert h.state == "proposed" and h.created_by == "qi.rao" and not h.proposed_cause
    with pytest.raises(ValidationFailed):
        hyp.set_state(s, h.id, "maybe", "qi.rao", "QI", "x")
    with pytest.raises(PermissionDenied):
        hyp.set_state(s, h.id, "supported", "exec.x", "EXEC", "x")
    hyp.set_state(s, h.id, "refuted", "qi.rao", "QI", "head replaced last week")
    assert h.state == "refuted"
    with pytest.raises(ValidationFailed):                              # only an active hypothesis can be a cause
        hyp.propose_cause(s, h.id, "qi.rao", "QI", "try")


def test_evidence_score_shows_every_term_and_contradiction_counts_equally(s):
    inc = s.info["inc"]
    h = hyp.create_hypothesis(s, inc, "Lot is bad", "materials", "qi.rao", "QI")
    low = hyp.add_evidence(s, inc, "lab_report:L1", "a", "low", "lab_report", "qi.rao", "QI")
    high = hyp.add_evidence(s, inc, "lab_report:L2", "b", "high", "lab_report", "qi.rao", "QI")
    hyp.link_evidence(s, h.id, low.id, "supports", "qi.rao", "QI")
    hyp.link_evidence(s, h.id, high.id, "contradicts", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):                              # same evidence twice
        hyp.link_evidence(s, h.id, low.id, "supports", "qi.rao", "QI")
    sc = hyp.evidence_score(s, h.id)
    assert (sc["supporting"], sc["contradicting"], sc["n_supporting"], sc["n_contradicting"]) == (1, 3, 1, 1)
    assert sc["score"] == pytest.approx(1 - 3 + sc["prior"])
    other = Incident(title="other")
    s.add(other)
    s.flush()
    foreign = hyp.add_evidence(s, other.id, "lab_report:L3", "c", "low", "lab_report", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):                              # evidence of another incident
        hyp.link_evidence(s, h.id, foreign.id, "supports", "qi.rao", "QI")
    with pytest.raises(ValidationFailed):
        hyp.link_evidence(s, h.id, low.id, "sideways", "qi.rao", "QI")


def test_ranking_is_reproducible_and_refuted_goes_last(s):
    inc = s.info["inc"]
    a = hyp.create_hypothesis(s, inc, "A", "materials", "qi.rao", "QI")
    b = hyp.create_hypothesis(s, inc, "B", "equipment", "qi.rao", "QI")
    ev = hyp.add_evidence(s, inc, "inspection:I1", "x", "medium", "inspection", "qi.rao", "QI")
    hyp.link_evidence(s, b.id, ev.id, "supports", "qi.rao", "QI")
    first = [r["hypothesis_id"] for r in hyp.rank_hypotheses(s, inc)]
    assert first == [r["hypothesis_id"] for r in hyp.rank_hypotheses(s, inc)] and first[0] == b.id
    hyp.set_state(s, b.id, "refuted", "qi.rao", "QI", "disproved")
    assert [r["hypothesis_id"] for r in hyp.rank_hypotheses(s, inc)][-1] == b.id and a.id in first
