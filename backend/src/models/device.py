from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Dehumidifier(Base):
    """移动除湿机台账。status=idle 空闲可借 / broken 报修停借。"""

    __tablename__ = "dehumidifiers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="idle", index=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AllocationPlan(Base):
    """一次派机计划：基于某份计算单（预测）与可借空闲机推得的逐房安排。"""

    __tablename__ = "allocation_plans"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    threshold: Mapped[float]
    active: Mapped[bool] = mapped_column(default=True, index=True)
    rows: Mapped[list] = mapped_column(JSON)
    free_machine_count: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class LoanApplication(Base):
    """库房领机申请。client_token 为幂等键，重复回执不重复占机。"""

    __tablename__ = "loan_applications"
    __table_args__ = (
        UniqueConstraint("client_token", name="one_loan_per_client_token"),
        UniqueConstraint("room", "plan_id", name="one_pending_loan_per_room_plan"),
        # 数据库级兜底：一台机器同一时间最多一笔借出（Postgres/SQLite 均支持部分唯一索引）。
        Index(
            "one_borrower_per_machine",
            "dehumidifier_id",
            unique=True,
            sqlite_where=text("status = 'borrowed'"),
            postgresql_where=text("status = 'borrowed'"),
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    plan_id: Mapped[str] = mapped_column(ForeignKey("allocation_plans.id"), index=True)
    room: Mapped[str] = mapped_column(String(120), index=True)
    dehumidifier_id: Mapped[str | None] = mapped_column(ForeignKey("dehumidifiers.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    client_token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    applicant: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    decided_at: Mapped[datetime | None]
