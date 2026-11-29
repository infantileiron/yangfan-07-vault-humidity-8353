from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints
from typing import Annotated

from src.constants.workflow import Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    name: Name
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class RunRequest(Request):
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat


class ReviewRequest(Request):
    decision: Decision
    samples: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=120)]], Field(max_length=500)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class MachineRequest(Request):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class PlanRequest(Request):
    run_id: Annotated[str, StringConstraints(min_length=36, max_length=36)] | None = None
    threshold: FiniteFloat | None = None


class LoanRequest(Request):
    plan_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    room: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    client_token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=64)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class RepairRequest(Request):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
