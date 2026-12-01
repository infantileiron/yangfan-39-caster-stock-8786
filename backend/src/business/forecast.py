from math import ceil
from statistics import mean

ALPHA = 0.20


def croston_sba(daily):
    previous = None
    average_gap = average_size = 0.0
    for step, used in enumerate(daily):
        if used == 0:
            continue
        if previous is None:
            average_size, average_gap = used, step + 1
        else:
            average_size += ALPHA * (used - average_size)
            average_gap += ALPHA * (step - previous - average_gap)
        previous = step
    return (1 - ALPHA / 2) * average_size / average_gap if previous is not None else 0.0


def backtest(daily, lead_days):
    block = min(lead_days, 7)
    future_actuals = []
    errors = []
    baseline_errors = []
    for origin in range(len(daily) - 3 * block, len(daily), block):
        planned = croston_sba(daily[:origin]) * block
        reference = mean(daily[max(0, origin - 28):origin]) * block
        actual = sum(daily[origin:origin + block])
        future_actuals.append(actual)
        errors.append(abs(planned - actual))
        baseline_errors.append(abs(reference - actual))
    return {
        "blocks": len(errors), "block_days": block, "actual_totals": future_actuals,
        "sba_mae": round(mean(errors), 4), "moving_mean_mae": round(mean(baseline_errors), 4),
    }


def order_target(daily, part, review_days):
    rate = croston_sba(daily)
    reserve = part.reserve
    coverage_days = part.lead_days + review_days
    demand = ceil(rate * coverage_days + reserve)
    return rate, demand
