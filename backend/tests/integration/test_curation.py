"""FR-023: merge, split and remove incident members, plus FR-027 recurrence (real pipeline)."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from tests.conftest import replay_rows
from zerotrace.correlation import curation
from zerotrace.correlation.incidents import correlate_complaint, incident_members
from zerotrace.correlation.recurrence import detect_recurrence
from zerotrace.correlation.scorer import ProfileBuilder
from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.ingestion.importer import Resolvers
from zerotrace.models import (
    AuditEvent,
    Capa,
    Complaint,
    Incident,
    IncidentComplaint,
    IncidentExclusion,
    RecurrenceFlag,
)
from zerotrace.nlp.pipeline import ingest_and_process


@pytest.fixture()
def world(env):
    s, m, synth = env
    builder, res = ProfileBuilder(s, m.index, m.tax), Resolvers(s)
    for tag in ("s1", "s2"):
        for r in replay_rows(synth, tag):
            ingest_and_process(s, r, m, builder, res, source_system="replay")
    s.flush()
    return s, m, builder, res


def cid(s, sid):
    return s.scalars(select(Complaint).where(Complaint.source_id == sid)).one().id


def incident_of(s, sid):
    row = s.scalars(select(IncidentComplaint).where(
        IncidentComplaint.complaint_id == cid(s, sid),
        IncidentComplaint.membership.in_(("member", "pending_batch")))).first()
    return row.incident_id if row else None


def members(s, iid):
    return {s.get(Complaint, x.complaint_id).source_id for x in incident_members(s, iid)}


def test_remove_requires_role_and_reason(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-3")
    with pytest.raises(PermissionDenied):
        curation.remove_member(s, iid, cid(s, "C-S1-3"), "wrong", "ps1", "PS", b, m.cfg)
    with pytest.raises(PermissionDenied):
        curation.remove_member(s, iid, cid(s, "C-S1-3"), "wrong", "csa1", "CSA", b, m.cfg)
    with pytest.raises(ValidationFailed):
        curation.remove_member(s, iid, cid(s, "C-S1-3"), "  ", "qi1", "QI", b, m.cfg)
    assert "C-S1-3" in members(s, iid)                       # nothing changed


def test_remove_keeps_history_audits_and_is_not_regrouped(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-3")
    curation.remove_member(s, iid, cid(s, "C-S1-3"), "different product line", "qi1", "QI", b, m.cfg)
    assert "C-S1-3" not in members(s, iid) and {"C-S1-1", "C-S1-2"} <= members(s, iid)
    row = s.scalars(select(IncidentComplaint).where(
        IncidentComplaint.incident_id == iid, IncidentComplaint.complaint_id == cid(s, "C-S1-3"))).one()
    assert row.membership == "removed" and row.explanation["removed_reason"]   # history kept
    ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "incident.remove_member")).one()
    assert ev.actor == "qi1" and ev.after["reason"] == "different product line"
    assert s.scalars(select(IncidentExclusion)).first() is not None
    # the engine runs again on the removed complaint: it must not rejoin
    c = s.get(Complaint, cid(s, "C-S1-3"))
    b.invalidate(c.id)
    out = correlate_complaint(s, c, b, m.cfg, "system")
    assert out.incident_id != iid and "C-S1-3" not in members(s, iid)
    assert row.membership == "removed"


def test_split_keeps_both_histories_and_does_not_remerge(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-1")
    before = members(s, iid)
    res = curation.split_incident(s, iid, [cid(s, "C-S1-3"), cid(s, "C-S1-5")], "two separate causes?",
                                  "qm1", "QM", b, m.cfg)
    new = res["new_incident"]
    assert members(s, new) == {"C-S1-3", "C-S1-5"}
    assert members(s, iid) == before - {"C-S1-3", "C-S1-5"}
    old_rows = {s.get(Complaint, r.complaint_id).source_id: r for r in s.scalars(
        select(IncidentComplaint).where(IncidentComplaint.incident_id == iid))}
    assert old_rows["C-S1-3"].membership == "split_out" and old_rows["C-S1-3"].explanation["split_to"] == new
    new_rows = s.scalars(select(IncidentComplaint).where(IncidentComplaint.incident_id == new)).all()
    assert all(r.explanation["split_from"] == iid and r.link_score is not None for r in new_rows)
    ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "incident.split")).one()
    assert ev.actor == "qm1" and ev.after["reason"]
    # re-evaluating every complaint again must not join the split pair back together
    for sid in ("C-S1-1", "C-S1-2", "C-S1-3", "C-S1-5"):
        c = s.get(Complaint, cid(s, sid))
        b.invalidate(c.id)
        correlate_complaint(s, c, b, m.cfg, "system")
    assert members(s, new) == {"C-S1-3", "C-S1-5"}
    assert not ({"C-S1-1", "C-S1-2"} & members(s, new))
    assert members(s, iid) == before - {"C-S1-3", "C-S1-5"}


def test_split_validation(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-1")
    everyone = [x.complaint_id for x in incident_members(s, iid)]
    with pytest.raises(ValidationFailed):
        curation.split_incident(s, iid, everyone, "all", "qm1", "QM", b, m.cfg)
    with pytest.raises(ValidationFailed):
        curation.split_incident(s, iid, [cid(s, "C-S2-1")], "not a member", "qm1", "QM", b, m.cfg)


def test_exclusion_lifts_only_with_new_evidence(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-3")
    curation.remove_member(s, iid, cid(s, "C-S1-3"), "reason", "qi1", "QI", b, m.cfg)
    ex = s.scalars(select(IncidentExclusion)).first()
    other = ex.complaint_b_id if ex.complaint_a_id == cid(s, "C-S1-3") else ex.complaint_a_id
    same = {"terms": [{"term": t.split(":")[0], "shared": [t.split(":", 1)[1]]} for t in ex.signature]}
    assert other in curation.blocked_others(s, cid(s, "C-S1-3"), {other: same})
    more = {"terms": same["terms"] + [{"term": "shared_batch", "shared": ["B999"]}]}
    assert other not in curation.blocked_others(s, cid(s, "C-S1-3"), {other: more})


def test_merge_moves_members_and_lifts_exclusions(world):
    s, m, b, _ = world
    i1, i2 = incident_of(s, "C-S1-1"), incident_of(s, "C-S2-2")
    assert i1 != i2
    both = members(s, i1) | members(s, i2)
    with pytest.raises(ValidationFailed):
        curation.merge_incidents(s, i1, i1, "same", "qi1", "QI", b)
    res = curation.merge_incidents(s, i1, i2, "same investigation", "qi1", "QI", b)
    assert members(s, i1) == both and members(s, i2) == set()
    assert s.get(Incident, i2).status == "merged"
    assert s.scalars(select(AuditEvent).where(AuditEvent.action == "incident.merge")).one().after["reason"]
    assert res["moved"] > 0
    src = s.scalars(select(IncidentComplaint).where(IncidentComplaint.incident_id == i2)).all()
    assert src and all(r.membership == "merged_out" for r in src)      # source history kept


def test_removing_last_member_dismisses_incident_without_deleting(world):
    s, m, b, _ = world
    iid = incident_of(s, "C-S1-1")
    for x in list(incident_members(s, iid)):
        curation.remove_member(s, iid, x.complaint_id, "bad grouping", "qi1", "QI", b, m.cfg)
    assert s.get(Incident, iid).status == "dismissed"
    assert s.scalars(select(IncidentComplaint).where(IncidentComplaint.incident_id == iid)).all()


# ------------------------------------------------------------------ FR-027
def _close_s1(s, iid):
    inc = s.get(Incident, iid)
    inc.status = "closed"
    capa = Capa(incident_id=iid, description="Supplier S-07 lot quarantine and incoming inspection",
                status="closed")
    s.add(capa)
    s.flush()
    return capa


def _new_complaint(s, m, b, res, sid, product, batch, text, days=30):
    last = max(c.received_at for c in s.scalars(select(Complaint).where(Complaint.source_id.like("C-S1-%"))))
    row = {"source_id": sid, "received_at": (last + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),
           "customer_ref": "CUST-S1-A", "product_ref": product, "batch_text": batch, "text": text}
    return ingest_and_process(s, row, m, b, res, source_system="replay")


def test_recurrence_flags_closed_incident_and_links_capa(world):
    s, m, b, res = world
    iid = incident_of(s, "C-S1-1")
    capa = _close_s1(s, iid)
    out = _new_complaint(s, m, b, res, "REC-1", "X", "B401", "Translucent particles appear after mixing")
    assert [r["incident_id"] for r in out["recurrence"]] == [iid]
    flag = s.scalars(select(RecurrenceFlag)).one()
    assert flag.capa_id == capa.id and flag.status == "possible"
    assert "hypothesis" in flag.explanation["note"] and flag.explanation["matched_complaint"].startswith("C-S1")
    assert s.get(Incident, iid).status == "closed"                    # never reopened by the engine
    assert incident_of(s, "REC-1") != iid                             # closed incidents take no members
    # idempotent
    detect_recurrence(s, s.get(Complaint, cid(s, "REC-1")), b, m.cfg)
    assert len(s.scalars(select(RecurrenceFlag)).all()) == 1


def test_recurrence_needs_scope_overlap_not_just_similar_text(world):
    s, m, b, res = world
    _close_s1(s, incident_of(s, "C-S1-1"))
    out = _new_complaint(s, m, b, res, "REC-2", "P037", "K00109", "Translucent particles appear after mixing")
    assert out["recurrence"] == []
    out = _new_complaint(s, m, b, res, "REC-3", "X", "", "Translucent particles appear after mixing", days=31)
    assert out["recurrence"] == []                                    # no firm batch, no scope evidence


def test_open_incident_is_not_a_recurrence_target(world):
    s, m, b, res = world
    out = _new_complaint(s, m, b, res, "REC-4", "X", "B401", "Translucent particles appear after mixing")
    assert out["recurrence"] == []
