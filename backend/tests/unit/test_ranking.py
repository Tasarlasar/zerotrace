"""Product, line and supplier risk ranking (FR-074): visible counts and weights."""
from datetime import datetime

from tests.unit.test_checklist import NOW, _chronic_z, s  # noqa: F401  (fixture reuse)
from zerotrace.analytics import ranking
from zerotrace.models import IncidentScope, MaterialLot, Supplier


def test_ranking_scores_are_the_visible_weighted_sum(s):  # noqa: F811
    _chronic_z(s)
    r = ranking.risk_ranking(s)
    z = r["products"][0]
    assert z["name"] == "Z" and (z["complaints_12m"], z["chronic_pairs"], z["live_incidents"]) == (3, 1, 0)
    assert z["score"] == 3 * 1 + 1 * 10
    line = r["lines"][0]
    assert line["name"] == "L3" and line["live_incidents"] == 1 and line["verified_causes"] == 1
    assert line["score"] == 25 + 50
    assert [x["name"] for x in r["lines"]] == ["L3"] and r["suppliers"] == []


def test_supplier_ranks_by_live_incidents_and_dismissed_ones_are_ignored(s):  # noqa: F811
    inc = s.info["inc"]
    sup = Supplier(code="S-07", name="S7")
    s.add(sup)
    s.flush()
    lot = MaterialLot(lot_code="L-1", supplier_id=sup.id, received_at=datetime(2025, 1, 1))
    s.add(lot)
    s.flush()
    s.add(IncidentScope(incident_id=inc.id, entity_type="material_lot", entity_id=lot.id, impact_status="potential"))
    s.flush()
    assert ranking.risk_ranking(s)["suppliers"] == [{"name": "S-07", "score": 25, "live_incidents": 1}]
    inc.status = "dismissed"
    s.flush()
    r = ranking.risk_ranking(s)
    assert r["suppliers"] == [] and r["lines"] == []
