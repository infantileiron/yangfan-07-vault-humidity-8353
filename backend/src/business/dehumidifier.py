"""估计每间库房启用移动除湿机后的相对湿度降幅。

口径（题面）：
- 班簿记实际开机：dehumidifier_on 为真表示本班开机，为假表示未开机，空白（None）未知、不参与。
- 同一库房内，找「库内外相对湿度相近」的开机班与未开机班配对，用未开机班库内湿度减开机班
  库内湿度作为这一对的降幅（开机后能降多少个百分点）。
- 每个班次最多参与一次配对（二分图匹配），避免同一条读数被反复使用。
- 多对结果汇总为该库房的代表性降幅（中位数），并保留配对明细供签交页核对。
"""

from statistics import median

# 库内、库外湿度都在该容差（百分点）内才算「相近」。
DEFAULT_INSIDE_TOLERANCE = 6.0
DEFAULT_OUTSIDE_TOLERANCE = 0.5


def _on_flag(value):
    """把班簿里的开机标记归一化为 True / False / None(未知)。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("", "na", "n/a", "null", "none", "未知", "空白"):
        return None
    if text in ("1", "true", "yes", "y", "on", "是", "开", "开机"):
        return True
    if text in ("0", "false", "no", "n", "off", "否", "关", "未开", "未开机"):
        return False
    return None


def _build_shifts(rows):
    """按库房聚合为带开机标记的班次序列。"""
    rooms = {}
    for row in rows:
        flag = _on_flag(row.get("dehumidifier_on"))
        if flag is None:
            continue  # 空白=未知，不参与配对
        room = row["room"]
        rooms.setdefault(room, []).append({
            "sample_id": row["sample_id"],
            "shift_at": row["shift_at"],
            "inside_rh": float(row["inside_rh"]),
            "outside_rh": float(row["outside_rh"]),
            "on": flag,
        })
    for shifts in rooms.values():
        shifts.sort(key=lambda item: item["shift_at"])
    return rooms


def _close_enough(on_shift, off_shift, inside_tol, outside_tol):
    return (
        abs(on_shift["inside_rh"] - off_shift["inside_rh"]) <= inside_tol
        and abs(on_shift["outside_rh"] - off_shift["outside_rh"]) <= outside_tol
    )


def _match_room(shifts, inside_tol, outside_tol):
    """单个库房内的开机/未开机二分图贪心匹配，每班最多配一次。

    优先配「室外湿度最接近、其次库内湿度最接近」的组合：室外条件相同是题面
    「内外湿度相近」里更硬的约束，先锁定它能避免自然漂移的游移班抢占设计对照。
    """
    on_shifts = [item for item in shifts if item["on"]]
    off_shifts = [item for item in shifts if not item["on"]]
    candidates = []
    for on_shift in on_shifts:
        for off_shift in off_shifts:
            if _close_enough(on_shift, off_shift, inside_tol, outside_tol):
                out_distance = abs(on_shift["outside_rh"] - off_shift["outside_rh"])
                in_distance = abs(on_shift["inside_rh"] - off_shift["inside_rh"])
                candidates.append((out_distance, in_distance, on_shift["sample_id"], off_shift["sample_id"]))
    candidates.sort(key=lambda quadruple: (quadruple[0], quadruple[1], quadruple[2], quadruple[3]))

    used_on, used_off, pairs = set(), set(), []
    index = {item["sample_id"]: item for item in shifts}
    for _, _, on_id, off_id in candidates:
        if on_id in used_on or off_id in used_off:
            continue
        on_shift, off_shift = index[on_id], index[off_id]
        drop = round(off_shift["inside_rh"] - on_shift["inside_rh"], 2)
        pairs.append({
            "on_sample": on_id,
            "off_sample": off_id,
            "shift_at": on_shift["shift_at"],
            "on_inside_rh": on_shift["inside_rh"],
            "off_inside_rh": off_shift["inside_rh"],
            "outside_rh": on_shift["outside_rh"],
            "drop_rh": drop,
        })
        used_on.add(on_id)
        used_off.add(off_id)
    return pairs


def estimate_drops(
    rows,
    inside_tol: float = DEFAULT_INSIDE_TOLERANCE,
    outside_tol: float = DEFAULT_OUTSIDE_TOLERANCE,
) -> dict:
    """返回每库房降幅估计与配对明细。

    结构：{ room: {drop_rh, pair_count, pairs, on_shifts, off_shifts, usable} }
    没有可配对样本的库房 usable=False、drop_rh=None，派机时不承诺降幅。
    """
    rooms = _build_shifts(rows)
    result = {}
    for room, shifts in rooms.items():
        on_count = sum(1 for item in shifts if item["on"])
        off_count = len(shifts) - on_count
        pairs = _match_room(shifts, inside_tol, outside_tol)
        drops = [pair["drop_rh"] for pair in pairs]
        # 降幅理论上应非负；个别噪声对子若为负，中位数仍稳健，但保留原值便于审计。
        representative = round(float(median(drops)), 2) if drops else None
        result[room] = {
            "room": room,
            "drop_rh": representative,
            "pair_count": len(pairs),
            "pairs": pairs,
            "on_shifts": on_count,
            "off_shifts": off_count,
            "usable": bool(pairs) and representative is not None and representative > 0,
        }
    return result


def format_pairs(drop_info):
    """供前端/审计阅读的简短配对说明。"""
    lines = []
    for room, info in drop_info.items():
        if not info["pairs"]:
            lines.append(f"{room}：无相近的开机/未开机配对，降幅未知。")
            continue
        lines.append(
            f"{room}：{info['pair_count']} 对，估计降幅 {info['drop_rh']} 个百分点（开机班 {info['on_shifts']}、未开机班 {info['off_shifts']}）。"
        )
    return lines


__all__ = ["estimate_drops", "format_pairs", "TIME_FORMAT"]
