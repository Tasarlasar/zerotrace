import pytest

from zerotrace.ingestion.dq import compute_dq

FULL = dict(date_valid=True, product_resolved=True, customer_resolved=True,
            text="this has well over five words in it")


def test_formula_with_fixed_inputs():
    # 0.30*0.5 + 0.20 + 0.15 + 0.15 + 0.10 + 0.10*0.5 (2 of 4 optional fields present)
    score, parts = compute_dq(id_state="candidates", root_cause=True, corrective_action=True, **FULL)
    assert score == pytest.approx(0.30 * 0.5 + 0.20 + 0.15 + 0.15 + 0.10 + 0.10 * 0.5)
    assert parts["optional_fields_ratio"] == 0.5


def test_perfect_and_empty_records():
    top, _ = compute_dq(id_state="confirmed", root_cause=True, corrective_action=True,
                        test_result=True, process_parameter=True, **FULL)
    assert top == pytest.approx(1.0)
    low, _ = compute_dq(id_state="none", date_valid=False, product_resolved=False,
                        customer_resolved=False, text="short")
    assert low == 0.0


def test_record_without_batch_scores_lower_than_with_batch():
    with_b, _ = compute_dq(id_state="confirmed", **FULL)
    cand, _ = compute_dq(id_state="candidates", **FULL)
    none, _ = compute_dq(id_state="none", **FULL)
    assert with_b > cand > none
    assert with_b - none == pytest.approx(0.30)


def test_text_len_threshold_is_five_words():
    _, p4 = compute_dq(id_state="none", **{**FULL, "text": "one two three four"})
    _, p5 = compute_dq(id_state="none", **{**FULL, "text": "one two three four five"})
    assert p4["text_len_ok"] == 0.0 and p5["text_len_ok"] == 1.0
