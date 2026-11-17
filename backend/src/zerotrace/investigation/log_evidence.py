"""Attach a process-log window as evidence (FR-034, AT-S2-02).

A person asks ZeroTrace to read the out-of-specification readings of one logged parameter for one
run. The readings must carry the unit counter (`serial_at`) the line recorded. The serial span of
those readings is stored on a source-referenced evidence item. Nothing is guessed: no counter in
the log means no widening.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.errors import ValidationFailed
from zerotrace.investigation.hypotheses import add_evidence
from zerotrace.models import Evidence, ProductionRun, QualityTest
from zerotrace.trace.scope import build_scope


def attach_log_window(session: Session, incident_id: str, run_ref: str, parameter: str,
                      actor: str, role: str) -> Evidence:
    run = session.scalars(select(ProductionRun).where(ProductionRun.run_ref == run_ref)).first()
    if run is None:
        raise ValidationFailed(f"unknown run {run_ref}")
    rows = list(session.scalars(select(QualityTest).where(
        QualityTest.production_run_id == run.id, QualityTest.parameter == parameter,
        QualityTest.kind == "process_parameter").order_by(QualityTest.tested_at)))
    bad = [r for r in rows if r.value is not None and (
        (r.spec_min is not None and r.value < r.spec_min) or (r.spec_max is not None and r.value > r.spec_max))]
    if not bad:
        raise ValidationFailed("no out-of-specification readings for that parameter in this run")
    counters = [(r.context or {}).get("serial_at") for r in bad]
    if any(c is None for c in counters):
        raise ValidationFailed("the log has no unit counter for these readings, so they cannot be "
                               "mapped to serial numbers")
    data = {"run_id": run.id, "run_ref": run_ref, "parameter": parameter,
            "serial_from": min(counters), "serial_to": max(counters), "readings": len(bad),
            "window_from": bad[0].tested_at.isoformat(), "window_to": bad[-1].tested_at.isoformat(),
            "first_test_id": bad[0].id, "last_test_id": bad[-1].id}
    ev = add_evidence(
        session, incident_id, f"quality_test:{bad[0].id}",
        f"{len(bad)} readings of {parameter} outside specification on run {run_ref}, "
        f"{data['window_from']} to {data['window_to']}, serials {data['serial_from']} to {data['serial_to']}",
        "medium", "process_log", actor, role, observed_value=f"min {min(r.value for r in bad)}",
        observed_at=bad[0].tested_at, data=data)
    build_scope(session, incident_id)
    return ev
