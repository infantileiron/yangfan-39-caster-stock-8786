"""Shift-level audit sampling plus crew-verified ground truth."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business import audit_sampling
from src.business.report_features import build_reports, with_scores
from src.config.settings import Session
from src.models.audit import AuditShift, VerifiedReport
from src.schemas.resources import shift_view, utc
from src.services import datasets
from src.services.audit import record

MAX_SAMPLES = audit_sampling.MAX_SAMPLES


def _load(db, dataset_id):
    dataset = datasets.require(db, dataset_id)
    try:
        reports = build_reports(dataset.rows)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dataset, reports


def _previous_shift(db, dataset_id):
    return db.scalar(
        select(AuditShift)
        .where(AuditShift.dataset_id == dataset_id)
        .order_by(AuditShift.created_at.desc(), AuditShift.id.desc())
        .limit(1)
    )


def _training(db, previous):
    """Return every verified report as ``(features, incorrect)``.

    All datasets share one feature space, so a model trained on earlier daily
    reports applies to a new batch.  ``late_records`` counts verdicts recorded
    after this dataset's previous shift was frozen: they were not available to
    that shift's training, so this run picks them up.  Features are the values
    frozen at verification time, so re-exports cannot shift the ground truth.
    """
    verdicts = list(db.scalars(select(VerifiedReport).order_by(VerifiedReport.verified_at)))
    rows = [(verdict.features, verdict.incorrect) for verdict in verdicts]
    if previous is None:
        return rows, 0
    late = sum(1 for verdict in verdicts if verdict.verified_at > previous.created_at)
    return rows, late


def _model_summary(model, records, late):
    summary = {
        "type": "logistic" if model else "heuristic",
        "training_records": records, "late_records": late,
        "trained_on": model["trained_on"] if model else 0,
        "positives": model["positives"] if model else 0,
        "negatives": model["negatives"] if model else 0,
    }
    if model is None:
        summary["reason"] = (
            f"已核实的日报 {records} 条，两类样本不足，暂用规则打分排序。"
            if records else "尚无已核实日报，暂用规则打分排序。"
        )
    return summary


def _key(report_or_item):
    """Report identity is ``(sku, day)``: exports renumber sample ids."""
    if isinstance(report_or_item, dict):
        return report_or_item["sku"], report_or_item["day"]
    return report_or_item.sku, report_or_item.day.isoformat()


def _estimate(db, shift):
    verdicts = list(
        db.scalars(select(VerifiedReport).where(VerifiedReport.shift_id == shift.id))
    )
    by_key = {(verdict.sku, verdict.day): verdict for verdict in verdicts}
    random_keys = [_key(item) for item in shift.samples if item["reason"] == "random"]
    checked = [key for key in random_keys if key in by_key]
    flagged = sum(by_key[key].incorrect for key in checked)
    pending = sum(1 for item in shift.samples if _key(item) not in by_key)
    return audit_sampling.estimate_missed(
        pool_size=len(shift.pool) + len(shift.samples), dispatched=len(shift.samples),
        random_checked=len(checked), random_flagged=flagged, pending=pending,
    ), by_key


def _view(db, shift):
    estimate, by_key = _estimate(db, shift)
    verdicts = {
        item["sample_id"]: {
            "incorrect": by_key[_key(item)].incorrect, "note": by_key[_key(item)].note,
            "verifier": by_key[_key(item)].verifier,
            "verified_at": utc(by_key[_key(item)].verified_at),
        }
        for item in shift.samples if _key(item) in by_key
    }
    return shift_view(shift, estimate, verdicts)


def get_shift(shift_id):
    with Session() as db:
        shift = db.get(AuditShift, shift_id)
        if shift is None:
            raise HTTPException(404, "核查班次不存在。")
        return _view(db, shift)


def find_shift(dataset_id, shift_key):
    with Session() as db:
        shift = db.scalar(
            select(AuditShift).where(
                AuditShift.dataset_id == dataset_id, AuditShift.shift_key == shift_key
            )
        )
        if shift is None:
            raise HTTPException(404, "核查班次不存在。")
        return _view(db, shift)


def open_shift(dataset_id, shift_key, max_samples, author):
    if not 1 <= max_samples <= MAX_SAMPLES:
        raise HTTPException(422, f"每班最多查 {MAX_SAMPLES} 条，至少 1 条。")
    with Session.begin() as db:
        existing = db.scalar(
            select(AuditShift).where(
                AuditShift.dataset_id == dataset_id, AuditShift.shift_key == shift_key
            )
        )
        if existing is not None:
            # A shift rerun must return the frozen sample; it never redraws.
            return _view(db, existing), False

        dataset, reports = _load(db, dataset_id)
        previous = _previous_shift(db, dataset_id)
        rows, late = _training(db, previous)
        model = audit_sampling.train_model(rows)
        scored = with_scores(reports, audit_sampling.score_reports(reports, model))

        picked = {
            (verdict.sku, verdict.day)
            for verdict in db.scalars(select(VerifiedReport))
        }
        # Never-picked is keyed by (sku, day), so it spans dataset versions:
        # a later export re-ships the same history under fresh sample ids.
        for prior in db.scalars(select(AuditShift)):
            picked.update(_key(item) for item in prior.samples)
        eligible = [sample_id for sample_id, report in scored.items() if _key(report) not in picked]
        if not eligible:
            raise HTTPException(409, "没有从未被挑中的日报可抽。")

        seed = audit_sampling.shift_seed(dataset_id, shift_key)
        drawn = audit_sampling.draw_sample(scored, eligible, max_samples, seed)
        shift = AuditShift(
            dataset_id=dataset_id, shift_key=shift_key, max_samples=max_samples,
            random_seed=seed, trained_on=model["trained_on"] if model else 0,
            pool=drawn["pool"], samples=drawn["samples"],
            estimator=_model_summary(model, len(rows), late), author=author,
        )
        try:
            with db.begin_nested():
                db.add(shift)
                db.flush()
        except IntegrityError:
            # A concurrent request froze this shift first: return that sample,
            # never a redraw.
            existing = db.scalar(
                select(AuditShift).where(
                    AuditShift.dataset_id == dataset_id, AuditShift.shift_key == shift_key
                )
            )
            if existing is None:
                raise HTTPException(409, "核查班次已存在，请重试。")
            return _view(db, existing), False
        record(db, author, "audit_shift_opened", shift.id)
        return _view(db, shift), True


def record_verdict(shift_id, body, verifier):
    with Session.begin() as db:
        shift = db.get(AuditShift, shift_id)
        if shift is None:
            raise HTTPException(404, "核查班次不存在。")
        sample = next((item for item in shift.samples if item["sample_id"] == body.sample_id), None)
        if sample is None:
            raise HTTPException(422, "该日报不在这个班次的待查样本中。")
        key = _key(sample)
        duplicate = db.scalar(
            select(VerifiedReport).where(
                VerifiedReport.sku == key[0], VerifiedReport.day == key[1]
            )
        )
        if duplicate is not None:
            raise HTTPException(409, "这条日报已核实过。")

        _, reports = _load(db, shift.dataset_id)
        report = reports.get(body.sample_id)
        verdict = VerifiedReport(
            dataset_id=shift.dataset_id, shift_id=shift.id, sample_id=body.sample_id,
            sku=sample["sku"], day=sample["day"], used=sample["used"],
            incorrect=1 if body.incorrect else 0, note=body.note,
            features=list(report.features) if report else None, verifier=verifier,
        )
        try:
            with db.begin_nested():
                db.add(verdict)
                db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "这条日报已核实过。") from exc
        record(db, verifier, "report_verified", body.sample_id)
        return _view(db, shift)
