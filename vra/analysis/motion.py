"""动效与运镜分析。方案 §6.6。

- 元素运动：按像素时间标准差算区域运动面积，不用全画面平均帧差（会被稀释）。
- 运镜：相邻降采样帧相位相关估全局位移。真实摄影机运动 / 后期整体运动无法区分时注明。
- 缓动曲线测不准就标 estimated，不伪造精确参数。
"""

import numpy as np


def shot_motion_stats(frames_small, shot, motion_th=8.0, static_th=1.0, grid=4):
    """单镜运动统计。frames_small: {i: uint8 ndarray}。"""
    idxs = [i for i in range(shot["start_frame"], shot["end_frame"] + 1) if i in frames_small]
    if len(idxs) < 2:
        return {"shot_id": shot["shot_id"], "frames_used": len(idxs),
                "static_ratio": 100.0, "motion_area_ratio": 0.0,
                "evidence_level": "observed", "note": "帧数不足"}
    stack = np.stack([frames_small[i].astype(np.float32) for i in idxs])
    std = stack.std(axis=0)
    motion_area = float((std > motion_th).mean())
    diffs = np.abs(np.diff(stack, axis=0)).mean(axis=(1, 2))
    static_ratio = float((diffs < static_th).mean())
    h, w = std.shape
    gh, gw = max(1, h // grid), max(1, w // grid)
    region_grid = []
    for r in range(grid):
        row = []
        for c in range(grid):
            block = std[r * gh:(r + 1) * gh, c * gw:(c + 1) * gw]
            row.append(round(float((block > motion_th).mean()), 3))
        region_grid.append(row)
    # 运动峰值时刻（帧差最大的相邻对）
    k = int(np.argmax(diffs))
    return {
        "shot_id": shot["shot_id"],
        "frames_used": len(idxs),
        "static_ratio": round(static_ratio * 100, 1),
        "motion_area_ratio": round(motion_area * 100, 1),
        "peak_diff": round(float(diffs.max()), 2),
        "median_diff": round(float(np.median(diffs)), 3),
        "peak_motion_frame": idxs[k + 1],
        "region_motion_grid": region_grid,
        "is_mostly_static": bool(static_ratio > 0.9),
        "evidence_level": "observed",
    }


def _phase_corr(a, b):
    """相位相关估全局平移 (dy, dx)。亚像素不做，误差 ±1 像素注明。"""
    fa = np.fft.fft2(a - a.mean())
    fb = np.fft.fft2(b - b.mean())
    cross = fa * np.conj(fb)
    mag = np.abs(cross)
    mag[mag == 0] = 1e-9
    corr = np.fft.ifft2(cross / mag).real
    peak = np.unravel_index(np.argmax(corr), corr.shape)
    h, w = a.shape
    dy = peak[0] if peak[0] <= h // 2 else peak[0] - h
    dx = peak[1] if peak[1] <= w // 2 else peak[1] - w
    strength = float(corr.max())
    return dy, dx, strength


def camera_motion(times, frames_small, shot, stride=3, min_shift_px=1.0):
    """单镜运镜：全局位移序列 → 静止 / 平移方向 / 速度。

    输出为估计值：降采样尺度上的像素位移，换算回原尺寸需乘缩放系数。
    """
    idxs = [i for i in range(shot["start_frame"], shot["end_frame"] + 1)
            if i in frames_small][::stride]
    if len(idxs) < 3:
        return {"shot_id": shot["shot_id"], "type": "unknown",
                "evidence_level": "pending", "note": "采样帧不足"}
    dys, dxs, ts = [], [], []
    for a, b in zip(idxs[:-1], idxs[1:]):
        fa, fb = frames_small[a].astype(np.float32), frames_small[b].astype(np.float32)
        dy, dx, strength = _phase_corr(fa, fb)
        if strength < 0.02:  # 相关性太弱，多半是硬切或全画面变化
            continue
        dt = times[b] - times[a]
        if dt <= 0:
            continue
        dys.append(dy / dt)
        dxs.append(dx / dt)
        ts.append(times[a])
    if not dys:
        return {"shot_id": shot["shot_id"], "type": "unknown",
                "evidence_level": "pending", "note": "相关性不足，无法估计"}
    mdx, mdy = float(np.median(dxs)), float(np.median(dys))
    speed = float(np.hypot(mdx, mdy))
    small_h = next(iter(frames_small.values())).shape[0]
    if speed < min_shift_px:
        mtype = "static"
    elif abs(mdx) > abs(mdy) * 2:
        mtype = "pan_left" if mdx > 0 else "pan_right"
    elif abs(mdy) > abs(mdx) * 2:
        mtype = "tilt_up" if mdy > 0 else "tilt_down"
    else:
        mtype = "diagonal"
    consistency = float(np.mean(np.hypot(np.array(dxs) - mdx, np.array(dys) - mdy) < max(1.0, speed)))
    return {
        "shot_id": shot["shot_id"],
        "type": mtype,
        "speed_px_per_sec_downscaled": round(speed, 2),
        "sample_height": small_h,
        "direction_consistency": round(consistency, 2),
        "samples": len(dys),
        "evidence_level": "observed" if consistency > 0.6 else "derived",
        "note": "位移为降采样尺度估计（±1px）；摄影机运动与后期整体运动未区分",
    }


def easing_hint(frames_small, shot, times):
    """缓动特征粗判：运动量随时间的形状。只给定性结论，标 estimated。"""
    idxs = [i for i in range(shot["start_frame"], shot["end_frame"] + 1) if i in frames_small]
    if len(idxs) < 6:
        return {"value": "unknown", "evidence_level": "pending"}
    diffs = []
    for a, b in zip(idxs[:-1], idxs[1:]):
        fa, fb = frames_small[a].astype(np.float32), frames_small[b].astype(np.float32)
        diffs.append(float(np.abs(fa - fb).mean()))
    diffs = np.array(diffs)
    if diffs.max() < 0.5:
        return {"value": "none", "evidence_level": "estimated"}
    n = len(diffs)
    head, tail = diffs[:n // 3].mean(), diffs[-n // 3:].mean()
    if head > tail * 1.8:
        v = "ease_out_like"
    elif tail > head * 1.8:
        v = "ease_in_like"
    else:
        v = "linear_like"
    return {"value": v, "evidence_level": "derived",
            "note": "由运动量首尾对比粗判，非精确曲线"}