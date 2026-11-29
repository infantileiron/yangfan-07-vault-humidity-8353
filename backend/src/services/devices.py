"""除湿机台账、派机计划、领机申请与报修重排的服务层。

并发与一致性要点：
- 领机申请在单事务内用 with_for_update 锁定空闲机器与已有申请，保证两间库房同时提交、
  同一台机器只会被其中一间借走。
- client_token 是幂等键（库表唯一约束）：回执丢失后用同一 token 重试，直接返回原申请，
  不会二次占用机器。
- 报修只把机器置为停借并对「空闲机」重排计划；已经借出的安排照旧，不被抢占。
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.allocation import build_plan, forecast_from_run, unpowered_forecast
from src.business.dehumidifier import estimate_drops, format_pairs
from src.config.settings import Session
from src.constants.workflow import LoanStatus, MachineStatus
from src.models.base import utcnow
from src.models.dataset import Dataset
from src.models.device import AllocationPlan, Dehumidifier, LoanApplication
from src.models.run import Run
from src.schemas.resources import utc
from src.services import datasets, runs
from src.services.audit import record


# ---------- 视图 ----------

def machine_view(machine):
    return {
        "id": machine.id,
        "code": machine.code,
        "name": machine.name,
        "status": machine.status,
        "note": machine.note,
        "created_at": utc(machine.created_at),
    }


def loan_view(loan):
    return {
        "id": loan.id,
        "plan_id": loan.plan_id,
        "room": loan.room,
        "dehumidifier_id": loan.dehumidifier_id,
        "status": loan.status,
        "client_token": loan.client_token,
        "applicant": loan.applicant,
        "reason": loan.reason,
        "created_at": utc(loan.created_at),
        "decided_at": utc(loan.decided_at),
    }


def plan_view(plan):
    return {
        "id": plan.id,
        "run_id": plan.run_id,
        "dataset_id": plan.dataset_id,
        "threshold": plan.threshold,
        "active": plan.active,
        "free_machine_count": plan.free_machine_count,
        "rows": plan.rows,
        "created_by": plan.created_by,
        "created_at": utc(plan.created_at),
    }


# ---------- 除湿机台账 ----------

def list_machines():
    with Session() as db:
        items = db.scalars(select(Dehumidifier).order_by(Dehumidifier.code)).all()
        return [machine_view(item) for item in items]


def add_machine(code, name, actor):
    with Session.begin() as db:
        if db.scalar(select(Dehumidifier).where(Dehumidifier.code == code)) is not None:
            raise HTTPException(409, f"机器编号 {code} 已存在。")
        machine = Dehumidifier(code=code, name=name, status=MachineStatus.IDLE.value)
        db.add(machine)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, f"机器编号 {code} 已存在。") from exc
        record(db, actor, "machine_added", machine.id)
        return machine_view(machine)


# ---------- 派机计划 ----------

def latest_active_plan(db):
    return db.scalar(
        select(AllocationPlan).where(AllocationPlan.active.is_(True))
        .order_by(AllocationPlan.created_at.desc(), AllocationPlan.id.desc()).limit(1)
    )


def list_plans():
    with Session() as db:
        items = db.scalars(select(AllocationPlan).order_by(AllocationPlan.created_at.desc())).all()
        return [plan_view(item) for item in items]


def get_plan(plan_id):
    with Session() as db:
        plan = db.get(AllocationPlan, plan_id)
        if plan is None:
            raise HTTPException(404, "派机计划不存在。")
        return plan_view(plan)


def _borrowed_machine_ids(db):
    return set(db.scalars(select(LoanApplication.dehumidifier_id).where(
        LoanApplication.status == LoanStatus.BORROWED.value,
        LoanApplication.dehumidifier_id.is_not(None),
    )).all())


def _free_machines(db):
    """当前真正可借的机器：状态空闲且未被任何已借出申请占用。"""
    borrowed = _borrowed_machine_ids(db)
    machines = db.scalars(select(Dehumidifier).where(
        Dehumidifier.status == MachineStatus.IDLE.value
    ).order_by(Dehumidifier.code)).all()
    return [machine_view(item) for item in machines if item.id not in borrowed]


def _latest_dataset(db):
    return db.scalar(select(Dataset).order_by(Dataset.created_at.desc(), Dataset.id.desc()).limit(1))


def _forecast_for(db, plan_run_id, dataset):
    if plan_run_id:
        run = db.get(Run, plan_run_id)
        return forecast_from_run(run)
    forecast = unpowered_forecast(dataset.rows)
    if not forecast:
        raise HTTPException(422, "缺少未开机班读数，无法做未开机预测。")
    return forecast


def create_plan(actor, run_id=None, threshold=None):
    """基于数据版本（及可选的成功计算单）生成新派机计划，并作废旧计划。"""
    with Session.begin() as db:
        if run_id:
            run = runs.require(db, run_id)
            if run.status != "succeeded":
                raise HTTPException(409, "计算单成功后才能据此派机。")
            dataset = datasets.require(db, run.dataset_id)
            forecast = forecast_from_run(run)
            threshold = float(run.parameter) if threshold is None else float(threshold)
        else:
            dataset = _latest_dataset(db)
            if dataset is None:
                raise HTTPException(409, "还没有交班湿度数据，无法生成计划。")
            forecast = unpowered_forecast(dataset.rows)
            if not forecast:
                raise HTTPException(422, "缺少未开机班读数，无法做未开机预测。")
            if threshold is None:
                threshold = 62.0

        drops = estimate_drops(dataset.rows)
        free_pool = _free_machines(db)
        plan_result = build_plan(forecast, drops, float(threshold), free_pool)

        for previous in db.scalars(select(AllocationPlan).where(AllocationPlan.active.is_(True))).all():
            previous.active = False
        plan = AllocationPlan(
            run_id=run_id, dataset_id=dataset.id, threshold=float(threshold), active=True,
            rows=plan_result["rows"], free_machine_count=len(free_pool), created_by=actor,
        )
        db.add(plan)
        db.flush()
        record(db, actor, "plan_created", plan.id)
        view = plan_view(plan)
        view["summary"] = plan_result["summary"]
        view["drop_notes"] = format_pairs(drops)
        return view


def replan_after_repair(db, actor):
    """报修/修复后用当前空闲机重排，已借出安排保持不变。返回新计划及其摘要。"""
    active = latest_active_plan(db)
    if active is None:
        return None
    dataset = db.get(Dataset, active.dataset_id)
    forecast = _forecast_for(db, active.run_id, dataset)
    drops = estimate_drops(dataset.rows)
    free_pool = _free_machines(db)
    plan_result = build_plan(forecast, drops, float(active.threshold), free_pool)
    active.active = False
    plan = AllocationPlan(
        run_id=active.run_id, dataset_id=active.dataset_id, threshold=active.threshold, active=True,
        rows=plan_result["rows"], free_machine_count=len(free_pool), created_by=actor,
    )
    db.add(plan)
    db.flush()
    return plan, plan_result


# ---------- 领机申请（并发安全 + 幂等） ----------

def apply_loan(plan_id, room, client_token, applicant, reason=None):
    with Session.begin() as db:
        # 幂等：同一 client_token 的重试直接返回原申请，不重复占机。
        existing = db.scalar(
            select(LoanApplication).where(LoanApplication.client_token == client_token).with_for_update()
        )
        if existing is not None:
            return loan_view(existing), False

        plan = db.get(AllocationPlan, plan_id)
        if plan is None or not plan.active:
            raise HTTPException(404, "派机计划不存在或已失效，请使用最新计划。")
        row = next((item for item in plan.rows if item["room"] == room), None)
        if row is None:
            raise HTTPException(422, "该库房不在当前派机计划内。")

        # 同房间在同一计划内已有申请（数据库唯一约束兜底）。
        duplicate = db.scalar(select(LoanApplication).where(
            LoanApplication.plan_id == plan_id, LoanApplication.room == room
        ).with_for_update())
        if duplicate is not None:
            raise HTTPException(409, "该库房在本计划内已提交过领机申请。")

        loan = LoanApplication(
            plan_id=plan_id, room=room, client_token=client_token,
            applicant=applicant, reason=reason, status=LoanStatus.PENDING.value,
        )

        if row["status"] != "planned" or not row["machine_id"]:
            # 机器无效或排队中的房间：登记申请但不占机。
            loan.status = LoanStatus.REJECTED.value
            loan.decided_at = utcnow()
            db.add(loan)
            db.flush()
            record(db, applicant, "loan_rejected", loan.id)
            return loan_view(loan), True

        # 锁定计划分配的那台机器，并发的第二间库房拿不到锁/看到已借。
        machine = db.get(Dehumidifier, row["machine_id"], with_for_update=True)
        if machine is None or machine.status != MachineStatus.IDLE.value:
            raise HTTPException(409, "该除湿机刚被停用，请等待重新派机。")
        already = db.scalar(select(LoanApplication).where(
            LoanApplication.dehumidifier_id == machine.id,
            LoanApplication.status == LoanStatus.BORROWED.value,
        ).with_for_update())
        if already is not None:
            raise HTTPException(409, "该除湿机已借给另一间库房，请等待重新派机。")

        loan.dehumidifier_id = machine.id
        loan.status = LoanStatus.BORROWED.value
        loan.decided_at = utcnow()
        db.add(loan)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "申请冲突，请刷新最新派机安排后重试。") from exc
        record(db, applicant, "loan_borrowed", loan.id)
        return loan_view(loan), True


def list_loans():
    with Session() as db:
        items = db.scalars(select(LoanApplication).order_by(LoanApplication.created_at.desc())).all()
        return [loan_view(item) for item in items]


# ---------- 报修 / 修复 ----------

def report_broken(machine_id, actor, note=None):
    with Session.begin() as db:
        machine = db.get(Dehumidifier, machine_id, with_for_update=True)
        if machine is None:
            raise HTTPException(404, "除湿机不存在。")
        active_loan = db.scalar(select(LoanApplication).where(
            LoanApplication.dehumidifier_id == machine_id,
            LoanApplication.status == LoanStatus.BORROWED.value,
        ).with_for_update())
        machine.status = MachineStatus.BROKEN.value
        machine.note = note
        record(db, actor, "machine_broken", machine.id)
        if active_loan is not None:
            # 已领安排照旧：借用记录不回收，仅台账停借。
            record(db, actor, "repair_loan_kept", active_loan.id)
            return {"machine": machine_view(machine), "loan_kept": loan_view(active_loan), "new_plan": None}
        new_plan = None
        rebuilt = replan_after_repair(db, actor)
        if rebuilt is not None:
            plan, _ = rebuilt
            record(db, actor, "plan_rebuilt", plan.id)
            new_plan = plan_view(plan)
        return {"machine": machine_view(machine), "loan_kept": None, "new_plan": new_plan}


def repair_machine(machine_id, actor, note=None):
    """修复后重新投用，并基于当前空闲机再排一次。"""
    with Session.begin() as db:
        machine = db.get(Dehumidifier, machine_id, with_for_update=True)
        if machine is None:
            raise HTTPException(404, "除湿机不存在。")
        machine.status = MachineStatus.IDLE.value
        machine.note = note
        record(db, actor, "machine_fixed", machine.id)
        new_plan = None
        rebuilt = replan_after_repair(db, actor)
        if rebuilt is not None:
            plan, _ = rebuilt
            record(db, actor, "plan_rebuilt", plan.id)
            new_plan = plan_view(plan)
        return {"machine": machine_view(machine), "new_plan": new_plan}
