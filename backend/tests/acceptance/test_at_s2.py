"""Scenario 2 acceptance tests AT-S2-01, 02 (complaint-derived part), 05, 07 (TRD 14.3)."""
from sqlalchemy import select

from zerotrace.correlation.incidents import incident_members
from zerotrace.models import IncidentComplaint, IncidentScope
from zerotrace.trace.scope import build_scope

S2 = {"C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4"}


def s2_incident(snapshot):
    return next((d for d in snapshot.values() if "C-S2-1" in d["members"]), None)


def test_at_s2_01_single_line_incident_and_negative_control(replayed):
    s = replayed.s
    after2 = s2_incident(replayed.after["C-S2-2"])
    assert {"C-S2-1", "C-S2-2"} <= after2["members"]
    after3 = s2_incident(replayed.after["C-S2-3"])
    assert {"C-S2-1", "C-S2-2", "C-S2-3"} <= after3["members"]
    final = s2_incident(replayed.after["C-S2-4"])
    assert "C-S2-N" not in final["members"] | final["pending"]
    inc = replayed.incident_of("C-S2-1")
    scope = build_scope(s, inc)
    rows = s.scalars(select(IncidentScope).where(IncidentScope.incident_id == inc)).all()
    runs = {r.basis["run_ref"] for r in rows if r.entity_type == "production_run"}
    batches = {r.basis["batch_code"] for r in rows if r.entity_type == "batch" and r.impact_status == "confirmed"}
    assert runs == {"R-L3-1207"} and batches == {"B310"}          # one run, one batch, one line
    n_rows = s.scalars(select(IncidentComplaint).where(
        IncidentComplaint.complaint_id == replayed.cid("C-S2-N"))).all()
    assert all(r.membership == "watch" for r in n_rows)
    assert scope["lead_suspect_lots"] == [] or "L-7701" not in scope["lead_suspect_lots"]


def test_at_s2_02_suspect_range_from_complaints_and_rest_unverified(replayed):
    s = replayed.s
    inc = replayed.incident_of("C-S2-1")
    scope = build_scope(s, inc)
    sr = scope["serial_ranges"][0]
    assert (sr["from"], sr["to"]) == (4412, 4701)
    rows = [r for r in s.scalars(select(IncidentScope).where(
        IncidentScope.incident_id == inc, IncidentScope.entity_type == "serial_range"))]
    assert {(r.basis["from"], r.basis["to"], r.impact_status) for r in rows} == {
        (4412, 4701, "potential"), (4000, 4411, "unverified"), (4702, 4999, "unverified")}


def test_at_s2_05_missing_serial_attaches_via_batch_and_text_with_gap(replayed):
    s = replayed.s
    c4 = replayed.cid("C-S2-4")
    mem = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == c4)).one()
    assert mem.membership == "member"                             # batch is stated, so it is a firm member
    t = {i["term"]: i for i in mem.explanation["terms"]}
    assert t["shared_batch"]["value"] == 1.0 and t["text_similarity"]["cosine"] > 0
    scope = build_scope(s, mem.incident_id)
    gaps = [g for g in scope["gaps"] if g["kind"] == "serial_unconfirmed"]
    assert gaps and gaps[0]["complaint"] == "C-S2-4"
    assert (scope["serial_ranges"][0]["from"], scope["serial_ranges"][0]["to"]) == (4412, 4701)


def test_at_s2_07_two_scenarios_two_incidents_no_shared_members(replayed):
    s = replayed.s
    s1 = replayed.incident_of("C-S1-2")
    s2 = replayed.incident_of("C-S2-1")
    assert s1 and s2 and s1 != s2
    m1 = {x.complaint_id for x in incident_members(s, s1, include_watch=False)}
    m2 = {x.complaint_id for x in incident_members(s, s2, include_watch=False)}
    assert m1 and m2 and not (m1 & m2)
