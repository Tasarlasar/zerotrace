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
