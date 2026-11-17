"""Acknowledgement clock in business hours and its alerts (FR-050)."""
from datetime import datetime

import pytest
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.models import Alert, Complaint, Customer, Product, Resolution
from zerotrace.resolution import policy as pol
from zerotrace.resolution import sla

CFG = config.load_yaml("policy")
POLICY = pol.Policy(CFG, 1)
FRI_AFTERNOON = datetime(2025, 6, 27, 16, 0)       # a Friday


def test_business_hours_skip_nights_and_weekends():
    assert sla.add_business_hours(datetime(2025, 7, 1, 10, 0), 4, CFG) == datetime(2025, 7, 1, 14, 0)
    assert sla.add_business_hours(FRI_AFTERNOON, 4, CFG) == datetime(2025, 6, 30, 12, 0)    # Monday
    assert sla.add_business_hours(datetime(2025, 6, 28, 12, 0), 1, CFG) == datetime(2025, 6, 30, 10, 0)
    assert sla.add_business_hours(datetime(2025, 7, 1, 7, 0), 1, CFG) == datetime(2025, 7, 1, 10, 0)


def test_business_minutes_between_and_days():
    assert sla.business_minutes_between(FRI_AFTERNOON, datetime(2025, 6, 30, 10, 0), CFG) == 120
    assert sla.add_business_days(FRI_AFTERNOON, 1, CFG) == datetime(2025, 6, 30, 16, 0)
    assert sla.add_business_days(datetime(2025, 7, 1, 10, 0), 3, CFG) == datetime(2025, 7, 4, 10, 0)


@pytest.fixture()
def one(engine):
    with Session(engine) as s:
        p, cu = Product(code="P", name="P"), Customer(source_ref="C", name="C")
        s.add_all([p, cu])
        s.flush()
        c = Complaint(source_id="C-1", received_at=datetime(2025, 7, 1, 9, 0), raw_text="x",
                      customer_id=cu.id, product_id=p.id)
        s.add(c)
        s.flush()
        s.add(Resolution(complaint_id=c.id, customer_id=cu.id, remedy_tier="1", origin="complaint"))
        s.flush()
        s.info["c"] = c
        yield s


def test_warning_at_75_percent_breach_after_target_one_alert_each(one):
    c = one.info["c"]
    assert sla.check_slas(one, POLICY, datetime(2025, 7, 1, 10, 0)) == []
    assert sla.check_slas(one, POLICY, datetime(2025, 7, 1, 12, 15)) == [f"sla_warn:{c.id}"]
    sla.check_slas(one, POLICY, datetime(2025, 7, 1, 12, 30))
    assert one.query(Alert).filter_by(kind="sla_warning").count() == 1
    assert sla.check_slas(one, POLICY, datetime(2025, 7, 1, 13, 30)) == [f"sla_breach:{c.id}"]
    assert one.query(Alert).filter_by(kind="sla_breach", target_role="QM").count() == 1


def test_acknowledging_stops_the_clock_and_alerts(one):
    c = one.info["c"]
    sla.acknowledge(one, c.id, "csa.mehta", "CSA", at=datetime(2025, 7, 1, 10, 0))
    assert sla.sla_clock(one, c.id, POLICY, datetime(2025, 7, 9, 9, 0))["state"] == "acknowledged"
    assert sla.check_slas(one, POLICY, datetime(2025, 7, 9, 9, 0)) == []
    from zerotrace.errors import PermissionDenied
    with pytest.raises(PermissionDenied):
        sla.acknowledge(one, c.id, "exec.x", "EXEC")


def test_safety_complaint_target_is_one_hour(one):
    c = one.info["c"]
    c.safety_flag = True
    clock = sla.sla_clock(one, c.id, POLICY, datetime(2025, 7, 1, 9, 30))
    assert clock["target_business_hours"] == 1 and clock["due_at"] == datetime(2025, 7, 1, 10, 0)
    assert clock["state"] == "ok"
    assert sla.sla_clock(one, c.id, POLICY, datetime(2025, 7, 1, 9, 50))["state"] == "warning"
