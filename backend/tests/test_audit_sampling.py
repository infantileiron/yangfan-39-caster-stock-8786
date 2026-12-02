from src.business.audit_sampling import (
    MIN_RANDOM_CHECKED, draw_sample, estimate_missed, heuristic_score, shift_seed,
    train_model,
)
from src.business.report_features import FEATURE_NAMES, Report, build_reports, with_scores


def report(index, used=4, features=None):
    return Report(
        sample_id=f"S{index:03}", sku="QF-75B", day=__import__("datetime").date(2026, 11, 1),
        used=used, features=features or (float(used), 0.0, 1.0, 1.0, 2.0, 1.0, 0.0, 3.0, 0.0, 1.0, 0.0, 0.0, 2.0, 0.0),
    )


def test_draw_is_capped_and_keeps_random_arm():
    reports = {f"S{index:03}": report(index) for index in range(40)}
    drawn = draw_sample(reports, list(reports), 12, shift_seed("d", "k"))
    assert len(drawn["samples"]) == 12
    assert drawn["random_n"] == 6
    assert drawn["risk_n"] + drawn["random_n"] == len(drawn["samples"])
    assert len({item["sample_id"] for item in drawn["samples"]}) == 12
    assert len(drawn["pool"]) == 28
    assert {item["reason"] for item in drawn["samples"]} == {"risk", "random"}


def test_random_arm_is_a_simple_random_sample_of_the_whole_pool():
    # Even the highest-ranked row must sometimes land in the random arm; the
    # random arm is not conditioned on the risk ranking.
    reports = {f"S{index:03}": report(index, used=1) for index in range(50)}
    reports["S049"] = report(49, used=12, features=(
        12.0, 0.0, 1.0, 1.0, 2.0, 6.0, 4.0, 11.0, 1.0, 1.0, 0.0, 0.0, 2.0, 1.0,
    ))
    hits = 0
    for key in range(300):
        drawn = draw_sample(reports, list(reports), 12, key)
        assert sum(item["reason"] == "random" for item in drawn["samples"]) == 6
        if any(item["sample_id"] == "S049" and item["reason"] == "random" for item in drawn["samples"]):
            hits += 1
    # 6/50 = 12% per draw; 300 draws should land near 36, never near zero.
    assert 12 <= hits <= 70


def test_random_arm_is_reproducible():
    reports = {f"S{index:03}": report(index, used=index % 5) for index in range(30)}
    first = draw_sample(reports, list(reports), 12, shift_seed("d", "2026-12-02"))
    second = draw_sample(reports, list(reports), 12, shift_seed("d", "2026-12-02"))
    assert first == second


def test_draw_never_touches_ineligible_ids():
    reports = {f"S{index:03}": report(index) for index in range(20)}
    eligible = [f"S{index:03}" for index in range(10)]
    drawn = draw_sample(reports, eligible, 8, 7)
    assert {item["sample_id"] for item in drawn["samples"]} <= set(eligible)
    assert set(drawn["pool"]) <= set(eligible)


def test_small_pool_uses_random_only_so_estimate_stays_valid():
    reports = {f"S{index:03}": report(index) for index in range(4)}
    drawn = draw_sample(reports, list(reports), 4, 1)
    assert drawn["risk_n"] == 0
    assert drawn["random_n"] == 4


def test_estimate_reports_insufficient_below_threshold():
    estimate = estimate_missed(pool_size=100, dispatched=12, random_checked=MIN_RANDOM_CHECKED - 1,
                               random_flagged=2, pending=0)
    assert estimate["status"] == "insufficient"
    assert estimate["estimated_missed"] is None
    assert "无法" in estimate["reason"]


def test_estimate_extrapolates_only_unchecked_population():
    estimate = estimate_missed(pool_size=100, dispatched=12, random_checked=6, random_flagged=3, pending=2)
    assert estimate["status"] == "ok"
    assert estimate["unchecked_reports"] == 88
    assert estimate["pending_verdicts"] == 2
    assert estimate["estimated_missed"] == 44.0
    low, high = estimate["estimated_missed_interval"]
    assert low <= estimate["estimated_missed"] <= high


def test_estimate_bounds_stay_inside_population():
    estimate = estimate_missed(pool_size=50, dispatched=12, random_checked=6, random_flagged=6, pending=0)
    low, high = estimate["estimated_missed_interval"]
    assert 0 <= low <= high <= 38


def test_training_needs_both_classes():
    rows = [(report(index).features, 0) for index in range(20)]
    assert train_model(rows) is None
    rows[0] = (rows[0][0], 1)
    rows[1] = (rows[1][0], 1)
    model = train_model(rows)
    assert model is not None
    assert model["positives"] == 2


def test_feature_builder_is_causal_and_handles_missing_days():
    rows = [
        {"sample_id": "a", "sku": "QF-75B", "kind": "领用", "day": "2026-11-01", "used": 2},
        {"sample_id": "b", "sku": "QF-75B", "kind": "领用", "day": "2026-11-03", "used": 9},
        {"sample_id": "x", "sku": "QF-75R", "kind": "领用", "day": "2026-11-02", "used": 1},
    ]
    reports = build_reports(rows)
    later = reports["b"]
    values = dict(zip(FEATURE_NAMES, later.features))
    assert values["prev_used"] == 0.0
    assert values["days_since_prev"] == 1.0
    assert values["mean7"] == 2.0
    assert reports["a"].features[5] == 2.0
    # "days_since_prev" counts zero-usage days chased back to the last nonzero one.
    rows.append({"sample_id": "c", "sku": "QF-75B", "kind": "领用", "day": "2026-11-04", "used": 1})
    assert dict(zip(FEATURE_NAMES, build_reports(rows)["c"].features))["days_since_prev"] == 0.0


def test_heuristic_prefers_fresh_spike():
    quiet = report(1, used=1, features=(1.0, 0.0, 1.0, 1.0, 2.0, 0.5, -0.2, 0.0, 0.0, 1.0, 0.0, 0.0, 2.0, 0.0))
    spike = report(2, used=12, features=(12.0, 0.0, 1.0, 1.0, 2.0, 6.0, 4.0, 11.0, 1.0, 1.0, 0.0, 0.0, 2.0, 1.0))
    assert heuristic_score(spike) > heuristic_score(quiet)


def test_scores_do_not_mutate_reports():
    reports = {"S1": report(1)}
    scored = with_scores(reports, {"S1": 0.9})
    assert reports["S1"].score == 0.0
    assert scored["S1"].score == 0.9
