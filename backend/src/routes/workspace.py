from fastapi import APIRouter, Depends

from src.business.profile import PROFILE
from src.controllers import workspace
from src.routes.dependencies import analyst, current_account, reviewer
from src.schemas.requests import AuditShiftRequest, Import, ReviewRequest, RunRequest, VerdictRequest
from src.services import audit, audit_checks, datasets, exports, reviews, runs

router = APIRouter(dependencies=[Depends(current_account)])


@router.get("/profile")
def profile():
    return PROFILE


@router.get("/datasets")
def list_datasets():
    return datasets.list_datasets()


@router.post("/datasets")
def import_dataset(body: Import, account=Depends(analyst)):
    return datasets.ingest(body.name, body.csv, account.email)


router.add_api_route("/datasets/{dataset_id}", workspace.dataset_details, methods=["GET"])
router.add_api_route("/datasets/{dataset_id}/csv", workspace.dataset_csv, methods=["GET"])


@router.get("/runs")
def list_runs():
    return runs.list_runs()


@router.post("/runs", status_code=202)
def queue_run(body: RunRequest, account=Depends(analyst)):
    return runs.submit(body, account.email)


router.add_api_route("/runs/{run_id}", workspace.run_details, methods=["GET"])
router.add_api_route("/runs/{run_id}/csv", exports.download, methods=["GET"])
router.add_api_route("/runs/{run_id}/handoff.csv", exports.signed_download, methods=["GET"])


@router.post("/runs/{run_id}/review", status_code=201)
def review_run(run_id: str, body: ReviewRequest, account=Depends(reviewer)):
    return reviews.sign(run_id, body, account.email)


router.add_api_route("/reviews", reviews.list_reviews, methods=["GET"])
router.add_api_route("/audit", audit.recent, methods=["GET"])


@router.post("/audits/shifts", status_code=201)
def open_audit_shift(body: AuditShiftRequest, account=Depends(reviewer)):
    view, created = audit_checks.open_shift(body.dataset_id, body.shift_key, body.max_samples, account.email)
    return {**view, "created": created}


@router.get("/audits/shifts/{shift_id}")
def get_audit_shift(shift_id: str):
    return audit_checks.get_shift(shift_id)


@router.get("/audits/shifts")
def lookup_audit_shift(dataset_id: str, shift_key: str):
    return audit_checks.find_shift(dataset_id, shift_key)


@router.post("/audits/shifts/{shift_id}/verdicts")
def record_audit_verdict(shift_id: str, body: VerdictRequest, account=Depends(reviewer)):
    return audit_checks.record_verdict(shift_id, body, account.email)
