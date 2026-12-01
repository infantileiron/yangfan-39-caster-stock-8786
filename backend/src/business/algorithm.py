from .demand import read_history
from .forecast import backtest, order_target
from .parts import PARTS, REVIEW_DAYS
from .procurement import Candidate, buy_plan


def analyze(rows, parameter):
    histories = read_history(rows)
    forecasts = {}
    requests = []
    for sku, history in histories.items():
        part = PARTS[sku]
        rate, target = order_target(history.daily, part, REVIEW_DAYS)
        deficit = max(0, target - history.position)
        forecasts[sku] = (rate, target, deficit, backtest(history.daily, part.lead_days))
        requests.append(Candidate(sku, deficit, part.pack, part.pack_cost, part.priority))
    spent, allocation = buy_plan(requests, parameter)
    results = []
    backtests = []
    for sku, (rate, target, deficit, report) in forecasts.items():
        part = PARTS[sku]
        packs = allocation[sku]
        expected_actual = part.pack * packs
        unmet = max(0, deficit - expected_actual)
        decision = "采购并登记剩余缺口" if packs and unmet else "采购"
        if not packs:
            decision = "拆出缺口待确认" if unmet else "无需采购"
        results.append({
            "sample_id": sku, "part": part.description, "bin": part.bin,
            "rate": round(rate, 5), "target": target, "position": histories[sku].position,
            "deficit": deficit, "packs": packs, "ordered": expected_actual,
            "spend": part.pack_cost * packs, "unmet": unmet, "decision": decision,
        })
        backtests.append({"sku": sku, **report})
    orders = sum(line["packs"] for line in results)
    return {
        "summary": f"拟采购 {orders} 包，金额 {spent} 元，剩余预算 {int(parameter) - spent} 元。",
        "rows": results,
        "metrics": [
            {"label": "采购包装数", "value": orders},
            {"label": "计划支出（元）", "value": spent},
            {"label": "未覆盖缺口（只）", "value": sum(line["unmet"] for line in results)},
        ],
        "notes": ["在途仅登记能在各料号保护期内到货的确认批次。安全余量为固定业务设定。",
                  "预测为期望需求。缺货导致的未登记领用、料号替代以及共享运输费用未建模。"],
        "plan_date": next(iter(histories.values())).as_of.isoformat(),
        "budget": int(parameter), "spend": spent, "backtests": backtests,
    }
