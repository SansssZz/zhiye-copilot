"""Exercise the V29 scorer without loading a model or scoring held-out content."""

import json

import pytest

from evaluations.eval_intent_v2 import CASES, score, validate


def dataset():
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]


def test_intent_splits():
    rows = dataset()
    validate(rows)
    rows[-1]["group"] = rows[0]["group"]
    with pytest.raises(ValueError, match="crossed"):
        validate(rows)


def test_intent_normalized_duplicates():
    rows = dataset()
    rows[-1]["query"] = rows[0]["query"] + "！"
    with pytest.raises(ValueError, match="duplicate"):
        validate(rows)


def test_intent_macro_f1_includes_false_positives():
    actual = score(
        [
            {"expected": "repair", "predicted": "repair"},
            {"expected": "repair", "predicted": "other"},
            {"expected": "other", "predicted": "other"},
            {"expected": "balance", "predicted": "policy"},
        ],
        "predicted",
    )
    assert actual["correct"] == 2 and actual["accuracy"] == 0.5
    assert actual["macro_f1"] == 0.3333
    assert len(actual["confusion"]) == 2
