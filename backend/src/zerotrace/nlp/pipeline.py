"""Per-complaint processing pipeline (TRD 6.2) and model lifecycle.

process_complaint order: embed -> novelty -> classify (after novelty so the Unclassified/Novel
label can be assigned) -> extract identifiers -> batch link / candidates -> data quality ->
correlate -> re-rank candidates against the incident (still unconfirmed) -> trace scope.
After correlation and scope: incident risk is stored (G3) and a blocked remedy is recommended
for incident members and for safety-flagged complaints (safety goes to a QM task).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from zerotrace import config
from zerotrace.correlation import novelty as nov
from zerotrace.correlation.incidents import Outcome, correlate_complaint
from zerotrace.correlation.scorer import ProfileBuilder, load_cfg
from zerotrace.ingestion.importer import Resolvers, _score, ingest_payload
from zerotrace.models import Complaint, ComplaintBatchLink, ComplaintLabel
from zerotrace.nlp import classifier as clf_mod
from zerotrace.nlp.embeddings import EmbeddingProvider, TfidfSvdProvider, build_provider
from zerotrace.nlp.extract_ids import extract_identifiers
from zerotrace.nlp.rules import keyword_hits, load_rules, safety_hits
from zerotrace.nlp.taxonomy import NOVEL, Taxonomy, load_taxonomy
from zerotrace.nlp.vector_index import VectorIndex
from zerotrace.trace import batch_candidates as bc
from zerotrace.trace.scope import build_scope


@dataclass
class Models:
    provider: EmbeddingProvider
    classifier: clf_mod.ComplaintClassifier
    novelty: nov.NoveltyModel
    index: VectorIndex
    tax: Taxonomy
    rules: dict
    cfg: dict


# ----------------------------------------------------------------- model lifecycle
def _history_rows(session: Session, tax: Taxonomy) -> list[dict]:
    legacy = {cid: lbl for cid, lbl in session.execute(
        select(ComplaintLabel.complaint_id, ComplaintLabel.label)
        .where(ComplaintLabel.source == "historical"))}
    rows = []
    for c in session.scalars(select(Complaint).order_by(Complaint.received_at)):
        cat = tax.map_legacy(legacy.get(c.id))
        if cat:
            rows.append({"id": c.id, "text": c.raw_text, "received_at": c.received_at, "label": cat})
    return rows


def embed_all(session: Session, provider: EmbeddingProvider, batch: int = 2000) -> int:
    ids = list(session.execute(select(Complaint.id, Complaint.raw_text).where(
        (Complaint.embedding_model_version.is_(None))
        | (Complaint.embedding_model_version != provider.version))))
    for i in range(0, len(ids), batch):
        part = ids[i:i + batch]
        vecs = provider.embed([t for _, t in part])
        for (cid, _), v in zip(part, vecs, strict=True):
            c = session.get(Complaint, cid)
            c.embedding, c.embedding_model_version = v.astype(np.float32).tobytes(), provider.version
        session.flush()
    return len(ids)


def build_models(session: Session, models_dir: Path | None = None, prefer: str | None = None,
                 save: bool = True, synth_dir: Path | None = None) -> tuple[Models, dict]:
    """Fit embeddings and the classifier on the historical corpus, embed it, calibrate novelty.
    Returns (models, classifier_report). Call before replaying new complaints."""
    tax, rules = load_taxonomy(), load_rules()
    cfg = load_cfg(session)
    corpus = [t for (t,) in session.execute(select(Complaint.raw_text))]
    if not corpus:
        raise ValueError("no historical complaints to fit models on")
    provider = build_provider(corpus, prefer)
    embed_all(session, provider)
    session.commit()
    index = VectorIndex.from_db(session, provider.dim, provider.version)
    novelty = nov.calibrate(index, cfg)
    rows = _history_rows(session, tax)
    truth = _truth_labels(synth_dir)
    for r in rows:
        r["true_label"] = truth.get(session.get(Complaint, r["id"]).source_id)
    classifier, report = clf_mod.train_from_rows(rows, tax)
    if save:
        d = Path(models_dir or config.DATA_DIR / "models")
        if isinstance(provider, TfidfSvdProvider):
            provider.save(d)
        classifier.save(d)
        (d / f"novelty_{provider.version}.json").write_text(json.dumps(novelty.to_dict(), indent=1))
    return Models(provider, classifier, novelty, index, tax, rules, cfg), report


def _truth_labels(synth_dir: Path | None = None) -> dict[str, str]:
    """Ground-truth categories exist only for synthetic data; used for evaluation, never training."""
    path = Path(synth_dir or config.SYNTH_DIR) / "ground_truth.json"
    try:
        return {k: v["true_category"] for k, v in json.loads(path.read_text())["complaints"].items()}
    except (OSError, KeyError, ValueError):
        return {}


def classify_all(session: Session, m: Models, batch: int = 2000) -> int:
    """Batch classification job for history (no correlation)."""
    todo = [c for c in session.scalars(select(Complaint).where(~Complaint.id.in_(
        select(ComplaintLabel.complaint_id).where(ComplaintLabel.source == "model"))))]
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        preds = m.classifier.predict([c.raw_text for c in part])
        for c, p in zip(part, preds, strict=True):
            apply_classification(session, c, p, m, novel=False)
        session.flush()
    return len(todo)


# ----------------------------------------------------------------- classification
def apply_classification(session: Session, c: Complaint, pred: clf_mod.Prediction, m: Models,
                         novel: bool) -> None:
    session.execute(delete(ComplaintLabel).where(
        ComplaintLabel.complaint_id == c.id, ComplaintLabel.source.in_(("model", "rule")),
        ComplaintLabel.reviewer.is_(None)))
    v = m.tax.version
    hits = keyword_hits(c.raw_text, m.rules)
    safety = safety_hits(c.raw_text, m.rules)
    c.safety_flag = bool(safety)
    reasons = []
    if novel:
        session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version=v, label=NOVEL, confidence=None,
                                   source="rule", is_primary=True))
        session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version=v, label=pred.primary,
                                   confidence=pred.confidence, source="model", is_primary=False))
        reasons.append("novel wording: far from all historical complaints")
    else:
        session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version=v, label=pred.primary,
                                   confidence=pred.confidence, source="model", is_primary=True))
        for lab, p in pred.secondary:
            session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version=v, label=lab,
                                       confidence=p, source="model", is_primary=False))
        if pred.confidence < m.tax.review_threshold:
            reasons.append(f"low confidence {pred.confidence:.2f} < {m.tax.review_threshold}")
        if hits and pred.primary not in hits and pred.confidence < 0.8:
            reasons.append(f"rules suggest {sorted(hits)} but model says {pred.primary}")
    if safety:
        reasons.append(f"possible safety keywords: {safety}")
    c.needs_review = bool(reasons)
    c.review_reason = "; ".join(reasons)[:256] or None


# ----------------------------------------------------------------- per complaint
def process_complaint(session: Session, complaint_id: str, m: Models, builder: ProfileBuilder | None = None,
                      res: Resolvers | None = None, actor: str = "system") -> dict:
    c = session.get(Complaint, complaint_id)
    res = res or Resolvers(session)
    builder = builder or ProfileBuilder(session, m.index, m.tax)
    vec = m.provider.embed([c.raw_text])[0]
    c.embedding, c.embedding_model_version = vec.tobytes(), m.provider.version
    nd = nov.assess(session, m.novelty, m.index, c, vec)
    m.index.add(c.id, c.received_at, vec)
    c.novelty_flag, c.novelty_detail = bool(nd["flag"]), nd
    apply_classification(session, c, m.classifier.predict([c.raw_text])[0], m, novel=c.novelty_flag)

    ids = extract_identifiers(c.raw_text)
    c.extracted_ids = ids or None
    state, bid, norm = res.batches.resolve(c.product_id, c.reported_batch_text)
    if state == "exact":
        bc.record_reported_link(session, c, bid, norm)
    gap_note = None
    if state != "exact":
        if state == "unresolved":
            gap_note = f"reported batch {c.reported_batch_text!r} did not match a batch of this product"
        cands = bc.rank_candidates(session, c, m.cfg)
        bc.store_candidates(session, c, cands)
        for x in ids.get("batch", []):                       # text extraction: unconfirmed proposal only
            xb = res.batches.map.get((c.product_id, x["normalised"]))
            if not xb:
                continue
            existing = session.scalars(select(ComplaintBatchLink).where(
                ComplaintBatchLink.complaint_id == c.id, ComplaintBatchLink.batch_id == xb)).first()
            if existing is not None:
                existing.evidence = {**(existing.evidence or {}), "text_mentions_batch": x["raw"]}
            else:
                session.add(ComplaintBatchLink(
                    complaint_id=c.id, batch_id=xb, status="candidate", method="text_extraction",
                    score=None, alternatives=[], evidence={"extracted": x, "confirmed": False,
                                                            "basis": [f"complaint:{c.id}"]}))
    session.flush()
    _score(session, c, res)
    c.status = "correlated"
    builder.invalidate(c.id)
    out = correlate_complaint(session, c, builder, m.cfg, actor)
    if out.incident_id and not bc.firm_batch_ids(session, c.id):
        from zerotrace.correlation.incidents import incident_members
        inc_batches: set[str] = set()
        for mem in incident_members(session, out.incident_id):
            if mem.membership == "member":
                inc_batches.update(bc.firm_batch_ids(session, mem.complaint_id))
        if inc_batches:
            cands = bc.rank_candidates(session, c, m.cfg, inc_batches)
            if cands:
                bc.store_candidates(session, c, cands)
                builder.invalidate(c.id)
                out = _rescore_pending(session, c, builder, m, out, actor)
    from zerotrace.correlation.recurrence import detect_recurrence
    recurrence = [{"incident_id": f.incident_id, "capa_id": f.capa_id, "score": f.score,
                   "summary": f.explanation["summary"]}
                  for f in detect_recurrence(session, c, builder, m.cfg, actor)]
    scope = None
    if out.incident_id:
        scope = build_scope(session, out.incident_id)
        from zerotrace.risk.scoring import store_incident_score
        store_incident_score(session, out.incident_id, actor)
    if out.incident_id or c.safety_flag:
        # recommend only: remedies are created blocked and safety complaints go to a QM at once.
        # The proposer is always `system`, so the person who entered the complaint can still approve (separation of duties).
        from zerotrace.resolution import remedies
        from zerotrace.resolution.policy import load_policy
        policy = load_policy(session)
        if out.incident_id:      # catches up earlier members; outreach (R-040) is proposed on request
            remedies.propose_for_incident(session, out.incident_id, policy, "system", proactive=False)
        if c.safety_flag:        # a safety complaint outside any incident is still escalated
            remedies.propose_for_complaint(session, c.id, policy, "system")
    return {"complaint_id": c.id, "source_id": c.source_id, "outcome": out, "novel": c.novelty_flag,
            "needs_review": c.needs_review, "review_reason": c.review_reason,
            "reported_batch_note": gap_note, "scope": scope, "recurrence": recurrence}


def _rescore_pending(session: Session, c: Complaint, builder: ProfileBuilder, m: Models, out: Outcome,
                     actor: str) -> Outcome:
    again = correlate_complaint(session, c, builder, m.cfg, actor)
    return again if again.action != "refreshed" else Outcome(
        c.id, out.action, out.incident_id, again.links, out.ambiguous_incidents)


def ingest_and_process(session: Session, payload: dict, m: Models, builder: ProfileBuilder | None = None,
                       res: Resolvers | None = None, source_system: str = "api", actor: str = "api") -> dict:
    """FR-004: create (idempotently) and process one complaint."""
    res = res or Resolvers(session)
    r = ingest_payload(session, payload, res, source_system=source_system, actor=actor)
    if r.status in ("rejected",):
        session.commit()
        return {"status": "rejected", "reason": r.reason}
    if r.status == "loaded":
        out = process_complaint(session, r.complaint_id, m, builder, res, actor)
        session.commit()
        return {"status": "loaded", "complaint_id": r.complaint_id, **out}
    session.commit()
    return {"status": r.status, "complaint_id": r.complaint_id}


def load_models(session: Session, models_dir: Path | None = None) -> Models:
    """Load the most recently saved artefacts. Raises if none exist (run `train-models`)."""
    d = Path(models_dir or config.DATA_DIR / "models")
    def latest(pattern: str) -> Path:
        files = sorted(d.glob(pattern), key=lambda p: p.stat().st_mtime)
        if not files:
            raise FileNotFoundError(f"no {pattern} in {d}; run `zerotrace-cli train-models` first")
        return files[-1]
    provider = TfidfSvdProvider.load(latest("embedding_*.joblib"))
    classifier = clf_mod.ComplaintClassifier.load(latest("classifier_*.joblib"))
    nm = nov.NoveltyModel(**json.loads((d / f"novelty_{provider.version}.json").read_text()))
    index = VectorIndex.from_db(session, provider.dim, provider.version)
    return Models(provider, classifier, nm, index, load_taxonomy(), load_rules(), load_cfg(session))


def confirm_batch(session: Session, m: Models, complaint_id: str, batch_id: str, actor: str,
                  actor_role: str, reason: str, builder: ProfileBuilder | None = None) -> dict:
    """Human confirmation of a candidate batch, followed by the audited re-evaluation of the
    complaint's incident membership and scope. The confirmation itself is `confirm_batch_link`."""
    from zerotrace.correlation.incidents import refresh_after_human_decision
    link = bc.confirm_batch_link(session, complaint_id, batch_id, actor, actor_role, reason)
    builder = builder or ProfileBuilder(session, m.index, m.tax)
    builder.invalidate(complaint_id)
    refresh_after_human_decision(session, complaint_id, builder, m.cfg, actor)
    from zerotrace.correlation.incidents import memberships
    scopes = [build_scope(session, mem.incident_id) for mem in memberships(session, complaint_id)]
    session.flush()
    return {"link": link, "scopes": scopes}
