"""Risk sampling and under-report estimation for caster daily reports.

Only the random arm of a shift is used to estimate the error rate; the risk arm
is deliberately biased and must never feed the prevalence estimate.

One shift = one frozen sample (≤ ``MAX_SAMPLES``) plus one frozen never-picked
pool.  Re-running the shift with the same key and dataset returns the stored
sample unchanged; verdicts that arrive for an earlier shift are folded into the
next training run instead of triggering a redraw.
"""
from __future__ import annotations

import hashlib
import random
from math import sqrt

from .report_features import FEATURE_NAMES

MAX_SAMPLES = 12
MIN_RANDOM_CHECKED = 5
RISK_SHARE = 0.5
Z_95 = 1.96
MIN_TRAIN_ROWS = 8
MIN_CLASS_ROWS = 2


def shift_seed(dataset_id, shift_key):
    payload = f"{dataset_id}:{shift_key}".encode()
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big") & (2**63 - 1)


def heuristic_score(report):
    """Ranking used until the verified history can support a trained model."""
    values = dict(zip(FEATURE_NAMES, report.features))
    ratio = min(values["ratio"], 6.0) / 6.0
    jump = 1.0 if values["spike"] else 0.0
    zscore = min(abs(values["zscore"]), 4.0) / 4.0
    paired = values["round_pair"]
    return round(0.45 * ratio + 0.30 * jump + 0.15 * zscore + 0.10 * paired, 6)


def train_model(rows):
    """Fit a logistic risk model from ``(features, incorrect)`` pairs.

    Returns ``None`` when the verified history has too few rows or lacks both
    classes; callers then fall back to :func:`heuristic_score`.
    """
    labelled = [
        (list(features), int(bool(flag)))
        for features, flag in rows if features is not None
    ]
    positives = sum(flag for _, flag in labelled)
    negatives = len(labelled) - positives
    if len(labelled) < MIN_TRAIN_ROWS or positives < MIN_CLASS_ROWS or negatives < MIN_CLASS_ROWS:
        return None

    import numpy as np
    from sklearn.linear_model import LogisticRegression

    matrix = np.asarray([features for features, _ in labelled], dtype=float)
    labels = np.asarray([flag for _, flag in labelled], dtype=int)
    mean = matrix.mean(axis=0)
    scale = matrix.std(axis=0)
    scale[scale == 0] = 1.0
    model = LogisticRegression(
        solver="liblinear", class_weight="balanced", random_state=0, max_iter=500,
    )
    model.fit((matrix - mean) / scale, labels)
    return {
        "type": "logistic", "trained_on": len(labelled), "positives": positives,
        "negatives": negatives, "features": list(FEATURE_NAMES),
        "mean": [float(value) for value in mean], "scale": [float(value) for value in scale],
        "coef": [float(value) for value in model.coef_[0]], "intercept": float(model.intercept_[0]),
    }


def score_reports(reports, model):
    """Return ``{sample_id: probability}`` for every report."""
    if model is None:
        return {sample_id: heuristic_score(report) for sample_id, report in reports.items()}

    import numpy as np

    mean = np.asarray(model["mean"], dtype=float)
    scale = np.asarray(model["scale"], dtype=float)
    coef = np.asarray(model["coef"], dtype=float)
    matrix = np.asarray([report.features for report in reports.values()], dtype=float)
    logits = ((matrix - mean) / scale) @ coef + model["intercept"]
    probabilities = 1.0 / (1.0 + np.exp(-np.clip(logits, -60.0, 60.0)))
    return {
        sample_id: round(float(probability), 6)
        for sample_id, probability in zip(reports.keys(), probabilities)
    }


def _risk_quota(pool_size, max_samples):
    """Reserve at least ``MIN_RANDOM_CHECKED`` random slots whenever possible."""
    total = min(max_samples, pool_size)
    if pool_size < MIN_RANDOM_CHECKED or total <= MIN_RANDOM_CHECKED:
        return 0
    return max(0, min(int(max_samples * RISK_SHARE), total - MIN_RANDOM_CHECKED))


def draw_sample(reports, eligible, max_samples, seed):
    """Freeze one shift's sample from never-picked reports.

    The random arm is drawn first as a simple random sample of the whole
    eligible pool, independent of the risk ranking; that is what keeps its
    error rate unbiased for the population.  The risk arm is then the highest
    scoring of the remaining never-picked reports, filled to ``max_samples``.
    The random draw is fixed by ``seed`` so the same dataset and shift key
    replays the same sample.
    """
    ordered = sorted(eligible, key=lambda sample_id: (reports[sample_id].day, sample_id))
    if not ordered:
        return {"samples": [], "pool": [], "risk_n": 0, "random_n": 0}

    quota = _risk_quota(len(ordered), max_samples)
    random_n = min(max_samples - quota, len(ordered))
    random_ids = set(random.Random(seed).sample(ordered, random_n))
    remaining = [sample_id for sample_id in ordered if sample_id not in random_ids]
    risk_n = min(quota, len(remaining))
    risk_ids = set(
        sorted(remaining, key=lambda sample_id: (-reports[sample_id].score, sample_id))[:risk_n]
    )

    picked = risk_ids | random_ids
    sample = []
    for sample_id in ordered:
        if sample_id not in picked:
            continue
        report = reports[sample_id]
        sample.append({
            "sample_id": sample_id, "sku": report.sku, "day": report.day.isoformat(),
            "used": report.used, "reason": "random" if sample_id in random_ids else "risk",
            "score": report.score,
        })
    return {
        "samples": sample,
        "pool": [sample_id for sample_id in ordered if sample_id not in picked],
        "risk_n": len(risk_ids), "random_n": len(random_ids),
    }


def _wilson(flagged, checked, z=Z_95):
    rate = flagged / checked
    denominator = 1 + z * z / checked
    centre = (rate + z * z / (2 * checked)) / denominator
    margin = z * sqrt(rate * (1 - rate) / checked + z * z / (4 * checked * checked)) / denominator
    return rate, max(0.0, centre - margin), min(1.0, centre + margin)


def estimate_missed(pool_size, dispatched, random_checked, random_flagged, pending):
    """Extrapolate undiscovered errors from the random arm only.

    ``pool_size`` is the never-picked population at draw time, ``dispatched``
    the number of reports frozen into this shift, ``random_checked`` and
    ``random_flagged`` count resolved random-arm verdicts, and ``pending`` is
    the number of dispatched reports still waiting for a verdict.  Pending
    dispatches are reported separately and never counted as unchecked.
    """
    unchecked = max(0, pool_size - dispatched)
    base = {
        "pool_size": pool_size, "dispatched": dispatched, "unchecked_reports": unchecked,
        "random_checked": random_checked, "random_flagged": random_flagged,
        "pending_verdicts": pending,
    }
    if random_checked < MIN_RANDOM_CHECKED:
        return {
            **base, "status": "insufficient",
            "reason": f"随机抽查已核实 {random_checked} 条，少于 {MIN_RANDOM_CHECKED} 条，无法估计漏报。",
            "rate": None, "rate_interval": None,
            "estimated_missed": None, "estimated_missed_interval": None,
        }
    rate, low, high = _wilson(random_flagged, random_checked)
    return {
        **base, "status": "ok",
        "rate": round(rate, 4), "rate_interval": [round(low, 4), round(high, 4)],
        "estimated_missed": round(unchecked * rate, 2),
        "estimated_missed_interval": [round(unchecked * low, 2), round(unchecked * high, 2)],
        "method": "以随机抽查的错报比例外推未送查日报，Wilson 95% 区间。",
        "note": "已派出但尚未回填的样本计入 pending_verdicts，不计入未送查总体。",
    }
