from datetime import date, timedelta

from .parts import PARTS


def demo_rows():
    cutoff = date(2026, 11, 29)
    history_size = 63
    stock = {
        "QF-75B": (1, 0, 0, 4, 2),
        "QF-75R": (9, 0, 1, 8, 1),
        "QF-100B": (1, 0, 1, 5, 2),
        "QF-100R": (1, 1, 1, 7, 1),
    }
    rows = []
    for sku in PARTS:
        on_hand, on_order, reserved, gap, units = stock[sku]
        for offset in range(history_size):
            day = cutoff - timedelta(days=history_size - offset)
            use = units if offset % gap == 0 else 0
            rows.append({
                "sample_id": f"{sku}-D{offset + 1:02}", "sku": sku, "kind": "领用", "day": day.isoformat(),
                "used": use, "on_hand": None, "on_order": None, "reserved": None,
            })
        rows.append({
            "sample_id": f"{sku}-STOCK", "sku": sku, "kind": "盘点", "day": cutoff.isoformat(),
            "used": None, "on_hand": on_hand, "on_order": on_order, "reserved": reserved,
        })
    return rows
