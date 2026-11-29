"""Reproduce six underground rooms over a continuous November shift log.

数据构造刻意保留可审计的「开机/未开机对照对」：每间库房有若干组成对班次，同组的
室外湿度与自然库内湿度取相同基线，仅其中一班实际开机（库内观测再减除湿量），因此
配对算法还原出的降幅就等于该移动除湿机的真实除湿能力。最后两班全部未开机，供下一
班的未开机预测使用。
"""

from datetime import datetime, timedelta
from math import sin
from random import Random

PAIR_GROUPS = 7
FILLER_BEFORE = 4
SHIFTS = 41  # 4 个填充 + 7 组 ×5 + 收尾 2


def _door(door_average, stamp, rng):
    return max(0, door_average + (8 if stamp.hour == 8 else -4) + rng.gauss(0, 5))


def demo_rows() -> list[dict]:
    rng = Random(77208)
    starting = datetime(2026, 11, 12, 0, 0)
    rooms = (
        ("C01 票证盒架", 53, 12, 51),
        ("C02 地图长卷", 65, 23, 56),
        ("C03 套片抽屉", 54, 10, 50),
        ("C04 海报平柜", 58, 19, 52),
        ("C05 装订纸样", 52, 7, 50),
        ("C06 包装底片", 49, 5, 43),
    )
    stamps = [starting + timedelta(hours=8 * phase) for phase in range(SHIFTS)]
    outdoors = [62 + 13 * sin(phase / 3.7) + rng.gauss(0, 2.5) for phase in range(SHIFTS)]
    effect = {room: round(rng.uniform(5.0, 8.0), 2) for room, *_ in rooms}
    # 每房设计对照对呈现的观测降幅（百分点），略有差异但都稳定为正且在内湿度容差内。
    visible_drop = {room: round(rng.uniform(3.5, 5.0), 2) for room, *_ in rooms}

    # 每组占 5 个班，第 1 班为未开机对照、第 2 班实际开机，其余为填充未开机班。
    pair_slots = []
    cursor = FILLER_BEFORE
    for _ in range(PAIR_GROUPS):
        pair_slots.append((cursor, cursor + 1))  # (off_phase, on_phase)
        cursor += 5

    rows = []
    for room_number, (room, initial, door_average, base) in enumerate(rooms, 1):
        natural = []
        last = float(initial)
        for phase, stamp in enumerate(stamps):
            natural.append(last)
            door = _door(door_average, stamp, rng)
            cycle = {0: 0.8, 8: 1.2, 16: -1.5}[stamp.hour]
            last = (
                0.75 * last + 0.25 * base + 0.18 * (outdoors[phase] - 60)
                + 0.18 * door + cycle + rng.gauss(0, 0.72)
            )

        powered_phases = set()
        for off_phase, on_phase in pair_slots:
            powered_phases.add(on_phase)
            # 让对照班与开机班观测值保持一个稳定的正降幅（该房 visible_drop），且二者
            # 距离最小、室外相同，配对时最先锁定；游移填充班自然漂移更大，不会抢占配对。
            # 开机观测 = 自然_on − 除湿量；对照观测 = 自然_off。
            natural[off_phase] = natural[on_phase] - effect[room] + visible_drop[room]
            outdoors[off_phase] = outdoors[on_phase]

        for phase, stamp in enumerate(stamps):
            powered = phase in powered_phases
            door = _door(door_average, stamp, rng)
            if phase == SHIFTS - 1 and room_number == 2:
                door = 42
            if phase == SHIFTS - 1 and room_number == 6:
                door = 4
            observed = natural[phase] - effect[room] if powered else natural[phase]
            rows.append({
                "sample_id": f"CQ-{room_number:02d}-{phase + 1:02d}",
                "room": room,
                "shift_at": stamp.strftime("%Y-%m-%d %H:%M"),
                "inside_rh": round(observed, 2),
                "outside_rh": round(outdoors[phase], 2),
                "door_minutes": round(door, 2),
                "dehumidifier_on": "开机" if powered else "未开机",
            })
    rows.sort(key=lambda row: (row["shift_at"], row["sample_id"]))
    return rows
