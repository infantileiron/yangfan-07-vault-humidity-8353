from fastapi import APIRouter, Depends

from src.routes.dependencies import analyst, current_account
from src.schemas.requests import LoanRequest, MachineRequest, PlanRequest, RepairRequest
from src.services import devices

router = APIRouter(prefix="/devices", dependencies=[Depends(current_account)])


@router.get("/machines")
def machines():
    return devices.list_machines()


@router.post("/machines", status_code=201)
def add_machine(body: MachineRequest, account=Depends(analyst)):
    return devices.add_machine(body.code, body.name, account.email)


@router.get("/plans")
def plans():
    return devices.list_plans()


@router.get("/plans/{plan_id}")
def plan(plan_id: str):
    return devices.get_plan(plan_id)


@router.post("/plans", status_code=201)
def create_plan(body: PlanRequest, account=Depends(analyst)):
    return devices.create_plan(account.email, body.run_id, body.threshold)


@router.get("/loans")
def loans():
    return devices.list_loans()


@router.post("/loans", status_code=201)
def apply_loan(body: LoanRequest, account=Depends(analyst)):
    loan, created = devices.apply_loan(
        body.plan_id, body.room, body.client_token, account.email, body.reason
    )
    return {**loan, "created": created}


@router.post("/machines/{machine_id}/broken")
def report_broken(machine_id: str, body: RepairRequest, account=Depends(analyst)):
    return devices.report_broken(machine_id, account.email, body.note)


@router.post("/machines/{machine_id}/fixed")
def repair_machine(machine_id: str, body: RepairRequest, account=Depends(analyst)):
    return devices.repair_machine(machine_id, account.email, body.note)
