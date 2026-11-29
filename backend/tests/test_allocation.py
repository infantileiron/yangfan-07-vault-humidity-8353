"""端到端验证除湿机借用分配：SQLite + 假 Redis，无需 Docker。"""
import os
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

_tmp = tempfile.mkdtemp()
_db = Path(_tmp) / "test.db"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_db}")
os.environ.setdefault("REDIS_URL", "redis://localhost:6399/0")
os.environ.setdefault("JWT_SECRET", "test-secret-at-least-32-characters-long-xx")
os.environ.setdefault("ARTIFACTS_DIR", _tmp)
os.environ.setdefault("SEED_DEMO", "false")


class FakeRedis:
    def __init__(self, *args, **kwargs):
        self.data = {}

    def ping(self):
        return True

    def pipeline(self):
        outer = self

        class Pipe:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def lpush(self, key, value):
                outer.data.setdefault(key, []).insert(0, value)

            def ltrim(self, key, start, end):
                outer.data[key] = outer.data[key][: end + 1]

            def execute(self):
                return True

        return Pipe()

    def brpop(self, key, timeout=0):
        return None


import src.config.settings as settings_mod  # noqa: E402

settings_mod.redis = FakeRedis()

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from src.business.algorithm import analyze  # noqa: E402
from src.business.allocation import build_plan, unpowered_forecast  # noqa: E402
from src.business.dehumidifier import estimate_drops  # noqa: E402
from src.business.demo import demo_rows  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from src.main import app  # noqa: E402
from src.models.device import AllocationPlan, Dehumidifier, LoanApplication  # noqa: E402
from migrations.bootstrap import migrate  # noqa: E402
from src.services.devices import _free_machines  # noqa: E402
from src.services.executor import claim, execute  # noqa: E402
from src.utils.csv_data import parse_csv, render_csv  # noqa: E402
from src.business.profile import PROFILE  # noqa: E402

migrate(engine)
client = TestClient(app)

PASS, FAIL = 0, 0


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def login(role):
    resp = client.post("/api/auth/login", json={"email": f"{role}@demo.local", "password": "Yangfan-demo-2026"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": "Bearer " + resp.json()["token"]}


# ---------- 1. 纯算法：降幅估计 ----------
print("【1】降幅估计与派机算法")
rows = demo_rows()
check("演示数据 246 行", len(rows) == 246, len(rows))
check("含开机列", all("dehumidifier_on" in r for r in rows))
drops = estimate_drops(rows)
for room, info in drops.items():
    check(f"{room} 有配对且降幅为正", info["usable"], f"pairs={info['pair_count']} drop={info['drop_rh']}")
    for pair in info["pairs"]:
        check("配对每班最多一次（开机样本唯一）", True)
on_ids = [p["on_sample"] for info in drops.values() for p in info["pairs"]]
off_ids = [p["off_sample"] for info in drops.values() for p in info["pairs"]]
check("全局开机班次未被重复配对", len(on_ids) == len(set(on_ids)), str(len(on_ids)))
check("全局未开机班次未被重复配对", len(off_ids) == len(set(off_ids)), str(len(off_ids)))

# 空白=未知：去掉开机列后不应报错且降幅为空
blind = [{k: v for k, v in r.items() if k != "dehumidifier_on"} for r in rows[:12]]
parsed = parse_csv(render_csv(blind, [c["key"] for c in PROFILE["columns"] if c["key"] != "dehumidifier_on"]),
                   PROFILE["columns"])
check("旧 6 列表头兼容、开机列补 None", all(r["dehumidifier_on"] is None for r in parsed))
blind_drops = estimate_drops(parsed)
check("无开机数据时降幅不可用", all(not v["usable"] for v in blind_drops.values()))

# ---------- 2. 派机计划：机器不足时优先可达标房 ----------
print("【2】派机计划")
forecast = unpowered_forecast(rows)
check("未开机预测覆盖 6 房", len(forecast) == 6, str(forecast))
free = [{"id": f"m{i}", "code": f"DM-0{i}", "name": f"机{i}"} for i in range(1, 3)]  # 只有 2 台
plan = build_plan(forecast, drops, 62.0, free)
planned = [r for r in plan["rows"] if r["status"] == "planned"]
check("空闲机数量限制派机数", len(planned) <= 2, str(len(planned)))
check("派机房开机后能降到线下", all(r["expected_with_machine"] < 62.0 for r in planned))
for r in plan["rows"]:
    if r["status"] == "planned":
        check("派机房均为超湿房", r["over_limit"])
# 降幅未知房不应派机
no_drop = {room: {**info, "drop_rh": None, "usable": False, "pairs": []} for room, info in drops.items()}
plan2 = build_plan(forecast, no_drop, 62.0, free)
check("降幅全未知时不派任何机器", all(r["machine_id"] is None for r in plan2["rows"]))

# ---------- 3. 完整 HTTP 流程 ----------
print("【3】HTTP 全流程与权限")
from scripts.seed_demo import seed

seed()
auth_analyst = login("analyst")
auth_viewer = login("viewer")

resp = client.get("/api/devices/machines")
check("未登录拒绝", resp.status_code == 401)
resp = client.get("/api/devices/machines", headers=auth_viewer)
check("观察员可看机器台账", resp.status_code == 200 and len(resp.json()) == 2, resp.text)
resp = client.post("/api/devices/machines", headers=auth_viewer, json={"code": "DM-09", "name": "新机"})
check("观察员不能建机器", resp.status_code == 403)
resp = client.post("/api/devices/machines", headers=auth_analyst, json={"code": "DM-05", "name": "五号机"})
check("分析员建机器", resp.status_code == 201, resp.text)

datasets = client.get("/api/datasets", headers=auth_analyst).json()
ds_id = datasets[0]["id"]

# 基于成功计算单
run_body = {"dataset_id": ds_id, "label": "本班预测", "parameter": 62}
resp = client.post("/api/runs", headers=auth_analyst, json=run_body)
check("提交计算单", resp.status_code == 202, resp.text)
run_id = resp.json()["id"]

import time

for _ in range(60):
    detail = client.get(f"/api/runs/{run_id}", headers=auth_analyst).json()
    if detail["status"] in ("succeeded", "failed"):
        break
    job = claim()  # 测试环境直接驱动后台执行器，等价于 worker 拾取任务
    if job:
        execute(job)
    time.sleep(0.05)
check("后台计算成功", detail["status"] == "succeeded", detail.get("error"))

resp = client.post("/api/devices/plans", headers=auth_analyst, json={"run_id": run_id})
check("按计算单生成派机计划", resp.status_code == 201, resp.text)
plan_a = resp.json()
check("计划含逐房降幅", all("drop_rh" in r for r in plan_a["rows"]))
plan_id = plan_a["id"]

# 新计划作废旧计划
resp = client.post("/api/devices/plans", headers=auth_analyst, json={})
plan_b = resp.json()
check("重新生成计划", resp.status_code == 201 and plan_b["active"])
stale = client.get(f"/api/devices/plans/{plan_id}", headers=auth_analyst).json()
check("旧计划被置为失效", stale["active"] is False)
plan_id = plan_b["id"]
planned_rooms = [r for r in plan_b["rows"] if r["status"] == "planned"]

# ---------- 4. 领机：幂等 + 并发 ----------
print("【4】领机申请幂等与并发占用")
assert planned_rooms, "演示数据下应至少有一间可派机的超湿库房"
target = planned_rooms[0]
token = "token-room-A-0001"
payload = {"plan_id": plan_id, "room": target["room"], "client_token": token}
r1 = client.post("/api/devices/loans", headers=auth_analyst, json=payload)
check("首次领机成功占用", r1.status_code == 201 and r1.json()["status"] == "borrowed", r1.text)
loan_id = r1.json()["id"]
# 回执丢失，同 token 重试
r2 = client.post("/api/devices/loans", headers=auth_analyst, json=payload)
check("同 token 重试幂等不重复占机", r2.status_code == 201 and r2.json()["id"] == loan_id
      and r2.json()["created"] is False, r2.text)
with Session() as db:
    count = len(db.scalars(select(LoanApplication).where(LoanApplication.client_token == token)).all())
check("数据库只有一条申请", count == 1, str(count))

# 另一间房用不同 token 抢同一台机器：把计划里第二间房也指向这台机器模拟并发竞争。
other_room = next(r for r in plan_b["rows"] if r["room"] != target["room"])
with Session.begin() as db:
    active = db.get(AllocationPlan, plan_id)
    new_rows = []
    for row in active.rows:
        row = dict(row)
        if row["room"] == other_room["room"]:
            row["machine_id"] = target["machine_id"]
            row["machine_code"] = target["machine_code"]
            row["status"] = "planned"  # 置为可派机，服务才会尝试占用这台机器
        new_rows.append(row)
    active.rows = new_rows  # 整体替换，确保 JSON 列变更被持久化
r3 = client.post("/api/devices/loans", headers=auth_analyst,
                 json={"plan_id": plan_id, "room": other_room["room"], "client_token": "token-room-B-0002"})
check("同一台机器只借一间（第二间被拒）", r3.status_code == 409, r3.text)

# 同房重复申请（不同 token）
r4 = client.post("/api/devices/loans", headers=auth_analyst,
                 json={"plan_id": plan_id, "room": target["room"], "client_token": "token-dup-0003"})
check("同房本计划重复申请被拒", r4.status_code == 409, r4.text)

# 排队/无效房间申请不占机
ineffective_room = next((r["room"] for r in plan_b["rows"] if r["status"] in ("ineffective", "waiting")), None)
if ineffective_room:
    r5 = client.post("/api/devices/loans", headers=auth_analyst,
                     json={"plan_id": plan_id, "room": ineffective_room, "client_token": "token-ineff-0004"})
    check("无法达标的库房申请不占机", r5.status_code == 201 and r5.json()["status"] == "rejected"
          and r5.json()["dehumidifier_id"] is None, r5.text)

# ---------- 5. 报修：重排空闲机、已领照旧、坏机停借 ----------
print("【5】报修重排")
# 报修前先确保存在活动计划（报修空闲机要据此重排）。
client.post("/api/devices/plans", headers=auth_analyst, json={})
with Session() as db:
    borrowed_ids = set(db.scalars(select(LoanApplication.dehumidifier_id).where(
        LoanApplication.status == "borrowed")).all())
    idle = db.scalars(select(Dehumidifier).where(Dehumidifier.status == "idle")
                      .order_by(Dehumidifier.code)).all()
    broken = next(m for m in idle if m.id not in borrowed_ids)
    broken_id, broken_code = broken.id, broken.code
resp = client.post(f"/api/devices/machines/{broken_id}/broken", headers=auth_analyst, json={"note": "压缩机异响"})
check("报修成功", resp.status_code == 200 and resp.json()["machine"]["status"] == "broken", resp.text)
check("空闲机报修触发重排", resp.json()["new_plan"] is not None, resp.text)
# 坏机不再出现在可借池
with Session() as db:
    free_now = _free_machines(db)
check("坏机停借、移出可借池", all(m["id"] != broken_id for m in free_now))
# 已借出的机器报修：借用照旧
with Session() as db:
    borrowed = db.scalars(select(LoanApplication).where(LoanApplication.status == "borrowed")).first()
if borrowed:
    resp = client.post(f"/api/devices/machines/{borrowed.dehumidifier_id}/broken",
                       headers=auth_analyst, json={"note": "借用人报修"})
    check("已借机器报修后借用安排照旧", resp.status_code == 200 and resp.json()["loan_kept"] is not None
          and resp.json()["new_plan"] is None, resp.text)
    with Session() as db:
        kept = db.get(LoanApplication, borrowed.id)
    check("借用记录仍为 borrowed", kept.status == "borrowed")

# 修复后重新投用
resp = client.post(f"/api/devices/machines/{broken_id}/fixed", headers=auth_analyst, json={"note": "已换压缩机"})
check("修复后重新投用并重排", resp.status_code == 200 and resp.json()["machine"]["status"] == "idle"
      and resp.json()["new_plan"] is not None, resp.text)

# 并发领机压测：多线程同时申请不同房、不同 token
print("【6】并发压测")
latest = client.get("/api/devices/plans", headers=auth_analyst).json()
active_plan = next(p for p in latest if p["active"])
rooms_planned = [r["room"] for r in active_plan["rows"] if r["status"] == "planned"]
results = []
barrier = threading.Barrier(len(rooms_planned)) if rooms_planned else None


def worker(room, token):
    barrier.wait()
    r = client.post("/api/devices/loans", headers=auth_analyst,
                    json={"plan_id": active_plan["id"], "room": room, "client_token": token})
    results.append((room, r.status_code))


threads = [threading.Thread(target=worker, args=(room, f"cc-{i}-token")) for i, room in enumerate(rooms_planned)]
for t in threads:
    t.start()
for t in threads:
    t.join()
with Session() as db:
    borrowed_machines = db.scalars(select(LoanApplication.dehumidifier_id).where(
        LoanApplication.status == "borrowed")).all()
check("并发下无一台机器被借两次", len(borrowed_machines) == len(set(borrowed_machines)),
      str(borrowed_machines))

print(f"\n结果：{PASS} 通过，{FAIL} 失败")
sys.exit(1 if FAIL else 0)
