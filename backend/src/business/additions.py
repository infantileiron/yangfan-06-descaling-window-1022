"""Estimate single- and two-person outage times from comparable completed visits.

For every pending site we look up the completed visits that match on the conditions a
dispatcher knows before the shift starts.  The same lookup runs twice: once over visits
actually completed by one technician and once over visits completed by two.  When either
group has too few comparable visits the site is handed to the foreman instead of inventing
a saving.  Eligible sites are packed into the shared spare-labour quota with a 0/1 knapsack
so the confirmed plan saves as many minutes as the quota allows.
"""

from collections.abc import Iterable
from math import ceil
from statistics import median

from .work_order import HARDNESS_BANDS

MIN_COMPARABLE = 3
OUTLET_TOLERANCE = 1
GRADE_TOLERANCE = 1
IDLE_DAYS_TOLERANCE = 45
HARDNESS_TOLERANCE = 1

AUTO = "可加派"
SKIP = "不建议加派"
MANUAL = "交领班判断"

CRITERIA = (
    "可比案例取同一设备构型、同一进场方式，且出水口数相差不超过 "
    f"{OUTLET_TOLERANCE} 个、目视垢级相差不超过 {GRADE_TOLERANCE} 级、"
    f"距上次维护相差不超过 {IDLE_DAYS_TOLERANCE} 天、巡检硬度档相差不超过 {HARDNESS_TOLERANCE} 档的完工工单。"
)


def _comparable(pending: dict, case: dict) -> bool:
    if case["fixture"] != pending["fixture"] or case["access"] != pending["access"]:
        return False
    if abs(int(case["outlets"]) - int(pending["outlets"])) > OUTLET_TOLERANCE:
        return False
    if abs(int(case["scale_grade"]) - int(pending["scale_grade"])) > GRADE_TOLERANCE:
        return False
    if abs(int(case["idle_days"]) - int(pending["idle_days"])) > IDLE_DAYS_TOLERANCE:
        return False
    left = HARDNESS_BANDS.index(case["hardness_band"])
    right = HARDNESS_BANDS.index(pending["hardness_band"])
    return abs(left - right) <= HARDNESS_TOLERANCE


def _matches(pending: dict, completed: list[dict], crew: int) -> list[dict]:
    return [row for row in completed if row.get("crew_size") == crew and _comparable(pending, row)]


def estimate(pending: dict, completed: list[dict], crew: int) -> dict:
    matched = _matches(pending, completed, crew)
    if not matched:
        return {"count": 0, "estimate": None}
    minutes = median(row["actual_minutes"] for row in matched)
    return {"count": len(matched), "estimate": int(ceil(minutes))}


def build_plan(pending: list[dict], completed: Iterable[dict]) -> list[dict]:
    completed = list(completed)
    plan = []
    for row in pending:
        single = estimate(row, completed, 1)
        double = estimate(row, completed, 2)
        enough = single["count"] >= MIN_COMPARABLE and double["count"] >= MIN_COMPARABLE
        saving = None
        cost = None
        if not enough:
            status = MANUAL
            missing = [
                f"{crew} 人组仅 {result['count']} 条可比案例"
                for crew, result in ((1, single), (2, double))
                if result["count"] < MIN_COMPARABLE
            ]
            reason = "；".join(missing) + f"，少于 {MIN_COMPARABLE} 条，请交领班判断。"
        else:
            single_minutes, double_minutes = single["estimate"], double["estimate"]
            cost = double_minutes
            saving = single_minutes - double_minutes
            if saving <= 0:
                status = SKIP
                reason = "双人预估不短于单人预估，加派不会缩短停用时间。"
            else:
                status = AUTO
                reason = "两组均有足够可比案例，加派可缩短停用时间。"
        plan.append({
            "sample_id": row["sample_id"],
            "site": row["site"],
            "priority": row["priority"],
            "fixture": row["fixture"],
            "outlets": row["outlets"],
            "idle_days": row["idle_days"],
            "scale_grade": row["scale_grade"],
            "access": row["access"],
            "single_cases": single["count"],
            "single_estimate": single["estimate"],
            "double_cases": double["count"],
            "double_estimate": double["estimate"],
            "add_saving": saving,
            "add_cost": cost,
            "add_status": status,
            "add_reason": reason,
        })
    return plan


def choose(items: list[dict], capacity: int, exclude: Iterable[str] = ()) -> list[dict]:
    """Return the subset of eligible sites that saves the most minutes inside capacity."""
    excluded = set(exclude)
    pool = [
        item for item in items
        if item.get("add_status") == AUTO and item["sample_id"] not in excluded
        and item.get("add_saving") and item.get("add_cost") and item["add_cost"] <= capacity
    ]
    if capacity <= 0 or not pool:
        return []
    best = [0] * (capacity + 1)
    take = [bytearray(capacity + 1) for _ in pool]
    for index, item in enumerate(pool):
        cost, value = item["add_cost"], item["add_saving"]
        for room in range(capacity, cost - 1, -1):
            candidate = best[room - cost] + value
            if candidate > best[room]:
                best[room] = candidate
                take[index][room] = 1
    chosen = []
    room = capacity
    for index in range(len(pool) - 1, -1, -1):
        if take[index][room]:
            chosen.append(pool[index])
            room -= pool[index]["add_cost"]
    chosen.reverse()
    return chosen
