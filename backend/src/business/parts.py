from dataclasses import dataclass


@dataclass(frozen=True)
class Part:
    description: str
    bin: str
    pack: int
    pack_cost: int
    lead_days: int
    reserve: int
    priority: int


PARTS = {
    "QF-75B": Part("75 mm 带刹万向脚轮", "A03", 2, 82, 7, 4, 4),
    "QF-75R": Part("75 mm 定向后轮", "A04", 4, 96, 8, 1, 2),
    "QF-100B": Part("100 mm 带刹万向脚轮", "B06", 2, 124, 12, 3, 5),
    "QF-100R": Part("100 mm 定向后轮", "B07", 2, 71, 6, 2, 2),
}
REVIEW_DAYS = 7
