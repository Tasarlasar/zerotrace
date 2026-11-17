"""SQLAlchemy models for the TRD 5.1 entity model.

Canonical IDs are UUID strings. Domain tables carry provenance columns
(source_system, source_id, import_job_id, created_at, updated_at); source identifiers
are always kept. Missing data stays NULL (hard gate H5).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON, dict: JSON, list: JSON}


class Prov:
    """Common id + provenance columns."""

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_system: Mapped[str | None] = mapped_column(String(64))
    source_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    @declared_attr
    def import_job_id(cls) -> Mapped[str | None]:  # noqa: N805
        return mapped_column(ForeignKey("import_job.id"), nullable=True)


def fk(table: str, nullable: bool = False, index: bool = True) -> Mapped[Any]:
    return mapped_column(ForeignKey(f"{table}.id"), nullable=nullable, index=index)


# ---------------------------------------------------------------- ingestion plumbing
class ImportJob(Base):
    __tablename__ = "import_job"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(32))
    source_system: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="running")
    params: Mapped[dict | None] = mapped_column(JSON)
    counts: Mapped[dict | None] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class ImportReject(Prov, Base):
    __tablename__ = "import_reject"
    row_number: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    raw_row: Mapped[dict | None] = mapped_column(JSON)


class MappingProfile(Prov, Base):
    __tablename__ = "mapping_profile"
    name: Mapped[str] = mapped_column(String(128), unique=True)
    mapping: Mapped[dict] = mapped_column(JSON)


class ConfigVersion(Prov, Base):
    __tablename__ = "config_version"
    __table_args__ = (UniqueConstraint("name", "version"),)
    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text)


class SchemaVersion(Base):
    __tablename__ = "schema_version"
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str] = mapped_column(String(256))
    applied_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


# ---------------------------------------------------------------- reference data
class Customer(Prov, Base):
    __tablename__ = "customer"
    source_ref: Mapped[str | None] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(256))
    region: Mapped[str | None] = mapped_column(String(64))
    contact: Mapped[str | None] = mapped_column(String(256))  # restricted PII
    segment: Mapped[str | None] = mapped_column(String(64))


class Product(Prov, Base):
    __tablename__ = "product"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(256))
    family: Mapped[str | None] = mapped_column(String(64))
    variant: Mapped[str | None] = mapped_column(String(64))
    pack_type: Mapped[str | None] = mapped_column(String(64))
    spec_ref: Mapped[str | None] = mapped_column(String(64))
    unit_value: Mapped[float | None] = mapped_column(Float)
    carries_serials: Mapped[bool] = mapped_column(Boolean, default=False)


class Line(Prov, Base):
    __tablename__ = "line"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str | None] = mapped_column(String(128))


class Supplier(Prov, Base):
    __tablename__ = "supplier"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(256))


class SupplierChange(Prov, Base):
    """Supplier change-control record (kept separate from complaints; scenario 1)."""

    __tablename__ = "supplier_change"
    supplier_id: Mapped[str] = fk("supplier")
    material: Mapped[str | None] = mapped_column(String(128))
    notice_ref: Mapped[str | None] = mapped_column(String(64))
    effective_date: Mapped[datetime | None] = mapped_column(DateTime)
    description: Mapped[str | None] = mapped_column(Text)


class MaterialLot(Prov, Base):
    __tablename__ = "material_lot"
    __table_args__ = (UniqueConstraint("supplier_id", "lot_code"),)
    lot_code: Mapped[str] = mapped_column(String(64), index=True)
    supplier_id: Mapped[str] = fk("supplier")
    material: Mapped[str | None] = mapped_column(String(128))
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    change_notes: Mapped[str | None] = mapped_column(Text)


class ProductionRun(Prov, Base):
    __tablename__ = "production_run"
    run_ref: Mapped[str] = mapped_column(String(64), unique=True)
    line_id: Mapped[str] = fk("line")
    equipment: Mapped[str | None] = mapped_column(String(128))
    shift: Mapped[str | None] = mapped_column(String(16))
    start: Mapped[datetime | None] = mapped_column(DateTime)
    end: Mapped[datetime | None] = mapped_column(DateTime)


class RunMaterial(Prov, Base):
    __tablename__ = "run_material"
    __table_args__ = (UniqueConstraint("production_run_id", "material_lot_id"),)
    production_run_id: Mapped[str] = fk("production_run")
    material_lot_id: Mapped[str] = fk("material_lot")
    qty: Mapped[float | None] = mapped_column(Float)


class Batch(Prov, Base):
    __tablename__ = "batch"
    __table_args__ = (UniqueConstraint("product_id", "batch_code"),)
    batch_code: Mapped[str] = mapped_column(String(64), index=True)  # normalised
    raw_batch_code: Mapped[str | None] = mapped_column(String(64))
    product_id: Mapped[str] = fk("product")
    production_run_id: Mapped[str | None] = fk("production_run", nullable=True)
    produced_at: Mapped[datetime | None] = mapped_column(DateTime)
    qty_units: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="released")


class SerialRange(Prov, Base):
    __tablename__ = "serial_range"
    batch_id: Mapped[str] = fk("batch")
    prefix: Mapped[str | None] = mapped_column(String(16))
    serial_from: Mapped[int | None] = mapped_column(Integer)
    serial_to: Mapped[int | None] = mapped_column(Integer)
    serial_list_ref: Mapped[str | None] = mapped_column(String(128))


class Delivery(Prov, Base):
    __tablename__ = "delivery"
    delivery_ref: Mapped[str] = mapped_column(String(64), unique=True)
    customer_id: Mapped[str] = fk("customer")
    ship_date: Mapped[datetime] = mapped_column(DateTime, index=True)


class DeliveryLine(Prov, Base):
    __tablename__ = "delivery_line"
    delivery_id: Mapped[str] = fk("delivery")
    batch_id: Mapped[str] = fk("batch")
    qty: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[float | None] = mapped_column(Float)
    serial_from: Mapped[int | None] = mapped_column(Integer)
    serial_to: Mapped[int | None] = mapped_column(Integer)


class QualityTest(Prov, Base):
    """Quality tests and process parameters (kind distinguishes them)."""

    __tablename__ = "quality_test"
    kind: Mapped[str] = mapped_column(String(16))  # test | process_parameter
    batch_id: Mapped[str | None] = fk("batch", nullable=True)
    material_lot_id: Mapped[str | None] = fk("material_lot", nullable=True)
    production_run_id: Mapped[str | None] = fk("production_run", nullable=True)
    parameter: Mapped[str] = mapped_column(String(128))
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(32))
    spec_min: Mapped[float | None] = mapped_column(Float)
    spec_max: Mapped[float | None] = mapped_column(Float)
    tested_at: Mapped[datetime | None] = mapped_column(DateTime)
    context: Mapped[dict | None] = mapped_column(JSON)  # e.g. equipment, serial mapping


class ShipmentVolume(Prov, Base):
    """Units shipped per product per period (denominator for rates)."""

    __tablename__ = "shipment_volume"
    __table_args__ = (UniqueConstraint("product_id", "period"),)
    product_id: Mapped[str] = fk("product")
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    units: Mapped[int] = mapped_column(Integer)


# ---------------------------------------------------------------- complaints
class Complaint(Prov, Base):
    __tablename__ = "complaint"
    __table_args__ = (UniqueConstraint("source_system", "source_id"),)
    received_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    raw_text: Mapped[str] = mapped_column(Text)  # immutable (trigger)
    customer_id: Mapped[str | None] = fk("customer", nullable=True)
    product_id: Mapped[str | None] = fk("product", nullable=True)
    reported_batch_text: Mapped[str | None] = mapped_column(String(128))
    reported_serial_text: Mapped[str | None] = mapped_column(String(128))
    channel: Mapped[str | None] = mapped_column(String(32))
    severity_reported: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="new")
    safety_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    dq_score: Mapped[float | None] = mapped_column(Float)
    root_cause_text: Mapped[str | None] = mapped_column(Text)
    corrective_action_text: Mapped[str | None] = mapped_column(Text)
    action_effective: Mapped[bool | None] = mapped_column(Boolean)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model_version: Mapped[str | None] = mapped_column(String(64))
    # raw source values kept beside canonical ones (FR-006); NULL when the source had none
    received_at_raw: Mapped[str | None] = mapped_column(String(64))
    customer_text_raw: Mapped[str | None] = mapped_column(String(256))
    product_text_raw: Mapped[str | None] = mapped_column(String(256))
    source_row_number: Mapped[int | None] = mapped_column(Integer)
    # M3 outputs
    dq_detail: Mapped[dict | None] = mapped_column(JSON)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reason: Mapped[str | None] = mapped_column(String(256))
    novelty_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    novelty_detail: Mapped[dict | None] = mapped_column(JSON)
    extracted_ids: Mapped[dict | None] = mapped_column(JSON)  # unconfirmed text extractions
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime)  # SLA clock stop (FR-050)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))


class ComplaintBatchLink(Prov, Base):
    """Complaint-to-batch link. Gate H1/H4: confirmed needs a human decider; method,
    score and alternatives are always stored."""

    __tablename__ = "complaint_batch_link"
    __table_args__ = (
        UniqueConstraint("complaint_id", "batch_id"),
        CheckConstraint("status IN ('confirmed','candidate','rejected')", name="ck_link_status"),
        CheckConstraint(
            "status != 'confirmed' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_link_confirmed_needs_human",
        ),
    )
    complaint_id: Mapped[str] = fk("complaint")
    batch_id: Mapped[str] = fk("batch")
    status: Mapped[str] = mapped_column(String(16), default="candidate")
    method: Mapped[str] = mapped_column(String(64))
    score: Mapped[float | None] = mapped_column(Float)
    alternatives: Mapped[list | None] = mapped_column(JSON)
    evidence: Mapped[dict | None] = mapped_column(JSON)  # source record references
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class ComplaintLink(Prov, Base):
    """Pairwise complaint-to-complaint link with its itemised explanation (FR-021).
    Both ends are source complaint records, so every link is traceable. complaint_a < complaint_b."""

    __tablename__ = "complaint_link"
    __table_args__ = (
        UniqueConstraint("complaint_a_id", "complaint_b_id"),
        CheckConstraint("kind IN ('incident','watch')", name="ck_clink_kind"),
    )
    complaint_a_id: Mapped[str] = fk("complaint")
    complaint_b_id: Mapped[str] = fk("complaint")
    score: Mapped[float] = mapped_column(Float)
    kind: Mapped[str] = mapped_column(String(12))
    explanation: Mapped[dict] = mapped_column(JSON)
    config_version: Mapped[int | None] = mapped_column(Integer)


class EntityAlias(Prov, Base):
    """Reversible alias table for customer/product entity resolution (TRD 5.3).
    Only status 'auto' or 'confirmed' aliases resolve; 'proposed' needs a data admin."""

    __tablename__ = "entity_alias"
    __table_args__ = (
        CheckConstraint("status IN ('auto','proposed','confirmed','reversed')",
                        name="ck_alias_status"),
        CheckConstraint("entity_type IN ('customer','product')", name="ck_alias_type"),
    )
    entity_type: Mapped[str] = mapped_column(String(16))
    alias_text: Mapped[str] = mapped_column(String(256))
    alias_norm: Mapped[str] = mapped_column(String(256), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(12), default="proposed")
    method: Mapped[str] = mapped_column(String(32))
    score: Mapped[float | None] = mapped_column(Float)
    alternatives: Mapped[list | None] = mapped_column(JSON)
    decided_by: Mapped[str | None] = mapped_column(String(64))


class ComplaintLabel(Prov, Base):
    __tablename__ = "complaint_label"
    __table_args__ = (
        CheckConstraint("source IN ('rule','model','human','historical')", name="ck_label_source"),
    )
    complaint_id: Mapped[str] = fk("complaint")
    taxonomy_version: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(64), index=True)
    confidence: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    reviewer: Mapped[str | None] = mapped_column(String(64))


# ---------------------------------------------------------------- incidents
class Incident(Prov, Base):
    __tablename__ = "incident"
    title: Mapped[str] = mapped_column(String(256))
    status: Mapped[str] = mapped_column(String(24), default="candidate")
    risk_score: Mapped[float | None] = mapped_column(Float)
    uncertainty: Mapped[float | None] = mapped_column(Float)
    risk_config_version: Mapped[int | None] = mapped_column(Integer)
    risk_band: Mapped[str | None] = mapped_column(String(10))
    risk_detail: Mapped[dict | None] = mapped_column(JSON)   # factors, weights, override, U terms, gaps
    novelty_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    plan_version: Mapped[int] = mapped_column(Integer, default=0)   # optimistic concurrency (TRD 8.7)
    status_reason: Mapped[str | None] = mapped_column(Text)


class IncidentComplaint(Prov, Base):
    __tablename__ = "incident_complaint"
    __table_args__ = (UniqueConstraint("incident_id", "complaint_id"),)
    incident_id: Mapped[str] = fk("incident")
    complaint_id: Mapped[str] = fk("complaint")
    link_score: Mapped[float | None] = mapped_column(Float)
    explanation: Mapped[dict | None] = mapped_column(JSON)
    membership: Mapped[str] = mapped_column(String(24), default="member")  # member|watch|pending_batch
    added_by: Mapped[str | None] = mapped_column(String(64))


class IncidentExclusion(Prov, Base):
    """A human split/remove decision (FR-023): the pair must not be re-grouped unless the
    pair later shows evidence that was not in `signature` (a new evidence trigger)."""
    __tablename__ = "incident_exclusion"
    __table_args__ = (UniqueConstraint("complaint_a_id", "complaint_b_id"),)
    complaint_a_id: Mapped[str] = fk("complaint")
    complaint_b_id: Mapped[str] = fk("complaint")
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    action: Mapped[str] = mapped_column(String(16))          # split | remove
    reason: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(64))
    signature: Mapped[list] = mapped_column(JSON)            # evidence present at decision time
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class RecurrenceFlag(Prov, Base):
    """'Possible recurrence' against a closed incident (FR-027). A flag is a hypothesis for a
    human to review; it never reopens an incident or changes a status."""
    __tablename__ = "recurrence_flag"
    __table_args__ = (UniqueConstraint("complaint_id", "incident_id"),)
    complaint_id: Mapped[str] = fk("complaint")
    incident_id: Mapped[str] = fk("incident")
    capa_id: Mapped[str | None] = fk("capa", nullable=True)
    score: Mapped[float] = mapped_column(Float)
    explanation: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="possible")  # possible|confirmed|dismissed
    reviewed_by: Mapped[str | None] = mapped_column(String(64))


class UnresolvedLink(Prov, Base):
    """A related-file row whose foreign reference did not resolve (FR-003). The row is held
    with its full content and loaded when the referenced record arrives; it is never dropped."""
    __tablename__ = "unresolved_link"
    kind: Mapped[str] = mapped_column(String(24))            # batch | material_lot | quality_test ...
    row_number: Mapped[int | None] = mapped_column(Integer)
    missing_field: Mapped[str] = mapped_column(String(32))
    ref_value: Mapped[str | None] = mapped_column(String(128))
    raw_row: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="unresolved")  # unresolved|resolved
    resolved_entity_id: Mapped[str | None] = mapped_column(String(36))


class IncidentScope(Prov, Base):
    __tablename__ = "incident_scope"
    __table_args__ = (
        CheckConstraint(
            "impact_status IN ('confirmed','potential','unverified')", name="ck_scope_impact"
        ),
    )
    incident_id: Mapped[str] = fk("incident")
    entity_type: Mapped[str] = mapped_column(String(32))
    entity_id: Mapped[str] = mapped_column(String(36))
    impact_status: Mapped[str] = mapped_column(String(16))
    basis: Mapped[dict | None] = mapped_column(JSON)


class Hypothesis(Prov, Base):
    """Hypotheses are kept apart from verified findings (gate H3)."""

    __tablename__ = "hypothesis"
    __table_args__ = (
        CheckConstraint(
            "state IN ('proposed','investigating','supported','refuted','verified')",
            name="ck_hyp_state",
        ),
        CheckConstraint(
            "state != 'verified' OR (verified_by IS NOT NULL AND verified_at IS NOT NULL)",
            name="ck_hyp_verified_needs_qm",
        ),
    )
    incident_id: Mapped[str] = fk("incident")
    domain: Mapped[str | None] = mapped_column(String(32))
    statement: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), default="proposed")
    verified_by: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[str | None] = mapped_column(String(64))
    proposed_cause: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_rationale: Mapped[str | None] = mapped_column(Text)


class Evidence(Prov, Base):
    __tablename__ = "evidence"
    __table_args__ = (CheckConstraint("length(source_ref) > 0", name="ck_evidence_source_ref"),)
    source_ref: Mapped[str] = mapped_column(String(256))  # mandatory: no fabricated evidence
    description: Mapped[str | None] = mapped_column(Text)
    weight: Mapped[str] = mapped_column(String(8), default="low")
    added_by: Mapped[str | None] = mapped_column(String(64))
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    source_kind: Mapped[str] = mapped_column(String(32), default="other")
    observed_value: Mapped[str | None] = mapped_column(String(128))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    ref_resolved: Mapped[bool] = mapped_column(Boolean, default=False)  # source_ref found in this DB
    data: Mapped[dict | None] = mapped_column(JSON)


class EvidenceLink(Prov, Base):
    __tablename__ = "evidence_link"
    __table_args__ = (
        CheckConstraint("direction IN ('supports','contradicts')", name="ck_evlink_dir"),
    )
    hypothesis_id: Mapped[str] = fk("hypothesis")
    evidence_id: Mapped[str] = fk("evidence")
    direction: Mapped[str] = mapped_column(String(12))
    added_by: Mapped[str | None] = mapped_column(String(64))
    weight: Mapped[str] = mapped_column(String(8), default="low")
    note: Mapped[str | None] = mapped_column(Text)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)   # contradiction addressed
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[str | None] = mapped_column(String(64))


class CheckTemplate(Prov, Base):
    __tablename__ = "check_template"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    domain: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(256))
    applicability: Mapped[dict | None] = mapped_column(JSON)
    expected_result: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="approved")  # approved|proposed|retired|rejected
    owner_role: Mapped[str] = mapped_column(String(8), default="QI")
    evidence_required: Mapped[str | None] = mapped_column(Text)
    typical_minutes: Mapped[int | None] = mapped_column(Integer)
    effort: Mapped[float] = mapped_column(Float, default=0.5)        # low_effort score in [0, 1]
    source: Mapped[str] = mapped_column(String(128), default="standard")
    version: Mapped[int] = mapped_column(Integer, default=1)
    symptoms: Mapped[dict | None] = mapped_column(JSON)             # category -> relevance
    scope_entities: Mapped[list | None] = mapped_column(JSON)
    data_source: Mapped[str | None] = mapped_column(String(64))
    data_owner: Mapped[str | None] = mapped_column(String(64))
    why: Mapped[str | None] = mapped_column(Text)
    yield_prior: Mapped[float] = mapped_column(Float, default=0.3)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    found: Mapped[int] = mapped_column(Integer, default=0)
    broad_sweep: Mapped[bool] = mapped_column(Boolean, default=False)
    rule_error: Mapped[str | None] = mapped_column(Text)
    cause_key: Mapped[str | None] = mapped_column(String(128))


class CheckTask(Prov, Base):
    __tablename__ = "check_task"
    incident_id: Mapped[str] = fk("incident")
    template_id: Mapped[str | None] = fk("check_template", nullable=True)
    reason: Mapped[str | None] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(String(64))
    due: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")
    kind: Mapped[str] = mapped_column(String(16), default="check")   # check | data_request
    rank: Mapped[int | None] = mapped_column(Integer)
    priority: Mapped[float | None] = mapped_column(Float)
    rank_terms: Mapped[dict | None] = mapped_column(JSON)
    title: Mapped[str | None] = mapped_column(String(256))
    domain: Mapped[str | None] = mapped_column(String(32))
    owner_role: Mapped[str | None] = mapped_column(String(8))
    evidence_required: Mapped[str | None] = mapped_column(Text)
    plan_version: Mapped[int | None] = mapped_column(Integer)
    data_available: Mapped[bool] = mapped_column(Boolean, default=True)
    hypothesis_id: Mapped[str | None] = fk("hypothesis", nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16))          # finding | no_finding | not_available
    not_available_reason: Mapped[str | None] = mapped_column(Text)
    completed_by: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)


class Capa(Prov, Base):
    __tablename__ = "capa"
    incident_id: Mapped[str] = fk("incident")
    description: Mapped[str] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(String(64))
    due: Mapped[datetime | None] = mapped_column(DateTime)
    scope: Mapped[str | None] = mapped_column(Text)
    verification_method: Mapped[str | None] = mapped_column(Text)
    effectiveness_review_date: Mapped[datetime | None] = mapped_column(DateTime)
    outcome: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    rationale: Mapped[str | None] = mapped_column(Text)
    hypothesis_id: Mapped[str | None] = fk("hypothesis", nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64))
    verified_by: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    effectiveness: Mapped[str | None] = mapped_column(String(12))    # effective | ineffective
    effectiveness_numbers: Mapped[dict | None] = mapped_column(JSON)
    effectiveness_signed_by: Mapped[str | None] = mapped_column(String(64))


class Resolution(Prov, Base):
    __tablename__ = "resolution"
    complaint_id: Mapped[str | None] = fk("complaint", nullable=True)
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    customer_id: Mapped[str | None] = fk("customer", nullable=True)
    remedy_tier: Mapped[str] = mapped_column(String(2))
    option: Mapped[str | None] = mapped_column(String(64))
    rule_id: Mapped[str | None] = mapped_column(String(16))
    policy_version: Mapped[int | None] = mapped_column(Integer)
    inputs: Mapped[dict | None] = mapped_column(JSON)
    flags: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    proposed_by: Mapped[str | None] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(12), default="complaint")   # complaint | proactive
    qty: Mapped[int | None] = mapped_column(Integer)
    value: Mapped[float | None] = mapped_column(Float)
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    waived_by: Mapped[str | None] = mapped_column(String(64))
    waive_reason: Mapped[str | None] = mapped_column(Text)
    customer_response: Mapped[str | None] = mapped_column(Text)
    needs_contact: Mapped[bool] = mapped_column(Boolean, default=False)


class Approval(Prov, Base):
    """Human approval for money, quarantine and safety actions (gate H2)."""

    __tablename__ = "approval"
    __table_args__ = (CheckConstraint("decision IN ('approved','rejected')", name="ck_appr_dec"),)
    resolution_id: Mapped[str | None] = fk("resolution", nullable=True)
    subject_type: Mapped[str] = mapped_column(String(32), default="resolution")
    subject_id: Mapped[str | None] = mapped_column(String(36))
    approver: Mapped[str] = mapped_column(String(64))
    role: Mapped[str | None] = mapped_column(String(8))
    decision: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Draft(Prov, Base):
    __tablename__ = "draft"
    resolution_id: Mapped[str | None] = fk("resolution", nullable=True)
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|approved|sent|send_failed
    generator: Mapped[str] = mapped_column(String(32), default="template")
    complaint_id: Mapped[str | None] = fk("complaint", nullable=True)
    customer_id: Mapped[str | None] = fk("customer", nullable=True)
    subject: Mapped[str | None] = mapped_column(String(256))
    facts: Mapped[dict | None] = mapped_column(JSON)
    template_body: Mapped[str | None] = mapped_column(Text)   # deterministic text before any LLM wording
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    sent_by: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    send_attempts: Mapped[int] = mapped_column(Integer, default=0)
    send_error: Mapped[str | None] = mapped_column(Text)


class Alert(Prov, Base):
    __tablename__ = "alert"
    kind: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16), default="info")
    message: Mapped[str] = mapped_column(Text)
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    complaint_id: Mapped[str | None] = fk("complaint", nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))
    target_role: Mapped[str | None] = mapped_column(String(8))
    dedupe_key: Mapped[str | None] = mapped_column(String(128), unique=True)


class ApprovalTask(Prov, Base):
    """Something awaiting a human decision: containment, safety review, library proposal,
    manual review. Creating one never changes anything outside ZeroTrace (gate H2)."""
    __tablename__ = "approval_task"
    __table_args__ = (CheckConstraint(
        "status IN ('pending','approved','rejected','acknowledged')", name="ck_apptask_status"),)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    incident_id: Mapped[str | None] = fk("incident", nullable=True)
    complaint_id: Mapped[str | None] = fk("complaint", nullable=True)
    resolution_id: Mapped[str | None] = fk("resolution", nullable=True)
    assigned_role: Mapped[str] = mapped_column(String(8), default="QM")
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime)
    summary: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict | None] = mapped_column(JSON)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_reason: Mapped[str | None] = mapped_column(Text)


class Checklist(Prov, Base):
    __tablename__ = "checklist"
    line_id: Mapped[str | None] = fk("line", nullable=True)
    period: Mapped[str | None] = mapped_column(String(7))
    status: Mapped[str] = mapped_column(String(16), default="draft")
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    generated_by: Mapped[str | None] = mapped_column(String(64))


class ChecklistItem(Prov, Base):
    __tablename__ = "checklist_item"
    checklist_id: Mapped[str] = fk("checklist")
    text: Mapped[str] = mapped_column(Text)
    citing_incident_id: Mapped[str | None] = fk("incident", nullable=True)
    done_by: Mapped[str | None] = mapped_column(String(64))
    rank: Mapped[int] = mapped_column(Integer, default=0)
    basis: Mapped[str] = mapped_column(String(16), default="verified")   # verified | chronic
    check_code: Mapped[str | None] = mapped_column(String(32))
    ranking: Mapped[dict | None] = mapped_column(JSON)    # visible inputs of the order
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    done_note: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------- users and audit
class User(Prov, Base):
    __tablename__ = "user"
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(8))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SessionToken(Base):
    __tablename__ = "session"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("user.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AuditEvent(Base):
    __tablename__ = "audit_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(128))
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))

