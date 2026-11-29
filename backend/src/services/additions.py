"""Confirm two-person additions against one shared, concurrency-safe shift quota.

Two work groups on the same shift draw from the same quota.  The shift row keeps an
authoritative ``charged`` counter, and a confirmation only succeeds if a compare-and-set
update moves that counter by exactly the minutes it selected.  The database serialises the
two updates, so a group that loses the race re-reads the new leftover and re-plans against
it instead of double-spending.  A repeated request carrying the same idempotency key returns
the original charge without charging again.
"""

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from src.business.additions import AUTO, MANUAL, choose
from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.addition import Addition, AdditionShift
from src.schemas.resources import addition_view
from src.services import audit, runs

ATTEMPTS = 6


def _shift(db, run_id, create=False):
    shift = db.scalar(select(AdditionShift).where(AdditionShift.run_id == run_id))
    if shift is None and create:
        try:
            with db.begin_nested():
                shift = AdditionShift(run_id=run_id, quota=0, charged=0)
                db.add(shift)
                db.flush()
        except IntegrityError:
            # Another group created the shared quota first; use theirs.
            shift = db.scalar(select(AdditionShift).where(AdditionShift.run_id == run_id))
    return shift


def _plan(run):
    result = run.result or {}
    return result.get("additions") or []


def _charged(db, shift_id):
    return db.scalars(
        select(Addition).where(Addition.shift_id == shift_id).order_by(Addition.created_at, Addition.id)
    ).all()


def _summary(db, run, shift, extra=None):
    charged_rows = _charged(db, shift.id)
    plan = {item["sample_id"]: item for item in _plan(run)}
    samples = [sample for row in charged_rows for sample in row.samples]
    confirmed = []
    for sample_id in dict.fromkeys(samples):
        item = plan.get(sample_id)
        if item is None:
            continue
        confirmed.append({
            "sample_id": sample_id,
            "site": item["site"],
            "priority": item["priority"],
            "single_estimate": item["single_estimate"],
            "double_estimate": item["double_estimate"],
            "saving": item.get("add_saving"),
            "cost": item.get("add_cost"),
            "group": next(row.group_name for row in charged_rows if sample_id in row.samples),
        })
    body = {
        "run_id": run.id,
        "quota": shift.quota,
        "charged_minutes": shift.charged,
        "leftover_minutes": max(0, shift.quota - shift.charged),
        "confirmed": confirmed,
        "confirmed_minutes": sum(item["cost"] or 0 for item in confirmed),
        "confirmed_savings": sum(item["saving"] or 0 for item in confirmed),
        "entries": [addition_view(row) for row in charged_rows],
        "plan": _plan(run),
    }
    if extra is not None:
        body.update(extra)
    return body


def _require(db, run_id):
    run = runs.require(db, run_id)
    if run.status != Stage.SUCCEEDED.value:
        raise HTTPException(409, "计算成功后才能安排加派。")
    if not _plan(run):
        raise HTTPException(409, "此计算单没有加派预估。")
    return run


def set_quota(run_id, minutes, actor):
    with Session.begin() as db:
        run = _require(db, run_id)
        shift = _shift(db, run_id, create=True)
        if minutes < shift.charged:
            raise HTTPException(
                409, f"额度不能低于已确认的 {shift.charged} 分钟加派工时。请先调整已确认安排。")
        shift.quota = minutes
        audit.record(db, actor, "addition_quota", run_id)
        return _summary(db, run, shift)


def view(run_id):
    with Session() as db:
        run = _require(db, run_id)
        shift = _shift(db, run_id)
        if shift is None:
            return {
                "run_id": run_id, "quota": 0, "charged_minutes": 0, "leftover_minutes": 0,
                "confirmed": [], "confirmed_minutes": 0, "confirmed_savings": 0, "entries": [],
                "plan": _plan(run),
            }
        return _summary(db, run, shift)


def summaries():
    """Confirmed quota and savings per run, for the budget list."""
    from sqlalchemy import func

    with Session() as db:
        savings = {
            shift_id: int(total or 0)
            for shift_id, total in db.execute(
                select(Addition.shift_id, func.coalesce(func.sum(Addition.savings), 0))
                .group_by(Addition.shift_id)
            )
        }
        return {
            shift.run_id: {
                "quota": shift.quota,
                "charged_minutes": shift.charged,
                "leftover_minutes": max(0, shift.quota - shift.charged),
                "confirmed_savings": savings.get(shift.id, 0),
            }
            for shift in db.scalars(select(AdditionShift))
        }


def confirm(run_id, body, actor):
    group = body.group_name.strip()
    for _ in range(ATTEMPTS):
        try:
            return _confirm_once(run_id, body, group, actor)
        except _QuotaMoved:
            # Each attempt uses a fresh transaction, so it re-reads the remaining quota.
            continue
    raise HTTPException(
        409, "共用额度正在被其他作业组占用，请稍后重试。")


class _QuotaMoved(Exception):
    pass


def _confirm_once(run_id, body, group, actor):
    with Session.begin() as db:
        run = _require(db, run_id)
        shift = _shift(db, run_id, create=True)
        existing = db.scalar(
            select(Addition).where(
                Addition.shift_id == shift.id, Addition.idempotency_key == body.idempotency_key,
            )
        )
        if existing is not None:
            return _summary(db, run, shift, {"idempotent_replay": True})

        plan = _plan(run)
        known = {item["sample_id"] for item in plan}
        unknown = set(body.samples) - known
        if unknown:
            raise HTTPException(422, "所选点位不属于这次计算。")
        requested = [item for item in plan if item["sample_id"] in set(body.samples)]
        if not requested:
            raise HTTPException(422, "至少选择一个点位。")
        if all(item["add_status"] == MANUAL for item in requested):
            raise HTTPException(422, "所选点位均缺少可比案例，请交领班判断。")

        claimed = {sample for row in _charged(db, shift.id) for sample in row.samples}
        leftover = max(0, shift.quota - shift.charged)
        chosen = choose(requested, leftover, exclude=claimed)
        if not chosen:
            raise HTTPException(
                409, f"共用额度余量 {leftover} 分钟不足，所选点位都无法加派。请调整额度或改选点位。")
        minutes = sum(item["add_cost"] for item in chosen)
        moved = db.execute(
            update(AdditionShift)
            .where(AdditionShift.id == shift.id, AdditionShift.charged == shift.charged)
            .values(charged=shift.charged + minutes)
        ).rowcount
        if not moved:
            raise _QuotaMoved()
        charge = Addition(
            shift_id=shift.id, group_name=group, idempotency_key=body.idempotency_key,
            samples=[item["sample_id"] for item in chosen], minutes=minutes,
            savings=sum(item["add_saving"] for item in chosen), actor=actor,
        )
        db.add(charge)
        try:
            with db.begin_nested():
                db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "同一请求已处理，请刷新额度后重试。") from exc
        audit.record(db, actor, "addition_confirmed", run_id)
        taken = {c["sample_id"] for c in chosen}
        blocked = [item["sample_id"] for item in requested
                   if item["add_status"] == AUTO and item["sample_id"] not in taken
                   and item["sample_id"] not in claimed]
        already = [item["sample_id"] for item in requested if item["sample_id"] in claimed]
        db.expire(shift)
        shift = db.get(AdditionShift, shift.id, populate_existing=True)
        return _summary(db, run, shift, {"blocked": blocked, "already_claimed": already})
