"""Offline sanity check for the audit sampler.

Builds the demo dataset from :mod:`src.business.demo`, then shows how the risk
model and the shift draw behave.  Run from ``backend/``:

    python -m scripts.audit_demo
"""
import json

from src.business import audit_sampling
from src.business.demo import demo_rows
from src.business.report_features import build_reports, with_scores


def main():
    reports = build_reports(demo_rows())
    ids = sorted(reports)
    # Pretend the crew flagged every 40th report as wrong so training has both
    # classes; features and scores come straight from the production code path.
    rows = [(reports[sample_id].features, 1 if index % 40 == 0 else 0) for index, sample_id in enumerate(ids)]
    model = audit_sampling.train_model(rows)
    scored = with_scores(reports, audit_sampling.score_reports(reports, model))
    drawn = audit_sampling.draw_sample(scored, ids, 12, audit_sampling.shift_seed("demo", "2026-12-02"))
    ranked = sorted(scored.values(), key=lambda report: report.score, reverse=True)
    estimate = audit_sampling.estimate_missed(
        pool_size=len(ids), dispatched=len(drawn["samples"]),
        random_checked=drawn["random_n"], random_flagged=1, pending=0,
    )
    print(json.dumps({
        "reports": len(reports),
        "model": None if model is None else {
            key: model[key] for key in ("trained_on", "positives", "negatives")
        },
        "sample_count": len(drawn["samples"]),
        "risk_n": drawn["risk_n"], "random_n": drawn["random_n"],
        "score_range": [round(ranked[-1].score, 4), round(ranked[0].score, 4)],
        "estimate_status": estimate["status"],
        "estimated_missed": estimate["estimated_missed"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
