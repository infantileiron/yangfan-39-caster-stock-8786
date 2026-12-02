from datetime import datetime, timezone


def utc(value: datetime | None):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def dataset_view(dataset, include_rows=False):
    item = {
        "id": dataset.id, "name": dataset.name, "count": len(dataset.rows),
        "checksum": dataset.checksum, "author": dataset.author, "created_at": utc(dataset.created_at),
    }
    if include_rows:
        item["rows"] = dataset.rows
    return item


def run_view(run, include_result=False):
    item = {
        "id": run.id, "dataset_id": run.dataset_id, "label": run.label, "parameter": run.parameter,
        "status": run.status, "error": run.error, "actor": run.actor,
        "created_at": utc(run.created_at), "started_at": utc(run.started_at),
        "finished_at": utc(run.finished_at),
    }
    if include_result:
        item["result"] = run.result
    return item


def review_view(review):
    return {
        "id": review.id, "run_id": review.run_id, "decision": review.decision,
        "samples": review.samples, "note": review.note, "reviewer": review.reviewer,
        "created_at": utc(review.created_at),
    }


def shift_view(shift, estimate=None, verdicts=None):
    verdicts = verdicts or {}
    item = {
        "id": shift.id, "dataset_id": shift.dataset_id, "shift_key": shift.shift_key,
        "max_samples": shift.max_samples, "random_seed": shift.random_seed,
        "trained_on": shift.trained_on, "estimator": shift.estimator,
        "samples": [
            {**sample, "verdict": verdicts.get(sample["sample_id"])}
            for sample in shift.samples
        ],
        "pending": [
            sample["sample_id"] for sample in shift.samples
            if sample["sample_id"] not in verdicts
        ],
        "author": shift.author, "created_at": utc(shift.created_at),
    }
    if estimate is not None:
        item["estimate"] = estimate
    return item


def audit_view(event):
    return {"actor": event.actor, "action": event.action, "subject": event.subject, "created_at": utc(event.created_at)}
