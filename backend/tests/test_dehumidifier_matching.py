"""降幅估计纯函数的边界测试：无需数据库。"""
from src.business.dehumidifier import _on_flag, estimate_drops


def _row(sample, room, inside, outside, on):
    return {
        "sample_id": sample, "room": room, "shift_at": "2026-11-25 08:00",
        "inside_rh": inside, "outside_rh": outside, "door_minutes": 10,
        "dehumidifier_on": on,
    }


def test_on_flag_normalisation():
    assert _on_flag("开机") is True
    assert _on_flag("未开机") is False
    assert _on_flag(None) is None
    assert _on_flag("") is None
    assert _on_flag("true") is True
    assert _on_flag("0") is False
    assert _on_flag("随便写") is None


def test_each_shift_used_at_most_once():
    rows = []
    # 三个开机班、两个未开机班，室外相同、库内都在容差内，但只能配成 2 对。
    for i, inside in enumerate([60, 61, 62]):
        rows.append(_row(f"on-{i}", "C01", inside, 70.0, "开机"))
    for i, inside in enumerate([63, 64]):
        rows.append(_row(f"off-{i}", "C01", inside, 70.0, "未开机"))
    info = estimate_drops(rows)["C01"]
    on_used = [pair["on_sample"] for pair in info["pairs"]]
    off_used = [pair["off_sample"] for pair in info["pairs"]]
    assert len(info["pairs"]) == 2
    assert len(on_used) == len(set(on_used))
    assert len(off_used) == len(set(off_used))


def test_blank_on_is_unknown_and_excluded():
    rows = [
        _row("a", "C01", 60, 70, None),
        _row("b", "C01", 61, 70, None),
    ]
    result = estimate_drops(rows)
    assert result == {}


def test_no_close_pair_means_unusable():
    rows = [
        _row("on", "C01", 50, 40, "开机"),
        _row("off", "C01", 80, 90, "未开机"),  # 内外湿度都差很远
    ]
    info = estimate_drops(rows)["C01"]
    assert info["pair_count"] == 0
    assert info["usable"] is False
    assert info["drop_rh"] is None
