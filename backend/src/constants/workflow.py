from enum import Enum


class Role(str, Enum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class Stage(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Decision(str, Enum):
    APPROVE = "approve"
    HOLD = "hold"


class MachineStatus(str, Enum):
    IDLE = "idle"
    BROKEN = "broken"


class LoanStatus(str, Enum):
    PENDING = "pending"
    BORROWED = "borrowed"
    REJECTED = "rejected"
