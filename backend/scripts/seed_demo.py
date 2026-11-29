import json

from sqlalchemy import func, select

from migrations.bootstrap import migrate
from src.business.demo import demo_rows
from src.business.profile import PROFILE
from src.config.settings import Session, engine
from src.constants.workflow import MachineStatus, Role
from src.models.account import Account
from src.models.dataset import Dataset
from src.models.device import Dehumidifier
from src.services.datasets import save_in
from src.utils.csv_data import parse_csv, render_csv
from src.utils.passwords import hash_password

PASSWORD = "Yangfan-demo-2026"

DEMO_MACHINES = (
    ("DM-01", "一号移动除湿机"),
    ("DM-02", "二号移动除湿机"),
)


def seed():
    columns = PROFILE["columns"]
    rows = parse_csv(render_csv(demo_rows(), [column["key"] for column in columns]), columns)
    with Session.begin() as db:
        for role in Role:
            email = f"{role.value}@demo.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
        db.flush()
        for code, name in DEMO_MACHINES:
            if db.scalar(select(Dehumidifier.id).where(Dehumidifier.code == code)) is None:
                db.add(Dehumidifier(code=code, name=name, status=MachineStatus.IDLE.value))
        item, created = save_in(db, PROFILE["seed_name"], rows, "seed", audit=False)
        return {
            "accounts": db.scalar(select(func.count()).select_from(Account)),
            "datasets": db.scalar(select(func.count()).select_from(Dataset)),
            "machines": db.scalar(select(func.count()).select_from(Dehumidifier)),
            "rows": len(item.rows), "checksum": item.checksum, "created": created,
        }


if __name__ == "__main__":
    migrate(engine)
    print(json.dumps(seed(), ensure_ascii=False))
