from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.correlation import incidents
from zerotrace.correlation.scorer import load_cfg
from zerotrace.models import Complaint, ComplaintLink, Hypothesis, Incident, IncidentComplaint

T0 = datetime(2025, 6, 2, 8)


class FakeBuilder:
    def build(self, c):
        return SimpleNamespace(category="contamination", has_firm=True, source_id=c.source_id)

    def invalidate(self, _):
        pass


def result(a, b, score, cand=False):
    return {"score": score, "terms": [], "uses_unconfirmed_candidates": cand,
            "complaint_a": a.source_id, "complaint_b": b.source_id, "summary": f"fake {score}"}


@pytest.fixture()
def world(engine, monkeypatch):
    with Session(engine) as s:
        cs = {}
        for i, name in enumerate(["a", "b", "c", "d"]):
            c = Complaint(source_id=name, raw_text=f"text {name}", received_at=T0 + timedelta(hours=i))
            s.add(c)
            cs[name] = c
        i1, i2 = Incident(title="i1"), Incident(title="i2")
        s.add_all([i1, i2])
        s.flush()
        s.add_all([IncidentComplaint(incident_id=i1.id, complaint_id=cs["a"].id, membership="member"),
                   IncidentComplaint(incident_id=i2.id, complaint_id=cs["b"].id, membership="member")])
        s.flush()
        scores = {}
        monkeypatch.setattr(incidents, "score_pair",
                            lambda p, q, cfg: result(*scores[(p.source_id, q.source_id)]))
        yield s, cs, (i1, i2), scores
        s.rollback()


def _run(s, cs, scores, new="c"):
    cfg = load_cfg()
    # scores keyed by (new, other) -> (a_complaint, b_complaint, score)
    return incidents.correlate_complaint(s, cs[new], FakeBuilder(), cfg)


def test_two_incidents_within_margin_is_ambiguous_and_nothing_is_attached(world):
    s, cs, (i1, i2), scores = world
    scores[("c", "a")] = (cs["c"], cs["a"], 0.70)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.68)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.10)
    out = _run(s, cs, scores)
    assert out.action == "ambiguous" and set(out.ambiguous_incidents) == {i1.id, i2.id}
    rows = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == cs["c"].id)).all()
    assert len(rows) == 2 and all(r.membership == "watch" for r in rows)
    assert all(r.explanation["ambiguous_between"] for r in rows)
    assert s.scalars(select(Hypothesis)).first() is None


def test_clear_winner_attaches_to_best_and_other_is_watch_only(world):
    s, cs, (i1, i2), scores = world
    scores[("c", "a")] = (cs["c"], cs["a"], 0.90)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.60)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.10)
    out = _run(s, cs, scores)
    assert out.action == "attached" and out.incident_id == i1.id
    rows = {r.incident_id: r for r in s.scalars(select(IncidentComplaint).where(
        IncidentComplaint.complaint_id == cs["c"].id))}
    assert rows[i1.id].membership == "member" and rows[i2.id].membership == "watch"


def test_pending_batch_members_are_never_anchors(world):
    s, cs, (i1, _), scores = world
    pend = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == cs["a"].id)).one()
    pend.membership = "pending_batch"
    s.flush()
    scores[("c", "a")] = (cs["c"], cs["a"], 0.95)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.05)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.05)
    out = _run(s, cs, scores)
    assert out.action == "none"                       # strong link to a pending member is not enough


def test_below_incident_threshold_gives_watch_link_only(world):
    s, cs, (i1, _), scores = world
    scores[("c", "a")] = (cs["c"], cs["a"], 0.45)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.05)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.05)
    out = _run(s, cs, scores)
    assert out.action == "watch"
    rows = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == cs["c"].id)).all()
    assert [r.membership for r in rows] == ["watch"]
    link = s.scalars(select(ComplaintLink)).one()
    assert link.kind == "watch" and link.explanation["summary"]


def test_every_link_points_at_two_source_complaints(world):
    s, cs, _, scores = world
    scores[("c", "a")] = (cs["c"], cs["a"], 0.9)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.4)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.2)
    _run(s, cs, scores)
    for link in s.scalars(select(ComplaintLink)):
        assert s.get(Complaint, link.complaint_a_id) and s.get(Complaint, link.complaint_b_id)
        assert link.config_version is None or link.config_version >= 1


# ------------------------------------------------------------- dominant-entity agreement
class SetBuilder:
    """Profiles with explicit firm identifier sets per complaint source id."""
    def __init__(self, sets):
        self.sets = sets

    def build(self, c):
        st = self.sets.get(c.source_id, {})
        return SimpleNamespace(category="contamination", has_firm=bool(st), source_id=c.source_id,
                               firm=st, cand=[])

    def invalidate(self, _):
        pass


def _sets(batch, run, *lots):
    return {"batch": {batch: batch}, "run": {run: run}, "lot": {x: x for x in lots}}


def test_complaint_not_sharing_dominant_entity_stays_watch(world, monkeypatch):
    s, cs, (i1, i2), scores = world
    s.add(IncidentComplaint(incident_id=i1.id, complaint_id=cs["d"].id, membership="member"))
    s.flush()
    b = SetBuilder({"a": _sets("B1", "R1", "L-77", "L-27"), "d": _sets("B2", "R1", "L-77", "L-27"),
                    "b": _sets("B9", "R9", "L-99"), "c": _sets("B5", "R5", "L-55")})
    scores[("c", "a")] = (cs["c"], cs["a"], 0.70)
    scores[("c", "d")] = (cs["c"], cs["d"], 0.70)
    scores[("c", "b")] = (cs["c"], cs["b"], 0.05)
    out = incidents.correlate_complaint(s, cs["c"], b, load_cfg())
    assert out.action == "watch"
    row = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == cs["c"].id,
                                                    IncidentComplaint.incident_id == i1.id)).one()
    chk = row.explanation["dominant_entity_check"]
    assert row.membership == "watch" and chk["passed"] is False
    assert chk["incident_dominant"] == ["L-27", "L-77", "R1"]          # shared by a and d (B1/B2 differ)


def test_lot_only_member_does_not_vote_and_is_demoted_when_dominance_settles(world):
    s, cs, (i1, _), scores = world
    # a and d share run R1 (voters); c joined via lot L-27 only; b is a second lot-L-77 member
    for name in ("d", "c"):
        s.add(IncidentComplaint(incident_id=i1.id, complaint_id=cs[name].id, membership="member",
                                explanation={}))
    s.flush()
    sets = {"a": _sets("B1", "R1", "L-77", "L-27"), "d": _sets("B2", "R1", "L-77", "L-27"),
            "c": _sets("B5", "R5", "L-27")}
    b = SetBuilder(sets)
    dom = incidents.dominant_entities(s, i1.id, b)
    assert {"L-77", "L-27", "R1"} <= set(dom["codes"])                # tie: c's lot does not win
    assert incidents.converge(s, i1.id, b, "system") == []
    # two more complaints from another run arrive on lot L-77; dominance settles on L-77
    e = Complaint(source_id="e", raw_text="e", received_at=T0)
    f = Complaint(source_id="f", raw_text="f", received_at=T0)
    s.add_all([e, f])
    s.flush()
    for x in (e, f):
        s.add(IncidentComplaint(incident_id=i1.id, complaint_id=x.id, membership="member", explanation={}))
    sets.update({"e": _sets("B7", "R7", "L-77"), "f": _sets("B8", "R7", "L-77")})
    s.flush()
    assert incidents.dominant_entities(s, i1.id, b)["codes"] == ["L-77"]
    assert incidents.converge(s, i1.id, b, "system") == ["c"]
    row = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == cs["c"].id)).one()
    assert row.membership == "watch" and "review" in row.explanation["dominant_entity_check"]["note"]


def test_converge_never_touches_human_merged_rows(world):
    s, cs, (i1, _), _ = world
    s.add(IncidentComplaint(incident_id=i1.id, complaint_id=cs["d"].id, membership="member", explanation={}))
    s.add(IncidentComplaint(incident_id=i1.id, complaint_id=cs["c"].id, membership="member",
                            explanation={"merged_from": "x"}))
    s.flush()
    b = SetBuilder({"a": _sets("B1", "R1", "L-77"), "d": _sets("B2", "R1", "L-77"), "c": _sets("B5", "R5", "L-5")})
    assert incidents.converge(s, i1.id, b, "system") == []
