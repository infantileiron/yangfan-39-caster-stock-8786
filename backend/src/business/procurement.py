from dataclasses import dataclass
from math import ceil


@dataclass(frozen=True)
class Candidate:
    sku: str
    deficit: int
    pack: int
    cost: int
    priority: int

    def packs(self, budget):
        return range(min(ceil(self.deficit / self.pack), budget // self.cost) + 1)


def buy_plan(requests, budget):
    whole_budget = int(budget)
    if whole_budget != budget:
        raise ValueError("采购预算须为整数元。")
    options = {0: (0, ())}
    for part in requests:
        updated = {}
        for spent, (score, chosen) in options.items():
            for packs in part.packs(whole_budget - spent):
                total = spent + packs * part.cost
                benefit = score + part.priority * min(part.deficit, packs * part.pack)
                proposal = (benefit, (*chosen, packs))
                if total not in updated or proposal > updated[total]:
                    updated[total] = proposal
        options = updated
    spent, (_, packs) = max(options.items(), key=lambda item: (item[1][0], -item[0], item[1][1]))
    return spent, dict(zip((line.sku for line in requests), packs))
