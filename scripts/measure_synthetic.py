"""合成视频测量误差表生成器。方案 2.x §13 / §21。

生成已知参数的动画 → 逆向测量 → 输出误差表（docs/2.x测量误差表.md）。
用法：python3 scripts/measure_synthetic.py [输出路径]
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

from vra.analysis.engine import analyze_project
from vra.intake.manager import intake
from vra.reverse.animation import EASINGS
from vra.reverse.engine import reverse_project
from vra.schema import read_json
from vra.testing import make_animation_clip

CASES = [
    {"name": "标准进入（位移+淡入+缩放）", "easing": "ease_out_cubic",
     "enter_duration": 0.5, "y0": 0.85, "y1": 0.5, "opacity0": 0.0, "scale0": 0.8},
    {"name": "线性位移", "easing": "linear",
     "enter_duration": 0.8, "y0": 0.85, "y1": 0.5, "opacity0": 1.0, "scale0": 1.0},
    {"name": "ease_in 加速", "easing": "ease_in_quad",
     "enter_duration": 0.6, "y0": 0.8, "y1": 0.45, "opacity0": 1.0, "scale0": 1.0},
    {"name": "快速 ease_out", "easing": "ease_out_quad",
     "enter_duration": 0.4, "y0": 0.9, "y1": 0.5, "opacity0": 0.0, "scale0": 0.9},
]


def measure(case, work):
    video = os.path.join(work, "clip.mp4")
    truth = make_animation_clip(video, **{k: v for k, v in case.items() if k != "name"})
    proj = os.path.join(work, "proj")
    intake(video, proj)
    analyze_project(proj, moodreel_repo=None, log=lambda *a: None)
    reverse_project(proj, log=lambda *a: None)
    elements = read_json(os.path.join(proj, "reverse", "elements.json"))["elements"]
    anims = {a["element_id"]: a["animation"]
             for a in read_json(os.path.join(proj, "reverse", "animations.json"))["animations"]}
    texts = [e for e in elements if e["type"] == "text"]
    e = max(texts, key=lambda x: len(x["track"]))
    a = anims[e["element_id"]]
    t = truth["text_element"]
    fn = EASINGS[t["easing"]]
    errs = []
    for o in e["track"]:
        u = float(np.clip((o["t"] - t["enter_start"]) / t["enter_duration"], 0, 1))
        y_true = t["y_start"] + (t["y_end"] - t["y_start"]) * float(fn(u))
        errs.append(abs(o["position"][1] - y_true))
    rmse = float(np.sqrt(np.mean(np.square(errs))))
    final = e["track"][-1]["position"]
    return {
        "name": case["name"], "easing_true": t["easing"],
        "easing_meas": a.get("slide", {}).get("easing", {}).get("name", "—"),
        "dur_true": t["enter_duration"], "dur_meas": a.get("duration"),
        "dur_err": round(abs(a.get("duration", 0) - t["enter_duration"]), 3),
        "dir_ok": a.get("direction") == t["direction"],
        "pos_err": round(max(abs(final[0] - t["x"]), abs(final[1] - t["y_end"])), 4),
        "traj_rmse": round(rmse, 4),
        "fade_detected": "opacity" in a if t["opacity_from"] < 1 else None,
        "scale_detected": "scale" in a if t["scale_from"] < 1 else None,
    }


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(__file__), "..", "docs", "2.x测量误差表.md")
    rows = []
    for case in CASES:
        with tempfile.TemporaryDirectory() as work:
            rows.append(measure(case, work))
        print("完成：%s" % case["name"])
    lines = ["# 2.x 合成视频测量误差表", "",
             "方法：生成参数完全已知的动画视频（PIL 逐帧 + ffmpeg 编码），",
             "走完整 intake→analyze→reverse 流程测量，与真值对比。",
             "位置/轨迹误差为归一化坐标（0–1）；时长误差单位秒。", "",
             "| 案例 | 真值缓动 | 实测缓动 | 真值时长 | 实测时长 | 时长误差 | 方向 | 终点误差 | 轨迹RMSE | 淡入检出 | 缩放检出 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %s | %.2f | %.3f | %.3f | %s | %.4f | %.4f | %s | %s |" % (
            r["name"], r["easing_true"], r["easing_meas"], r["dur_true"],
            r["dur_meas"] or 0, r["dur_err"], "✓" if r["dir_ok"] else "✗",
            r["pos_err"], r["traj_rmse"],
            "—" if r["fade_detected"] is None else ("✓" if r["fade_detected"] else "✗"),
            "—" if r["scale_detected"] is None else ("✓" if r["scale_detected"] else "✗")))
    lines += ["", "已知测量偏差来源（如实记录）：",
              "- 淡入元素首帧检测有透明度阈值延迟（对比度>25 才可见），实测进入时长偏短；",
              "- 进入结束点按位置/缩放/透明度稳定判定，比真值结束略早；",
              "- scale/opacity 为面积与对比度代理，非工程原值；",
              "- 缓动为候选曲线拟合，报告 RMSE 与置信度，不伪造工程参数。"]
    with open(out, "w", encoding="utf-8") as fp:
        fp.write("\n".join(lines))
    print("已写入 %s" % out)


if __name__ == "__main__":
    main()