from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .parts import PARTS


@dataclass(frozen=True)
class History:
    as_of: date
    daily: list[int]
    on_hand: int
    on_order: int
    reserved: int

    @property
    def position(self):
        return self.on_hand + self.on_order - self.reserved


def read_history(rows):
    histories = defaultdict(dict)
    snapshots = {}
    for row in rows:
        try:
            day = date.fromisoformat(row["day"])
        except ValueError as exc:
            raise ValueError(f"{row['sample_id']} 的日期应采用 YYYY-MM-DD。") from exc
        if day.isoformat() != row["day"]:
            raise ValueError(f"{row['sample_id']} 的日期应采用 YYYY-MM-DD。")
        sku = row["sku"]
        used = row["used"]
        stock = tuple(row[key] for key in ("on_hand", "on_order", "reserved"))
        if row["kind"] == "领用":
            if used is None or int(used) != used or any(value is not None for value in stock):
                raise ValueError(f"{row['sample_id']} 的领用行只能填写整数领用量。")
            if day in histories[sku]:
                raise ValueError(f"{sku} 的 {day} 重复记录领用。")
            histories[sku][day] = int(used)
        else:
            if used is not None or any(value is None or int(value) != value for value in stock):
                raise ValueError(f"{row['sample_id']} 的盘点行需要三个整数库存字段。")
            if sku in snapshots:
                raise ValueError(f"{sku} 仅可上传一份计划日库存。")
            snapshots[sku] = (day, *map(int, stock))

    if not snapshots or set(snapshots) != set(histories):
        raise ValueError("每个物料需有完整领用历史和一份计划日库存。")
    if len({entry[0] for entry in snapshots.values()}) != 1:
        raise ValueError("各物料的计划日必须相同。")
    output = {}
    for sku in sorted(snapshots):
        as_of, on_hand, on_order, reserved = snapshots[sku]
        daily = histories[sku]
        days = sorted(daily)
        if len(days) < 42 or days[-1] != as_of - timedelta(days=1):
            raise ValueError(f"{sku} 需要截至计划日前一天的至少 42 天记录。")
        if (days[-1] - days[0]).days + 1 != len(days):
            raise ValueError(f"{sku} 的领用日期有缺口，零领用日应显式填写 0。")
        if sku not in PARTS:
            raise ValueError(f"未登记的脚轮料号 {sku}。")
        output[sku] = History(as_of, [daily[day] for day in days], on_hand, on_order, reserved)
    return output
