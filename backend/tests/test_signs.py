"""Unit tests for the pinned-model sign experiment logic."""
import pytest

from src.domain import algorithm, signs
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows


def _pinned_from_fit():
    result = algorithm.evaluate(sample_rows(), Parameters())
    return signs.pin_model({"diagnostics": result["diagnostics"]}), result


def test_pin_model_requires_two_labelled_components():
    with pytest.raises(ValueError):
        signs.pin_model({"diagnostics": {"components": [{"label": "slow"}], "review_tail": 0.12}})


def test_classify_reproduces_review_flags_of_the_approved_model():
    model, result = _pinned_from_fit()
    for row, record in zip(sample_rows(), result["records"]):
        verdict = signs.classify(model, row["dwell_seconds"])
        assert verdict["long_dwell"] == record["review"]
        assert verdict["slow_component_share"] == pytest.approx(record["slow_component_share"], abs=2e-6)
        assert verdict["survival_probability"] == pytest.approx(record["survival_probability"], abs=2e-6)


def test_allocation_probability_starts_balanced():
    assert signs.allocation_probability([]) == 0.5


def test_allocation_probability_rewards_the_better_sign():
    new_better = [("new", False)] * 12 + [("old", True)] * 12
    old_better = [("new", True)] * 12 + [("old", False)] * 12
    assert signs.allocation_probability(new_better) > 0.5
    assert signs.allocation_probability(old_better) < 0.5


def test_allocation_probability_keeps_both_signs_drawable():
    hopeless = [("new", True)] * 200 + [("old", False)] * 200
    certain = [("new", False)] * 200 + [("old", True)] * 200
    assert signs.allocation_probability(hopeless) == signs.PROBABILITY_FLOOR
    assert signs.allocation_probability(certain) == 1 - signs.PROBABILITY_FLOOR


def test_effect_weights_rates_by_draw_probability():
    sessions = [
        {"assigned_sign": "new", "propensity": 0.5, "eligible": True, "actual_sign": None, "long_dwell": True},
        {"assigned_sign": "new", "propensity": 0.25, "eligible": True, "actual_sign": None, "long_dwell": False},
        {"assigned_sign": "old", "propensity": 0.5, "eligible": True, "actual_sign": None, "long_dwell": True},
        {"assigned_sign": "old", "propensity": 0.75, "eligible": True, "actual_sign": None, "long_dwell": False},
        {"assigned_sign": "old", "propensity": 1.0, "eligible": False, "actual_sign": None, "long_dwell": True},
        {"assigned_sign": "new", "propensity": 0.5, "eligible": True, "actual_sign": None, "long_dwell": None},
    ]
    report = signs.effect(sessions)
    assert report["eligible_sessions"] == 5
    assert report["pending_outcomes"] == 1
    assert report["excluded_sessions"] == 1
    assert report["signs"]["new"]["adjusted_long_dwell_rate"] == pytest.approx(1 / 3, abs=1e-6)
    assert report["signs"]["old"]["adjusted_long_dwell_rate"] == pytest.approx(0.6, abs=1e-6)
    assert report["adjusted_long_dwell_reduction"] == pytest.approx(0.6 - 1 / 3, abs=1e-6)
    assert report["unadjusted_long_dwell_reduction"] == 0.0


def test_effect_counts_swaps_but_keeps_the_original_draw():
    sessions = [
        {"assigned_sign": "new", "propensity": 0.5, "eligible": True, "actual_sign": "old", "long_dwell": True},
        {"assigned_sign": "old", "propensity": 0.5, "eligible": True, "actual_sign": None, "long_dwell": False},
    ]
    report = signs.effect(sessions)
    assert report["swapped_sessions"] == 1
    assert report["signs"]["new"]["long_dwells"] == 1
    assert report["adjusted_long_dwell_reduction"] == -1.0
