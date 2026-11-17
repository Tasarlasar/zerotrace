"""Complaint import (CSV/XLSX through a mapping profile) and single-row API ingest.

Guarantees (FR-001..008, NFR-019): raw text stored unmodified; read = loaded + updated +
unchanged + rejected; one transaction per chunk; rows are never dropped (rejects table with the
reason); missing fields stay NULL; idempotent on (source_system, source_id) with a diff and an
audit entry when a later file changes a field; unparseable dates are rejected, never defaulted.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace import audit
from zerotrace.errors import ValidationFailed
from zerotrace.ingestion import mapping as mp
from zerotrace.ingestion.dq import compute_dq
from zerotrace.ingestion.entity_resolution import EntityResolver
from zerotrace.ingestion.normalise import parse_datetime_profile
from zerotrace.models import (
    Batch,
    Complaint,
    ComplaintLabel,
    ImportJob,
    ImportReject,
    QualityTest,
)
from zerotrace.trace.batch_candidates import BatchResolver, candidate_links, record_reported_link

EARLIEST = datetime(1990, 1, 1)
UPDATABLE = ("received_at", "customer_id", "product_id", "reported_batch_text",
             "reported_serial_text", "channel", "severity_reported", "root_cause_text",
             "corrective_action_text", "action_effective")


@dataclass
class RowResult:
    status: str                       # loaded | updated | unchanged | rejected
    complaint_id: str | None = None
    reason: str | None = None
    diff: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class Resolvers:
    """Per-session lookups built once per import (products, customers, batches)."""

    def __init__(self, session: Session):
        self.product = EntityResolver(session, "product")
        self.customer = EntityResolver(session, "customer")
        self.batches = BatchResolver(session)
        self.batches_with_test = set(session.scalars(
            select(QualityTest.batch_id).where(QualityTest.kind == "test",
                                               QualityTest.batch_id.is_not(None))))
        self.existing: dict[tuple[str, str], str] = {}


def _clean(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _effective(v: str | None) -> bool | None:
    s = (v or "").strip().casefold()
    return True if s in ("yes", "y", "true", "1") else False if s in ("no", "n", "false", "0") else None


def ingest_row(session: Session, raw: dict, res: Resolvers, *, date_order: str, source_system: str,
               job_id: str | None, row_number: int | None, now: datetime | None = None,
               actor: str = "system") -> RowResult:
    """`raw` uses canonical field names with string values. Returns RowResult; never raises for
    bad data (bad rows are rejected with a reason)."""
    now = now or datetime.now()
    text = raw.get("description")
    if text is None or not str(text).strip():
        return RowResult("rejected", reason="empty description")
    received = parse_datetime_profile(raw.get("received_at"), date_order)
    if received is None:
        return RowResult("rejected", reason=f"unparseable received_at {raw.get('received_at')!r}")
    if received > now or received < EARLIEST:
        return RowResult("rejected", reason=f"received_at {received:%Y-%m-%d} outside the allowed range")
    pm = res.product.resolve(_clean(raw.get("product_ref")))
    if not pm.resolved:
        why = {"ambiguous": "ambiguous product reference", "fuzzy_proposed":
               "product reference needs data-admin confirmation"}.get(pm.method, "unresolved product reference")
        return RowResult("rejected", reason=f"{why} {raw.get('product_ref')!r}")
    cust_text = _clean(raw.get("customer_ref"))
    cm = res.customer.resolve(cust_text)
    notes = []
    if cust_text and not cm.resolved:
        notes.append(f"customer {cust_text!r} not resolved ({cm.method}); left NULL")
    src_id = _clean(raw.get("source_id")) or f"row-{row_number}-{hashlib.sha1(str(text).encode()).hexdigest()[:10]}"
    fields = {
        "received_at": received, "customer_id": cm.entity_id, "product_id": pm.entity_id,
        "reported_batch_text": _clean(raw.get("batch_text")),
        "reported_serial_text": _clean(raw.get("serial_text")),
        "channel": _clean(raw.get("channel")), "severity_reported": _clean(raw.get("severity_reported")),
        "root_cause_text": _clean(raw.get("root_cause")),
        "corrective_action_text": _clean(raw.get("corrective_action")),
        "action_effective": _effective(raw.get("action_effective")),
    }
    key = (source_system, src_id)
    cid = res.existing.get(key)
    if cid is None:
        cid = session.scalar(select(Complaint.id).where(
            Complaint.source_system == source_system, Complaint.source_id == src_id))
    if cid is not None:
        c = session.get(Complaint, cid)
        if c.raw_text != str(text):
            return RowResult("rejected", complaint_id=cid, reason=(
                "raw text differs from the stored text; original text is immutable"))
        # a blank in the new file never erases a stored value (missing data stays missing)
        diff = {k: {"old": getattr(c, k), "new": v} for k, v in fields.items()
                if k in UPDATABLE and v is not None and v != getattr(c, k)}
        if not diff:
            return RowResult("unchanged", cid, notes=notes)
        for k, d in diff.items():
            setattr(c, k, d["new"])
        audit.record(session, actor, "complaint.reimport_update", f"complaint:{cid}",
                     {k: str(d["old"]) for k, d in diff.items()},
                     {k: str(d["new"]) for k, d in diff.items()})
        _score(session, c, res)
        return RowResult("updated", cid, diff={k: [str(d["old"]), str(d["new"])] for k, d in diff.items()},
                         notes=notes)
    c = Complaint(source_system=source_system, source_id=src_id, import_job_id=job_id,
                  raw_text=str(text), received_at_raw=_clean(raw.get("received_at")),
                  customer_text_raw=cust_text, product_text_raw=_clean(raw.get("product_ref")),
                  source_row_number=row_number, **fields)
    session.add(c)
    session.flush()
    res.existing[key] = c.id
    legacy = _clean(raw.get("legacy_label"))
    if legacy:                       # historical category label, kept as training data only
        session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version="legacy", label=legacy,
                                   source="historical", confidence=None, is_primary=True))
    _link_reported(session, c, res)
    _score(session, c, res)
    return RowResult("loaded", c.id, notes=notes)


def _link_reported(session: Session, c: Complaint, res: Resolvers) -> str:
    state, bid, norm = res.batches.resolve(c.product_id, c.reported_batch_text)
    if state == "exact":
        record_reported_link(session, c, bid, norm)
    return state


def _score(session: Session, c: Complaint, res: Resolvers) -> None:
    """DQ per TRD 5.6, stored with its parts."""
    state, bid, _ = res.batches.resolve(c.product_id, c.reported_batch_text)
    has_cands = bool(candidate_links(session, c.id)) if c.id else False
    id_state = "confirmed" if state == "exact" else ("candidates" if has_cands else "none")
    score, parts = compute_dq(
        id_state=id_state, date_valid=True, product_resolved=c.product_id is not None,
        customer_resolved=c.customer_id is not None, text=c.raw_text,
        root_cause=bool(c.root_cause_text), corrective_action=bool(c.corrective_action_text),
        test_result=bool(bid and bid in res.batches_with_test), process_parameter=False)
    c.dq_score, c.dq_detail = score, parts


@dataclass
class ImportReport:
    job_id: str
    read: int = 0
    loaded: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: int = 0
    dq_mean: float | None = None
    batch_completeness: float | None = None
    seconds: float = 0.0

    @property
    def reconciles(self) -> bool:
        return self.read == self.loaded + self.updated + self.unchanged + self.rejected


def _iter_rows(path: Path):
    """Yield (row_number, dict of header -> value). Row 1 is the header, data starts at 2."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        headers = [str(h) if h is not None else "" for h in next(it)]
        yield 0, headers
        for n, row in enumerate(it, start=2):
            yield n, dict(zip(headers, row, strict=False))
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rd = csv.DictReader(f)
            yield 0, list(rd.fieldnames or [])
            for n, row in enumerate(rd, start=2):
                yield n, row


def import_complaints(session: Session, path: Path, profile: dict, *, actor: str = "system",
                      chunk: int = 2000, now: datetime | None = None) -> ImportReport:
    """Import one file. Each chunk commits on its own; a failing chunk rolls back, the job is
    marked failed and earlier chunks stay loaded. Required mapped columns missing from the file
    block the import before anything is written."""
    path = Path(path)
    rows = _iter_rows(path)
    _, headers = next(rows)
    return _import(session, rows, headers, profile, {"file": str(path)}, actor, chunk, now)
def import_complaints_sql(session: Session, url: str, query: str, profile: dict, *,
                          actor: str = "system", chunk: int = 2000,
                          now: datetime | None = None) -> ImportReport:
    """Import complaints from a SQL source (FR-001). The query is read-only and column aliases
    are mapped through the same profile as a CSV header. The password is never stored."""
    from zerotrace.ingestion.sql_source import open_rows
    headers, rows, shown = open_rows(url, query)
    return _import(session, rows, headers, profile, {"sql_url": shown, "query": query}, actor, chunk, now)
def _import(session: Session, rows, headers: list[str], profile: dict, source_params: dict,
            actor: str, chunk: int, now: datetime | None) -> ImportReport:
    import time
    t0 = time.time()
    profile = mp.validate_mapping(profile)
    mp.check_headers(profile, headers)
    unknown = [c for c in profile["columns"].values() if c and c not in headers]
    job = ImportJob(kind="complaints", source_system=profile["source_system"], status="running",
                    params={**source_params, "profile": profile})
    session.add(job)
    session.commit()
    rep = ImportReport(job.id)
    res = Resolvers(session)
    cols = profile["columns"]
    dq_sum = dq_n = with_batch = 0
    try:
        buf: list[tuple[int, dict]] = []
        for item in rows:
            buf.append(item)
            if len(buf) >= chunk:
                _run_chunk(session, buf, cols, profile, res, job, rep, actor, now)
                buf = []
        if buf:
            _run_chunk(session, buf, cols, profile, res, job, rep, actor, now)
    except Exception as exc:
        session.rollback()
        job = session.get(ImportJob, job.id)
        job.status, job.finished_at = "failed", datetime.now()
        job.counts = {"error": str(exc)[:300], "read": rep.read, "loaded": rep.loaded}
        audit.record(session, actor, "import.failed", f"import_job:{job.id}", None, job.counts)
        session.commit()
        raise
    for dq, batch_text in session.execute(select(Complaint.dq_score, Complaint.reported_batch_text)
                                          .where(Complaint.import_job_id == job.id)):
        if dq is not None:
            dq_sum += dq
            dq_n += 1
        with_batch += bool(batch_text)
    rep.dq_mean = round(dq_sum / dq_n, 4) if dq_n else None
    rep.batch_completeness = round(with_batch / dq_n, 4) if dq_n else None
    rep.seconds = round(time.time() - t0, 2)
    job = session.get(ImportJob, job.id)
    job.status, job.finished_at = ("done" if rep.reconciles else "failed"), datetime.now()
    job.counts = {"read": rep.read, "loaded": rep.loaded, "updated": rep.updated,
                  "unchanged": rep.unchanged, "rejected": rep.rejected, "dq_mean": rep.dq_mean,
                  "batch_completeness": rep.batch_completeness, "unmapped_columns_ignored": unknown}
    audit.record(session, actor, "import.complaints", f"import_job:{job.id}", None, job.counts)
    session.commit()
    return rep


def _run_chunk(session, buf, cols, profile, res, job, rep, actor, now) -> None:
    try:
        rejects = []
        for n, row in buf:
            raw = {canon: row.get(src) for canon, src in cols.items() if src}
            r = ingest_row(session, raw, res, date_order=profile["date_order"],
                           source_system=profile["source_system"], job_id=job.id, row_number=n,
                           now=now, actor=actor)
            rep.read += 1
            setattr(rep, r.status, getattr(rep, r.status) + 1)
            if r.status == "rejected":
                rejects.append(ImportReject(import_job_id=job.id, row_number=n, reason=r.reason,
                                            raw_row={k: (None if v is None else str(v)) for k, v in row.items()},
                                            source_system=profile["source_system"],
                                            source_id=_clean(raw.get("source_id"))))
        session.add_all(rejects)
        session.commit()
    except Exception:
        session.rollback()
        raise


def add_label(session: Session, c: Complaint, label: str, source: str, confidence: float | None,
              version: str, primary: bool = True) -> None:
    session.add(ComplaintLabel(complaint_id=c.id, taxonomy_version=version, label=label,
                               confidence=confidence, source=source, is_primary=primary))


def batch_count(session: Session) -> int:
    return len(session.scalars(select(Batch.id)).all())


def ingest_payload(session: Session, payload: dict, res: Resolvers, *, source_system: str = "api",
                   actor: str = "api") -> RowResult:
    """API-level ingest (FR-004). Same payload keys as the replay files; idempotent by source_id."""
    mapped = {"source_id": payload.get("source_id"), "received_at": payload.get("received_at"),
              "customer_ref": payload.get("customer_ref"), "product_ref": payload.get("product_ref"),
              "batch_text": payload.get("batch_text"), "serial_text": payload.get("serial_text"),
              "channel": payload.get("channel"), "severity_reported": payload.get("severity_reported"),
              "description": payload.get("text") or payload.get("description")}
    if not mapped["source_id"]:
        raise ValidationFailed("source_id is required for API ingest (idempotency key)")
    r = ingest_row(session, mapped, res, date_order="iso", source_system=source_system,
                   job_id=None, row_number=None, actor=actor)
    if r.status == "rejected" and r.complaint_id is None:
        session.add(ImportReject(row_number=None, reason=r.reason, raw_row=payload,
                                 source_system=source_system, source_id=str(payload["source_id"])))
    session.flush()
    return r
