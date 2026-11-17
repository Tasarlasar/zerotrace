from zerotrace.nlp.rules import keyword_hits, load_rules, safety_hits


def test_keyword_rules_and_safety_flag():
    rules = load_rules()
    assert "contamination" in keyword_hits("found metal shaving in the jar", rules)
    assert safety_hits("my child was sick after eating it", rules)
    assert safety_hits("they said injury occurred", rules)
    assert not safety_hits("label peeling off", rules)
