"""Paths, environment and versioned YAML config loading."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from zerotrace.errors import ConfigInvalid

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("ZT_DATA_DIR", ROOT / "data"))
CONFIG_DIR = Path(os.environ.get("ZT_CONFIG_DIR", ROOT / "backend" / "config"))
SYNTH_DIR = DATA_DIR / "synthetic"
DB_URL = os.environ.get("ZT_DB_URL", f"sqlite:///{DATA_DIR / 'zerotrace.db'}")

CONFIG_NAMES = ("risk", "correlation", "policy", "taxonomy", "rules")
REQUIRED_KEYS = {
    "risk": ["weights", "severity_scale", "e_ref", "bands", "uncertainty_weights"],
    "correlation": ["weights", "incident_threshold", "watch_threshold", "half_life_days"],
    "policy": ["tiers", "rules", "service_levels"],
    "taxonomy": ["categories"],
    "rules": ["keyword_rules", "safety_keywords"],
}


def load_yaml(name: str, directory: Path | None = None) -> dict:
    """Parse and validate one config file. Raises ConfigInvalid; never returns partial data."""
    path = (directory or CONFIG_DIR) / f"{name}.yaml"
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigInvalid(f"cannot load {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigInvalid(f"{path.name} must be a mapping")
    missing = [k for k in REQUIRED_KEYS.get(name, []) if k not in data]
    if missing:
        raise ConfigInvalid(f"{path.name} missing keys: {missing}")
    return data


def register_config(
    session: Session, name: str, directory: Path | None = None,
    created_by: str = "system", reason: str = "load",
) -> dict:
    """Load a config file and record a new config_version row if its content changed.

    An invalid file raises and leaves the last valid version in place.
    """
    from zerotrace.models import ConfigVersion

    path = (directory or CONFIG_DIR) / f"{name}.yaml"
    data = load_yaml(name, directory)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    last = session.scalars(
        select(ConfigVersion).where(ConfigVersion.name == name)
        .order_by(ConfigVersion.version.desc())
    ).first()
    if last is None or last.content_hash != digest:
        session.add(
            ConfigVersion(
                name=name, version=(last.version + 1) if last else 1,
                content_hash=digest, content=data, created_by=created_by, reason=reason,
            )
        )
        session.flush()
    return data
