import shutil
import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import replay_rows
from zerotrace.correlation.incidents import incident_members
from zerotrace.correlation.scorer import ProfileBuilder
from zerotrace.db import make_engine
from zerotrace.ingestion.importer import Resolvers
from zerotrace.models import Complaint, Incident
from zerotrace.nlp.pipeline import ingest_and_process, load_models


def _snapshot(s):
    snap = {}
    for inc in s.scalars(select(Incident)):
        mem = incident_members(s, inc.id)
        snap[inc.id] = {
            "members": {s.get(Complaint, x.complaint_id).source_id for x in mem if x.membership == "member"},
            "pending": {s.get(Complaint, x.complaint_id).source_id for x in mem if x.membership == "pending_batch"},
            "novel": inc.novelty_flag}
    return snap


class Replayed:
    def __init__(self, session, models, synth):
        self.s, self.m, self.synth = session, models, synth
        self.after: dict[str, dict] = {}
        self.out: dict[str, dict] = {}
        self.seconds: list[float] = []
        self.builder = ProfileBuilder(session, models.index, models.tax)
        self.res = Resolvers(session)

    def run(self, tag):
        for r in replay_rows(self.synth, tag):
            t = time.perf_counter()
            out = ingest_and_process(self.s, r, self.m, self.builder, self.res, source_system="replay")
            self.seconds.append(time.perf_counter() - t)
            self.out[r["source_id"]] = out
            self.after[r["source_id"]] = _snapshot(self.s)

    def incident_of(self, source_id):
        for iid, d in _snapshot(self.s).items():
            if source_id in d["members"] | d["pending"]:
                return iid
        return None

    def cid(self, source_id):
        return self.s.scalars(select(Complaint).where(Complaint.source_id == source_id)).one().id


@pytest.fixture(scope="module")
def replayed(pipeline_base, tmp_path_factory):
    d = tmp_path_factory.mktemp("accept")
    shutil.copy(pipeline_base["db"], d / "a.db")
    eng = make_engine(f"sqlite:///{d / 'a.db'}")
    with Session(eng) as s:
        m = load_models(s, pipeline_base["models"])
        rp = Replayed(s, m, pipeline_base["synth"])
        rp.run("s1")
        rp.run("s2")
        yield rp
    eng.dispose()
