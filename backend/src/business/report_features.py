"""Turn raw caster usage rows into auditable daily reports.

The audit population is every ``kind=领用`` row.  Features are strictly causal:
they only use earlier days of the same SKU plus the same-day activity of the
other SKUs, which the shift leader can already see when the report is filed.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from statistics import median, pstdev

from .parts import PARTS

FEATURE_NAMES = [
    "used", "prev_used", "mean7", "median7", "max7", "ratio", "zscore",
    "delta", "spike", "other_ratio", "sku_index", "weekend", "days_since_prev",
    "round_pair",
]

SKU_INDEX = {sku: index for index, sku in enumerate(PARTS)}
WINDOW = 7


@dataclass(frozen=True)
class Report:
    sample_id: str
    sku: str
    day: date
    used: int
    features: tuple[float, ...]
    score: float = 0.0


def _parse_day(value, sample_id):
    try:
        day = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{sample_id} 的日期应采用 YYYY-MM-DD。") from exc
    if day.isoformat() != value:
        raise ValueError(f"{sample_id} 的日期应采用 YYYY-MM-DD。")
    return day


def _usage(rows):
    """Validate usage rows and keep them in a stable order."""
    usage = []
    series = defaultdict(dict)
    seen = set()
    for row in rows:
        if row.get("kind") != "领用":
            continue
        sample_id = row["sample_id"]
        if sample_id in seen:
            raise ValueError(f"日报记录号重复：{sample_id}")
        seen.add(sample_id)
        day = _parse_day(row["day"], sample_id)
        used = row.get("used")
        if used is None or int(used) != used:
            raise ValueError(f"{sample_id} 的领用行只能填写整数领用量。")
        sku = row["sku"]
        if sku not in PARTS:
            raise ValueError(f"未登记的脚轮料号 {sku}。")
        if day in series[sku]:
            raise ValueError(f"{sku} 的 {day} 重复记录领用。")
        series[sku][day] = int(used)
        usage.append((sample_id, sku, day, int(used)))
    if not usage:
        raise ValueError("没有可核查的领用日报。")
    usage.sort(key=lambda item: (item[2], item[0]))
    return usage, series


def _prior(values, day):
    return [
        values[day - timedelta(days=offset)]
        for offset in range(1, WINDOW + 1)
        if day - timedelta(days=offset) in values
    ]


def build_reports(rows):
    """Return ``{sample_id: Report}`` for every usage row in a dataset."""
    usage, series = _usage(rows)
    prior_cache = {}
    gap_cache = {}
    for sku, values in series.items():
        for day in values:
            prior_cache[(sku, day)] = _prior(values, day)
        last_nonzero = None
        for day in sorted(values):
            gap_cache[(sku, day)] = (day - last_nonzero).days - 1 if last_nonzero else 0
            if values[day] > 0:
                last_nonzero = day

    reports = {}
    for sample_id, sku, day, used in usage:
        prior = prior_cache[(sku, day)]
        mean7 = sum(prior) / len(prior) if prior else 0.0
        median7 = median(prior) if prior else 0.0
        max7 = max(prior) if prior else 0.0
        std7 = pstdev(prior) if len(prior) > 1 else 0.0
        prev_used = series[sku].get(day - timedelta(days=1), 0)
        ratio = used / (mean7 + 1)
        zscore = (used - mean7) / (std7 + 1e-6) if len(prior) > 1 else 0.0
        spike = 1.0 if used >= 3 and used >= 2 * max7 else 0.0
        gap = gap_cache[(sku, day)]

        other_used = other_mean = 0.0
        for other, values in series.items():
            if other == sku:
                continue
            other_used += values.get(day, 0)
            other_prior = prior_cache.get((other, day), [])
            other_mean += sum(other_prior) / len(other_prior) if other_prior else 0.0
        other_ratio = (other_used + 1) / (other_mean + 1)

        features = (
            float(used), float(prev_used), mean7, median7, max7, ratio, zscore,
            used - mean7, spike, other_ratio, float(SKU_INDEX[sku]),
            1.0 if day.weekday() >= 5 else 0.0, float(gap),
            1.0 if used >= 2 and used % 2 == 0 else 0.0,
        )
        reports[sample_id] = Report(sample_id, sku, day, used, features)
    return reports


def with_scores(reports, scores):
    """Attach model probabilities without mutating the frozen report objects."""
    return {
        sample_id: replace(report, score=float(scores.get(sample_id, 0.0)))
        for sample_id, report in reports.items()
    }
