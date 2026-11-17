import pytest

from zerotrace.expr import RuleError, evaluate, facts_used

F = {"a": 3, "tags": ["x", "y"], "flag": True, "name": "z"}


def test_leaf_operators_and_combinators():
    assert evaluate({"fact": "flag"}, F)
    assert evaluate({"fact": "a", "op": "ge", "value": 3}, F)
    assert not evaluate({"fact": "a", "op": "gt", "value": 3}, F)
    assert evaluate({"fact": "tags", "op": "contains", "value": "x"}, F)
    assert evaluate({"fact": "name", "op": "in", "value": ["z", "q"]}, F)
    assert evaluate({"all": [{"fact": "flag"}, {"not": {"fact": "a", "op": "eq", "value": 4}}]}, F)
    assert evaluate({"any": [{"fact": "a", "op": "lt", "value": 1}, {"fact": "flag"}]}, F)
    assert evaluate(None, F) and evaluate({}, F)


def test_unknown_fact_operator_or_shape_raises_rule_error_and_nothing_executes():
    for bad in ({"fact": "nope"}, {"fact": "a", "op": "weird"}, {"zzz": 1}, "__import__('os')",
                {"all": "x"}):
        with pytest.raises(RuleError):
            evaluate(bad, F)


def test_none_fact_compares_false_not_error():
    assert not evaluate({"fact": "v", "op": "gt", "value": 1}, {"v": None})


def test_facts_used():
    assert facts_used({"all": [{"fact": "a"}, {"not": {"fact": "b"}}]}) == {"a", "b"}
