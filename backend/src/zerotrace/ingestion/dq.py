"""Per-complaint data-quality score (TRD 5.6, FR-007).

DQ = 0.30*id_present + 0.20*date_valid + 0.15*product_resolved + 0.15*customer_resolved
     + 0.10*text_len_ok + 0.10*optional_fields_ratio
The score is displayed and feeds uncertainty. It is never used to exclude a complaint.
"""
from __future__ import annotations

WEIGHTS = {"id_present": 0.30, "date_valid": 0.20, "product_resolved": 0.15,
           "customer_resolved": 0.15, "text_len_ok": 0.10, "optional_fields_ratio": 0.10}


def text_len_ok(text: str | None) -> float:
    return 1.0 if text and len(text.split()) >= 5 else 0.0


def compute_dq(
    *, id_state: str, date_valid: bool, product_resolved: bool, customer_resolved: bool,
    text: str | None, root_cause: bool = False, corrective_action: bool = False,
    test_result: bool = False, process_parameter: bool = False,
) -> tuple[float, dict]:
    """id_state: 'confirmed' (1.0), 'candidates' (0.5) or 'none' (0.0). Returns (score, parts)."""
    id_present = {"confirmed": 1.0, "candidates": 0.5, "none": 0.0}[id_state]
    optional = [root_cause, corrective_action, test_result, process_parameter]
    parts = {
        "id_present": id_present, "date_valid": float(date_valid),
        "product_resolved": float(product_resolved), "customer_resolved": float(customer_resolved),
        "text_len_ok": text_len_ok(text), "optional_fields_ratio": sum(optional) / len(optional),
    }
    score = sum(WEIGHTS[k] * v for k, v in parts.items())
    return round(score, 6), parts
