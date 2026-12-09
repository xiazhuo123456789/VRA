"""合成视频真值验收。方案 2.x §13.2 / §13.3。

已知动画参数 → 逆向测量 → 误差对比。这是 2.x 的核心验收：
验证的是"测得准不准"，不是"能不能输出文字"。
"""
import json
import os

import pytest

from vra.testing import make_animation_clip
from vra.intake.manager import intake
from vra.analysis.engine import analyze_project
from vra.reverse.engine import reverse_project


def _run(tmp_path, name="anim.mp4", **kw):
    video = str(tmp_path / name)
    truth = make_animation_clip(video, **kw)
    proj = str(tmp_path / "proj")
    intake(video, proj)
    analyze_project(proj, moodreel_repo=None, log=lambda *a: None)
    summary = reverse_project(proj, log=lambda *a: None)
    elements = json.load(open(os.path.join(proj, "reverse", "elements.json")))["elements"]
    anims = json.load(open(os.path.join(proj, "reverse", "animations.json")))["animations"]
    return truth, elements, anims, summary


def _text_element(elements):
    texts = [e for e in elements if e["type"] == "text"]
    assert texts, "未识别出文字元素，实际: %s" % [e["type"] for e in elements]
    # 取生命周期最长/轨迹最多的文字元素
    return max(texts, key=lambda e: len(e["track"]))


def test_synthetic_slide_fade_scale(tmp_path):
    truth, elements, anims, summary = _run(
        tmp_path, enter_duration=0.5, y0=0.85, y1=0.5, opacity0=0.0,
        scale0=0.8, easing="ease_out_cubic")
    t = truth["text_element"]
    e = _text_element(elements)
    a = next(x["animation"] for x in anims if x["element_id"] == e["element_id"])

    # 1) 方向正确
    assert a["direction"] == t["direction"], a
    # 2) 进入时长误差 ≤ 0.2s（首帧检测有透明度阈值延迟）
    assert abs(a["duration"] - t["enter_duration"]) <= 0.2, a["duration"]
    # 3) 终点位置误差 ≤ 0.04（归一化）
    final = e["track"][-1]["position"]
    assert abs(final[1] - t["y_end"]) <= 0.04, final
    assert abs(final[0] - t["x"]) <= 0.04, final
    # 4) 缓动识别为 ease_out 族
    easing = a["slide"]["easing"]
    assert easing["name"].startswith("ease_out"), easing
    # 5) 透明度上升被检出（代理）
    assert "opacity" in a and a["opacity"]["type"] == "fade_in", a
    # 6) 缩放上升被检出（代理）
    assert "scale" in a and a["scale"]["type"] == "scale_in", a
    # 7) 调查循环真实运行且有记录
    assert summary["rounds"] >= 1
    log = json.load(open(os.path.join(str(tmp_path / "proj"), "reverse",
                                    "investigation_log.json")))
    assert log["budget"]["max_rounds"] >= 1


def test_synthetic_linear_easing(tmp_path):
    """线性动画不应被误判为 ease 曲线（允许 linear 或低置信标注）。"""
    truth, elements, anims, _ = _run(
        tmp_path, name="linear.mp4", enter_duration=0.8, easing="linear",
        opacity0=1.0, scale0=1.0)
    e = _text_element(elements)
    a = next(x["animation"] for x in anims if x["element_id"] == e["element_id"])
    assert a["slide"]["easing"]["name"] == "linear", a["slide"]["easing"]


def test_synthetic_static_rect_separate_element(tmp_path):
    """静态图形与运动文字必须分成两个元素。"""
    truth, elements, anims, _ = _run(tmp_path, name="multi.mp4")
    graphics = [e for e in elements if e["type"] != "text"]
    assert graphics, "静态矩形未被识别为独立元素"
    g = max(graphics, key=lambda e: len(e["track"]))
    a = next(x["animation"] for x in anims if x["element_id"] == g["element_id"])
    assert a.get("sustained", {}).get("type") == "static" or \
           a["type"] in ("appear_no_motion", "static"), a


def test_trajectory_error_report(tmp_path):
    """轨迹逐点误差：测量位置 vs 真值曲线，RMSE 记录并可断言。"""
    import numpy as np
    from vra.reverse.animation import EASINGS
    truth, elements, anims, _ = _run(tmp_path, name="traj.mp4", enter_duration=0.6)
    t = truth["text_element"]
    e = _text_element(elements)
    fn = EASINGS[t["easing"]]
    errs = []
    for o in e["track"]:
        u = float(np.clip((o["t"] - t["enter_start"]) / t["enter_duration"], 0, 1))
        y_true = t["y_start"] + (t["y_end"] - t["y_start"]) * float(fn(u))
        errs.append(abs(o["position"][1] - y_true))
    rmse = float(np.sqrt(np.mean(np.square(errs))))
    print("轨迹 RMSE=%.4f（归一化）" % rmse)
    assert rmse < 0.05, rmse