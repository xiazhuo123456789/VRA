"""统一标准镜头表。方案 §5.3。

唯一标准切点来源：优先 moodreel origin 的 origin/shots.json；
moodreel 不可用时用内置检测器（流式帧差）生成。
下游 dossier、关键帧、风格提取、质量评估必须消费统一后的 analysis/shots.json。
活跃区间（shots_active）只是标准表上的筛选结果，不是完整镜头表。
"""

import os

import numpy as np

from .errors import err
from .frames import decode_gray
from .schema import require, write_json


def detect_cuts(times, frames_small, cut_threshold=40.0, min_seg_seconds=0.5):
    """流式帧差切点检测（备用检测器）。返回切点帧索引列表。

    口径与 scripts/probe_video.py 一致：相邻降采样灰度帧的平均绝对差，0-255。
    """
    cuts = []
    prev = None
    last_boundary = 0
    for i in sorted(frames_small):
        f = frames_small[i]
        if prev is not None:
            d = float(np.abs(f - prev).mean())
            t_gap = times[i] - times[last_boundary]
            if d >= cut_threshold and t_gap >= min_seg_seconds:
                cuts.append(i)
                last_boundary = i
        prev = f
    return cuts


def build_shots(times, cuts, duration, time_source, time_base=None, kinds=None):
    """由切点生成标准镜头表。每条含秒、帧号；PTS 可得时补 pts 字段。"""
    bounds = [0] + list(cuts) + [len(times)]
    shots = []
    for k in range(len(bounds) - 1):
        i0, i1 = bounds[k], bounds[k + 1] - 1
        if i1 < i0:
            continue
        t0 = times[i0]
        t1 = times[i1 + 1] if i1 + 1 < len(times) else duration
        sid = "S%03d" % (len(shots) + 1)
        s = {
            "shot_id": sid,
            "start_seconds": round(t0, 3),
            "end_seconds": round(t1, 3),
            "duration_seconds": round(t1 - t0, 3),
            "start_frame": i0,
            "end_frame": i1,
            "time_source": time_source,
            "kind": (kinds or {}).get(sid, "unknown"),
        }
        if time_base:
            from .media import seconds_to_pts
            s["start_pts"] = seconds_to_pts(t0, time_base)
            s["end_pts"] = seconds_to_pts(t1, time_base)
            s["time_base"] = time_base
        shots.append(s)
    if not shots:
        raise err("DECODE_FAILED", "没有解出任何帧")
    return shots


def from_origin(origin_json_path, times, duration, time_base=None):
    """moodreel origin.json → 标准镜头表。边界以 origin 为准。"""
    from .schema import read_json
    data = read_json(origin_json_path)
    raw = data.get("shots") or []
    if not raw:
        raise err("SCHEMA_INVALID", "origin.json 没有 shots")
    shots = []
    kinds = {}
    for i, s in enumerate(raw, 1):
        sid = s.get("name") or "S%03d" % i
        t0, t1 = float(s["t0"]), float(s["t1"])
        i0 = min(range(len(times)), key=lambda k: abs(times[k] - t0))
        i1 = max(i0, min(range(len(times)), key=lambda k: abs(times[k] - t1)) - 1)
        shots.append({
            "shot_id": sid,
            "start_seconds": round(t0, 3),
            "end_seconds": round(t1, 3),
            "duration_seconds": round(t1 - t0, 3),
            "start_frame": i0,
            "end_frame": i1,
            "time_source": "moodreel_origin",
            "kind": s.get("kind", "unknown"),
        })
        kinds[sid] = s.get("kind", "unknown")
    return shots


def validate_shots(shots, duration, tolerance=0.15):
    """镜头表合法性：连续、递增、覆盖全片（允许边界小误差）。"""
    require({"shots": shots}, {"shots": list}, "shots")
    prev_end = 0.0
    for s in shots:
        require(s, {"shot_id": str, "start_seconds": (int, float),
                    "end_seconds": (int, float)}, "shot")
        if s["end_seconds"] <= s["start_seconds"]:
            raise err("SCHEMA_INVALID", "%s 起止时间倒置" % s["shot_id"])
        if abs(s["start_seconds"] - prev_end) > tolerance:
            raise err("SCHEMA_INVALID", "%s 与上一镜不连续（缺口 %.3fs）"
                      % (s["shot_id"], s["start_seconds"] - prev_end))
        prev_end = s["end_seconds"]
    if abs(prev_end - duration) > max(tolerance, duration * 0.02):
        raise err("SCHEMA_INVALID", "镜头表未覆盖全片：表尾 %.3f vs 时长 %.3f" % (prev_end, duration))
    return True


def save_shots(project_dir, shots, meta):
    path = os.path.join(project_dir, "analysis", "shots.json")
    write_json(path, {"schema_version": "1.0", "source": meta.get("source", "fallback_detector"),
                      "time_source": meta.get("time_source"), "shots": shots})
    return path