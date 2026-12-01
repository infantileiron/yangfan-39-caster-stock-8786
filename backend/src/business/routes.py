from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.services.reviews import lookup
from src.services.runs import require

router = APIRouter()


@router.get("/domain/caster-purchase/{run_id}", summary="读取采购领料单、预算和回测检查")
def caster_purchase(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "补给计划完成后才能生成采购清单。")
        result = run.result
        review = lookup(db, run_id)
        approved = set(review.samples) if review and review.decision == Decision.APPROVE.value else set()
        proposal = [row for row in result["rows"] if row["packs"] > 0]
        signed = [row for row in proposal if row["sample_id"] in approved]
        return {
            "run_id": run.id, "plan_date": result["plan_date"], "rows": result["rows"],
            "budget": result["budget"], "proposed_spend": result["spend"],
            "signed_spend": sum(row["spend"] for row in signed),
            "signed_purchase": signed, "backtests": result["backtests"],
            "exceptions": [row for row in result["rows"] if row["unmet"] > 0],
        }
