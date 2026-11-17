import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.entity_resolution import (
    EntityResolver,
    confirm_alias,
    reverse_alias,
)
from zerotrace.models import Customer, EntityAlias, Product


@pytest.fixture()
def refdata(engine):
    with Session(engine) as s:
        s.add_all([
            Product(code="P001", name="Instant Cocoa Mix", family="Dry mixes"),
            Product(code="P002", name="Instant Cocoa Mixes Large", family="Dry mixes"),
            Product(code="X", name="Product X", family="Dry mixes"),
            Customer(source_ref="CUST-0001", name="Alpha Foods Pvt Ltd"),
            Customer(source_ref="CUST-0002", name="Alpha Foods Pvt Limited"),
            Customer(source_ref="CUST-0003", name="Zenith Retail"),
        ])
        s.commit()
        yield s


def test_exact_and_normalised_match(refdata):
    r = EntityResolver(refdata, "product")
    assert r.resolve("P001").method == "exact"
    assert r.resolve(" product x ").resolved
    assert r.resolve("p-001").entity_id == r.resolve("P001").entity_id
    c = EntityResolver(refdata, "customer")
    assert c.resolve("cust-0003").resolved
    assert c.resolve("Zenith Retail").resolved


def test_no_match_and_blank(refdata):
    c = EntityResolver(refdata, "customer")
    assert c.resolve("Totally Different Name").method == "none"
    assert c.resolve("   ").method == "none" and not c.resolve(None).resolved


def test_fuzzy_between_thresholds_is_proposed_not_applied(refdata):
    c = EntityResolver(refdata, "customer")
    m = c.resolve("Zenith Retial")  # one transposition: above 0.92, below 0.98
    assert not m.resolved and m.method == "fuzzy_proposed"
    assert m.alternatives and m.alternatives[0]["score"] >= 0.92
    alias = refdata.scalars(select(EntityAlias)).one()
    assert alias.status == "proposed" and alias.alternatives


def test_ambiguous_fuzzy_match_never_chosen(refdata):
    refdata.add_all([Customer(source_ref="CUST-0101", name="Riverside Wholesale North"),
                     Customer(source_ref="CUST-0102", name="Riverside Wholesale South")])
    refdata.commit()
    c = EntityResolver(refdata, "customer")
    m = c.resolve("Riverside Wholesale Nort")   # closer to North, but South is within the gap
    assert not m.resolved
    assert m.method in ("ambiguous", "fuzzy_proposed")
    assert len(m.alternatives) >= 1
    alias = refdata.scalars(select(EntityAlias)).one()
    assert alias.status == "proposed"           # needs a human either way


def test_confirm_requires_data_admin_and_is_reversible(refdata):
    c = EntityResolver(refdata, "customer")
    c.resolve("Zenith Retial")
    alias = refdata.scalars(select(EntityAlias)).one()
    cust = refdata.scalars(select(Customer).where(Customer.source_ref == "CUST-0003")).one()
    with pytest.raises(ValidationFailed):
        confirm_alias(refdata, alias.id, "bob", "QI", cust.id)
    confirm_alias(refdata, alias.id, "dana", "DA", cust.id)
    assert EntityResolver(refdata, "customer").resolve("Zenith Retial").entity_id == cust.id
    reverse_alias(refdata, alias.id, "dana")
    assert not EntityResolver(refdata, "customer").resolve("Zenith Retial").resolved
    # nothing was overwritten: the customer row still has its own name
    assert refdata.get(Customer, cust.id).name == "Zenith Retail"
    ok, _ = audit.verify_chain(refdata)
    assert ok


def test_auto_alias_at_098_is_a_reversible_alias_row(refdata):
    long_name = "Northern Provisions And Trading Company Of The Western Region"
    refdata.add(Customer(source_ref="CUST-0009", name=long_name))
    refdata.commit()
    c = EntityResolver(refdata, "customer")
    m = c.resolve("Northern Provisions And Trading Company Of The Western Regoin")
    assert m.method == "fuzzy_auto" and m.resolved and m.score >= 0.98
    alias = refdata.scalars(select(EntityAlias)).one()
    assert alias.status == "auto" and alias.method == "fuzzy_auto" and alias.alternatives
    reverse_alias(refdata, alias.id, "dana")
    assert not EntityResolver(refdata, "customer").resolve(
        "Northern Provisions And Trading Company Of The Western Regoin").resolved
