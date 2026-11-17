"""Mapping profiles: source column -> canonical complaint field (FR-002)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.errors import ValidationFailed
from zerotrace.ingestion.normalise import DATE_ORDERS
from zerotrace.models import MappingProfile

CANONICAL_FIELDS = (
    "source_id", "received_at", "customer_ref", "product_ref", "batch_text", "serial_text",
    "channel", "severity_reported", "description", "root_cause", "corrective_action",
    "action_effective", "legacy_label",
)
REQUIRED_FIELDS = ("received_at", "product_ref", "description")  # TRD 5.7


def validate_mapping(mapping: dict) -> dict:
    """Return a normalised profile or raise ValidationFailed naming every problem."""
    columns = mapping.get("columns")
    if not isinstance(columns, dict):
        raise ValidationFailed("mapping profile needs a 'columns' mapping")
    unknown = sorted(set(columns) - set(CANONICAL_FIELDS))
    if unknown:
        raise ValidationFailed(f"unknown canonical fields: {unknown}")
    missing = [f for f in REQUIRED_FIELDS if not columns.get(f)]
    if missing:
        raise ValidationFailed(f"required fields are not mapped: {missing}", {"missing": missing})
    order = mapping.get("date_order", "iso")
    if order not in DATE_ORDERS:
        raise ValidationFailed(f"date_order must be one of {DATE_ORDERS}")
    return {"columns": dict(columns), "date_order": order,
            "source_system": mapping.get("source_system", "csv")}


def save_profile(session: Session, name: str, mapping: dict) -> MappingProfile:
    clean = validate_mapping(mapping)
    prof = session.scalars(select(MappingProfile).where(MappingProfile.name == name)).first()
    if prof is None:
        prof = MappingProfile(name=name, mapping=clean)
        session.add(prof)
    else:
        prof.mapping = clean
    session.flush()
    return prof


def load_profile(session: Session, name: str) -> dict:
    prof = session.scalars(select(MappingProfile).where(MappingProfile.name == name)).first()
    if prof is None:
        raise ValidationFailed(f"mapping profile {name!r} not found")
    return prof.mapping


def check_headers(profile: dict, headers: list[str]) -> None:
    """Block the import if a mapped required column is absent from the file."""
    absent = [f for f in REQUIRED_FIELDS if profile["columns"][f] not in headers]
    if absent:
        raise ValidationFailed(
            f"required columns missing from file for fields {absent}", {"missing": absent})
