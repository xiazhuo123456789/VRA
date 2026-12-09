"""帧解码与关键帧提取。方案 §5.5。

- 流式解码，内存只跟单帧大小有关。
- 关键帧结合镜头边界、镜头中部、显著视觉变化选帧，不盲目按固定秒数抽。
- 每帧记录真实时间戳与抽帧参数，可追溯。
"""

import os
import shutil
import subprocess

import numpy as np

from .errors import err
from .schema import write_json


def decode_gray(path, width, height=None, meta=None, timeout=3600):
    """逐帧流式解码成降采样灰度图。yield (index, ndarray[float32])。"""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise err("TOOL_MISSING", "找不到 ffmpeg")
    if height is None:
        if meta is None:
            from .media import probe
            meta, _ = probe(path)
        v = meta["video"]
        height = max(2, int(round(v["height"] / v["width"] * width / 2.0)) * 2)
    cmd = [exe, "-v", "error", "-i", path,
           "-vf", "scale=%d:%d:flags=area" % (width, height),
           "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         bufsize=width * height * 8)
    size = width * height
    idx = 0
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield idx, np.frombuffer(buf, dtype=np.uint8).astype(np.float32).reshape(height, width)
            idx += 1
    finally:
        p.stdout.close()
        p.wait()


def grab_frame(path, t, out_path, width=None, timeout=120):
    """按秒精确抽一帧存 JPG。保留原视频时间戳语义（-ss 在 -i 后，精确但慢，短片段可接受）。"""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise err("TOOL_MISSING", "找不到 ffmpeg")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    vf = "scale=%d:-2" % width if width else "null"
    cmd = [exe, "-v", "error", "-ss", "%.3f" % t, "-i", path,
           "-frames:v", "1", "-vf", vf, "-q:v", "2", out_path, "-y"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0 or not os.path.isfile(out_path):
        raise err("DECODE_FAILED", "抽帧失败 t=%.3f: %s" % (t, (r.stderr or "")[:300]))
    return out_path


def pick_keyframes(shots, times, frames_small, max_per_shot=3):
    """选帧策略：每镜首帧、中帧，加上段内帧差峰值帧（显著变化）。

    frames_small: {frame_index: ndarray} 已缓存的降采样帧。
    返回 [{shot_id, t, frame_index, reason}]。
    """
    picks = []
    n = len(times)
    for s in shots:
        i0 = min(range(n), key=lambda i: abs(times[i] - s["start_seconds"])) if n else 0
        i1 = min(range(n), key=lambda i: abs(times[i] - s["end_seconds"])) if n else 0
        i1 = max(i0, i1 - 1)
        cand = {i0: "shot_start", (i0 + i1) // 2: "shot_middle"}
        # 段内显著变化：相邻帧差最大的那一帧
        best_d, best_i = -1.0, None
        for i in range(i0 + 1, i1 + 1):
            a, b = frames_small.get(i - 1), frames_small.get(i)
            if a is None or b is None:
                continue
            d = float(np.abs(a - b).mean())
            if d > best_d:
                best_d, best_i = d, i
        if best_i is not None and best_d > 10.0 and best_i not in cand:
            cand[best_i] = "visual_change"
        for i, reason in list(cand.items())[:max_per_shot]:
            picks.append({"shot_id": s["shot_id"], "t": round(times[i], 3),
                          "frame_index": i, "reason": reason})
    return picks


def extract_keyframes(video, shots, times, frames_small, out_dir, width=640):
    """落盘关键帧 + keyframes.json 索引。低分辨率代理供模型分析，原尺寸帧按需保留。"""
    os.makedirs(out_dir, exist_ok=True)
    picks = pick_keyframes(shots, times, frames_small)
    index = []
    for k in picks:
        name = "%s_%.3f_%s.jpg" % (k["shot_id"], k["t"], k["reason"])
        fp = os.path.join(out_dir, name)
        if not os.path.isfile(fp):
            grab_frame(video, k["t"], fp, width=width)
        index.append(dict(k, path=os.path.relpath(fp, os.path.dirname(out_dir))))
    write_json(os.path.join(out_dir, "keyframes.json"), {
        "params": {"width": width, "strategy": "boundary+middle+visual_change"},
        "frames": index,
    })
    return index