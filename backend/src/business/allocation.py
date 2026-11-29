"""派机计划：按未开机预测与估计降幅分配有限的移动除湿机。

目标（题面）：移动除湿机不够借，优先留给「开机后能降到湿度线以下」的库房，
让尽可能多的超湿库房达标。每台机器同一时间只借给一间库房。
"""

from collections import defaultdict

from src.business.dehumidifier import _on_flag

RECENT_UNPOWERED = 3  # 无计算单时，用最近几个未开机班的库内湿度均值做朴素预测。


def unpowered_forecast(rows: list[dict], recent: int = RECENT_UNPOWERED) -> dict:
    """没有预测计算单时的兜底：取每库房最近若干「未开机」班的库内湿度均值。

    开机班的读数已经受设备影响，不能代表不开机的自然走势，故只取未开机班。
    """
    grouped = defaultdict(list)
    for row in rows:
        if _on_flag(row.get("dehumidifier_on")) is False:
            grouped[row["room"]].append((row["shift_at"], float(row["inside_rh"])))
    forecast = {}
    for room, series in grouped.items():
        series.sort(key=lambda item: item[0])
        values = [value for _, value in series[-recent:]]
        if values:
            forecast[room] = round(sum(values) / len(values), 2)
    return forecast


def build_plan(forecast: dict, drops: dict, threshold: float, free_machines: list[dict]) -> dict:
    """生成逐房派机安排。

    forecast: {room: 未开机预测湿度 %}
    drops:    estimate_drops() 的结果，含每房 drop_rh
    free_machines: 空闲可借机器列表 [{id, code, name}]，报修/已借出不在其中
    """
    machine_pool = sorted(free_machines, key=lambda machine: machine["code"])
    plan_rows = []
    for room, predicted in sorted(forecast.items()):
        info = drops.get(room, {})
        drop = info.get("drop_rh")
        excess = round(predicted - threshold, 2)
        expected = round(predicted - drop, 2) if drop is not None else None
        plan_rows.append({
            "room": room,
            "forecast_rh": predicted,
            "threshold": threshold,
            "excess_rh": excess,
            "drop_rh": drop,
            "expected_with_machine": expected,
            "pair_count": info.get("pair_count", 0),
            "over_limit": excess >= 0,
            # 只有降幅已知、且开机后能压到线以下的超湿房，机器才「有效」。
            "machine_effective": bool(excess >= 0 and drop is not None and expected is not None and expected < threshold),
            "machine_id": None,
            "machine_code": None,
            "status": "compliant",
        })

    # 有效房间：开机后达标余量越大越稳妥，优先派机；余量相同按房名保证确定性。
    effective = [row for row in plan_rows if row["machine_effective"]]
    effective.sort(key=lambda row: (-(threshold - row["expected_with_machine"]), row["room"]))

    assigned = 0
    for row in effective:
        if assigned >= len(machine_pool):
            row["status"] = "waiting"  # 机器有效但暂无空闲机
            continue
        machine = machine_pool[assigned]
        row["machine_id"] = machine["id"]
        row["machine_code"] = machine["code"]
        row["status"] = "planned"
        assigned += 1

    for row in plan_rows:
        if row["status"] == "compliant":
            if row["over_limit"]:
                # 超湿但机器无法保证压到线下（降幅未知或不足）：不浪费机器。
                row["status"] = "ineffective"
            else:
                row["status"] = "compliant"

    summary = {
        "rooms": len(plan_rows),
        "over_limit": sum(row["over_limit"] for row in plan_rows),
        "planned": sum(row["status"] == "planned" for row in plan_rows),
        "waiting": sum(row["status"] == "waiting" for row in plan_rows),
        "ineffective": sum(row["status"] == "ineffective" for row in plan_rows),
        "free_machines": len(machine_pool),
        "assigned_machines": assigned,
    }
    return {"rows": plan_rows, "summary": summary}


def forecast_from_run(run) -> dict:
    """从成功计算单的结果取每房未开机预测湿度。"""
    return {row["room"]: float(row["forecast_rh"]) for row in run.result["rows"]}
