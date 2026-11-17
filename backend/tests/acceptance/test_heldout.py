"""Held-out check for the correlation weights and thresholds (review finding G2-5).

The weights in config/correlation.yaml were tuned on seed 42. These runs use data the tuning
never saw: other generator seeds (different background history, complaint stream, batches and
quality tests) and a perturbed replay (reworded text with typos, shifted times, reformatted
batch codes). The same outcome checks as AT-S1-02/04 and AT-S2-01/07 must hold. Nothing here
changes the config; a failure means the weights do not generalise. Seed 42 is the acceptance suite.
"""
import json
import re
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.correlation.incidents import incident_members
from zerotrace.correlation.scorer import ProfileBuilder
from zerotrace.db import make_engine
from zerotrace.ingestion.importer import Resolvers
from zerotrace.models import Complaint, Incident
from zerotrace.nlp.pipeline import build_models, classify_all, ingest_and_process, load_models
from zerotrace.synth.generator import Params, generate
from zerotrace.synth.loader import seed

S1 = {"C-S1-1", "C-S1-2", "C-S1-3", "C-S1-4", "C-S1-5"}
S2 = {"C-S2-1", "C-S2-2", "C-S2-3", "C-S2-4"}
NEGATIVES = {"C-S1-NC1", "C-S1-NC2", "C-S2-N"}


def perturb(row: dict, i: int) -> dict:
    r = dict(row)
    words = r["text"].split()
    k = i % len(words)
    if len(words[k]) > 4:                                   # drop one letter (typo)
        words[k] = words[k][:2] + words[k][3:]
    text = " ".join(words).lower()
    r["text"] = ("FWD: RE: " if i % 2 else "") + text
    t = datetime.strptime(r["received_at"], "%Y-%m-%d %H:%M:%S") + timedelta(hours=(i % 5) - 2)
    r["received_at"] = t.strftime("%Y-%m-%d %H:%M:%S")
    if r["batch_text"] and re.fullmatch(r"[A-Z]\d+", r["batch_text"]):
        r["batch_text"] = f"{r['batch_text'][0].lower()}-0{r['batch_text'][1:]}" if i % 2 else r["batch_text"]
    return r


def run(tmp_path, seed_no: int, perturbed: bool):
    synth = tmp_path / "synth"
    generate(synth, Params.small(1500, seed=seed_no))
    db = tmp_path / "h.db"
    eng = make_engine(f"sqlite:///{db}")
    seed(eng, "all", reset=True, directory=synth)
    with Session(eng) as s:
        m, _ = build_models(s, tmp_path / "models", save=True, synth_dir=synth)
        classify_all(s, m)
        s.commit()
    with Session(eng) as s:
        m = load_models(s, tmp_path / "models")
        b, res = ProfileBuilder(s, m.index, m.tax), Resolvers(s)
        snaps = {}
        for tag in ("s1", "s2"):
            rows = sorted(json.loads((synth / f"{tag}_replay.json").read_text()),
                          key=lambda r: (r["received_at"], r["source_id"]))
            if perturbed:
                rows = [perturb(r, i) for i, r in enumerate(rows)]
                rows.sort(key=lambda r: (r["received_at"], r["source_id"]))
            for r in rows:
                ingest_and_process(s, r, m, b, res, source_system="replay")
                snaps[r["source_id"]] = snapshot(s)
        final = snapshot(s)
        yield s, snaps, final
    eng.dispose()


def snapshot(s):
    out = {}
    for inc in s.scalars(select(Incident)):
        mem = incident_members(s, inc.id)
        out[inc.id] = {
            "members": {s.get(Complaint, x.complaint_id).source_id for x in mem if x.membership == "member"},
            "pending": {s.get(Complaint, x.complaint_id).source_id for x in mem if x.membership == "pending_batch"}}
    return out


def check(snaps, final):
    s1 = next(d for d in final.values() if "C-S1-2" in d["members"])
    s2 = next(d for d in final.values() if "C-S2-1" in d["members"])
    assert S1 <= s1["members"] | s1["pending"]                          # five complaints, one incident
    assert S2 <= s2["members"] | s2["pending"]
    assert "C-S1-4" not in s1["members"]                                # missing batch stays pending
    # negative controls must stay out of the scenario incidents (AT-S1-04, AT-S2-01)
    assert not (NEGATIVES & (s1["members"] | s1["pending"] | s2["members"] | s2["pending"]))
    assert not ((s1["members"] | s1["pending"]) & (s2["members"] | s2["pending"]))
    assert {"C-S1-1", "C-S1-2"} <= next(d for d in snaps["C-S1-2"].values() if "C-S1-2" in d["members"])["members"]


pytestmark = pytest.mark.slow            # each case builds a dataset and models (about 10 s); `make heldout`


@pytest.mark.parametrize("seed_no", [1, 2, 3, 7, 11, 2024])
def test_other_seeds(tmp_path, seed_no):
    for s, snaps, final in run(tmp_path, seed_no, perturbed=False):
        check(snaps, final)
        nc1_is_watch_only(s)


@pytest.mark.parametrize("seed_no", [7, 99, 5])
def test_perturbed_replay(tmp_path, seed_no):
    for s, snaps, final in run(tmp_path, seed_no, perturbed=True):
        check(snaps, final)
        nc1_is_watch_only(s)


def nc1_is_watch_only(s):
    """C-S1-NC1 is never a member anywhere and stays visible as a watch link for review."""
    from zerotrace.models import IncidentComplaint
    c = s.scalars(select(Complaint).where(Complaint.source_id == "C-S1-NC1")).one()
    rows = s.scalars(select(IncidentComplaint).where(IncidentComplaint.complaint_id == c.id)).all()
    assert rows and {r.membership for r in rows} == {"watch"}
