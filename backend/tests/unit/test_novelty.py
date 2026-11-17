from datetime import datetime

from zerotrace.correlation import novelty
from zerotrace.models import Complaint


def _complaint(text, when="2025-06-02 08:00:00"):
    return Complaint(source_id="N-1", raw_text=text, received_at=datetime.fromisoformat(when))


def test_scenario_style_text_is_novel_and_background_style_is_not(env):
    s, m, _ = env
    nm = m.novelty
    def check(text):
        c = _complaint(text)
        return novelty.assess(s, nm, m.index, c, m.provider.embed([text])[0])
    novel = check("Unusual residue in prepared product")
    familiar = check("Strange smell on opening")
    assert novel["flag"] is True and familiar["flag"] is False
    assert len(novel["neighbours"]) == nm.k
    assert all("distance" in n and "source_id" in n for n in novel["neighbours"])
    assert novel["mean_distance"] > novel["threshold"] >= familiar["mean_distance"]


def test_short_text_is_never_flagged(env):
    s, m, _ = env
    r = novelty.assess(s, m.novelty, m.index, _complaint("Leaking bottle"),
                       m.provider.embed(["Leaking bottle"])[0])
    assert r["flag"] is False and "too short" in r["reason"]


def test_threshold_is_a_historical_percentile(env):
    _, m, _ = env
    assert m.novelty.percentile == 99 and m.novelty.n_reference > 1000
    assert 0 < m.novelty.threshold < 1
