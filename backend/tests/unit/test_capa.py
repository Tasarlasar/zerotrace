"""CAPA required fields, prior-failure warning and effectiveness numbers (FR-060..062)."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from zerotrace.errors import PermissionDenied, ValidationFailed
from zerotrace.investigation import capa
from zerotrace.models import Capa, Complaint, Customer, Incident, IncidentComplaint, Product, ShipmentVolume

T0 = datetime(2025, 3, 1)


@pytest.fixture()
def s(engine):
    with Session(engine) as session:
        p, cu = Product(code="P", name="P"), Customer(source_ref="C", name="C")
        inc = Incident(title="t", status="investigating")
        session.add_all([p, cu, inc])
        session.flush()
        session.info.update(p=p, cu=cu, inc=inc)
        yield session


def spec(**kw):
    return {"description": "Add torque verification after every changeover", "owner": "ps.kumar",
            "due": T0 + timedelta(days=10), "rationale": "torque was low", "scope": "Line 3",
            "verification_method": "audit three changeovers", "effectiveness_review_date": T0 + timedelta(days=60),
            **kw}


def test_required_fields_are_enforced_and_listed(s):
    with pytest.raises(ValidationFailed) as e:
        capa.create_capa(s, s.info["inc"].id, spec(owner="", scope=None), "qi.rao", "QI")
    assert set(e.value.details["missing"]) == {"owner", "scope"}
    with pytest.raises(PermissionDenied):
        capa.create_capa(s, s.info["inc"].id, spec(), "csa.mehta", "CSA")


def test_prior_ineffective_action_is_shown_before_saving(s):
    s.add(Capa(incident_id=s.info["inc"].id, description="Add torque verification after every changeover",
               effectiveness="ineffective", status="verified"))
    s.flush()
    with pytest.raises(capa.PriorActionIneffective) as e:
        capa.create_capa(s, s.info["inc"].id, spec(), "qi.rao", "QI")
    assert e.value.details["prior"][0]["source"].startswith("capa:") and e.value.details["prior"][0]["similarity"] == 100
    assert s.query(Capa).count() == 1                                     # nothing was saved
    c = capa.create_capa(s, s.info["inc"].id, spec(), "qi.rao", "QI", acknowledge_prior_failures=True)
    assert c.status == "proposed" and s.query(Capa).count() == 2
    unrelated = capa.create_capa(s, s.info["inc"].id, spec(description="Replace cap supplier"), "qi.rao", "QI")
    assert unrelated.id


def test_historical_ineffective_corrective_action_also_warns(s):
    s.add(Complaint(source_id="H1", received_at=T0, raw_text="old", corrective_action_text="Retrain operators on cap torque",
                    action_effective=False, customer_id=s.info["cu"].id, product_id=s.info["p"].id))
    s.flush()
    found = capa.similar_failed_actions(s, "Retrain operators on cap torque")
    assert found and found[0]["source"].startswith("complaint:")


def _verified(s):
    c = capa.create_capa(s, s.info["inc"].id, spec(), "qi.rao", "QI")
    c.status, c.verified_at = "verified", T0 + timedelta(days=10)
    return c


def test_effectiveness_numbers_normalise_by_units_and_missing_volume_is_not_zero(s):
    cmp_ = []
    for d in (-5, -2, 3, 5, 6, 20):                                       # windows of 20 days: 2 before, 3 after (day 30 is outside)
        c = Complaint(source_id=f"X{d}", received_at=T0 + timedelta(days=10 + d), raw_text="x",
                      customer_id=s.info["cu"].id, product_id=s.info["p"].id)
        s.add(c)
        cmp_.append(c)
    s.flush()
    s.add(IncidentComplaint(incident_id=s.info["inc"].id, complaint_id=cmp_[0].id, membership="member"))
    cap = _verified(s)
    cap.effectiveness_review_date = T0 + timedelta(days=30)
    nums = capa.effectiveness_numbers(s, cap.id, as_of=T0 + timedelta(days=90))
    assert nums["before"]["complaints"] == 2 and nums["after"]["complaints"] == 3
    assert nums["before"]["rate_per_1000_units"] is None and "not normalisable" in nums["note"]
    s.add(ShipmentVolume(product_id=s.info["p"].id, period="2025-03", units=31000))
    s.add(ShipmentVolume(product_id=s.info["p"].id, period="2025-02", units=28000))
    s.flush()
    nums = capa.effectiveness_numbers(s, cap.id, as_of=T0 + timedelta(days=90))
    assert nums["after"]["units_shipped"] == pytest.approx(20000, rel=0.02)
    assert nums["after"]["rate_per_1000_units"] == pytest.approx(0.15, rel=0.05) and nums["note"] is None


def test_effective_needs_a_person_and_verified_actions(s):
    cap = capa.create_capa(s, s.info["inc"].id, spec(), "qi.rao", "QI")
    with pytest.raises(ValidationFailed):
        capa.sign_off_effectiveness(s, cap.id, "effective", "qm.iyer", "QM", {})
    cap.status = "verified"
    with pytest.raises(PermissionDenied):
        capa.sign_off_effectiveness(s, cap.id, "effective", "qi.rao", "QI", {})
    with pytest.raises(ValidationFailed):
        capa.sign_off_effectiveness(s, cap.id, "maybe", "qm.iyer", "QM", {})
    capa.sign_off_effectiveness(s, cap.id, "effective", "qm.iyer", "QM", {"n": 1})
    assert cap.effectiveness == "effective" and cap.effectiveness_signed_by == "qm.iyer"
