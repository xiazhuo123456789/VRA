"""视觉元素识别与跨帧追踪。方案 2.x 第四部分。

算法（全部真实测量，不靠模型猜）：
- 背景估计：镜头内采样帧的时间中位数。
- 前景分割：与背景的最大通道差 > 阈值 → 形态学闭运算 → 连通域。
- 元素类型：与 OCR 文字框重合 → text；否则 graphic。
- 跨帧追踪：IoU + 质心距离 + 颜色距离的贪心匹配，允许短暂遮挡。
- 透明度/缩放：相对背景对比度与面积的代理测量，标 estimated。

坐标统一 0-1 归一化，同时保留像素坐标。分不开的标复合元素。
"""

import os
import shutil
import subprocess

import cv2
import numpy as np

from ..errors import err


def decode_rgb(path, width, height):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise err("TOOL_MISSING", "找不到 ffmpeg")
    cmd = [exe, "-v", "error", "-i", path,
           "-vf", "scale=%d:%d:flags=area" % (width, height),
           "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         bufsize=width * height * 3 * 4)
    size = width * height * 3
    idx = 0
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield idx, np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3)
            idx += 1
    finally:
        p.stdout.close()
        p.wait()


def sample_frames(video, meta, times, width=480, max_frames=480):
    """按真实 PTS 索引抽帧（保留原始时间，可追溯）。返回 {frame_index: rgb uint8}。"""
    v = meta["video"]
    h = max(2, int(round(v["height"] / v["width"] * width / 2.0)) * 2)
    stride = max(1, int(np.ceil(len(times) / max_frames)))
    frames = {}
    for i, f in decode_rgb(video, width, h):
        if i % stride == 0:
            frames[i] = f
    return frames, stride, (width, h)


def shot_background(frames, idxs):
    """镜头背景估计（三步）。

    1) 时间极值 mn/mx 中取更接近主背景色的一侧 → 初始背景（避免中位数
       把停留过久的前景烙进去）；
    2) 用初始背景生成前景掩码，每个像素只对未遮挡帧求均值 → 精化；
    3) 全程被遮挡且两极值都远离主色的像素（常驻静态元素）用主色填补。
    复杂纹理背景上的常驻元素可能漏检，method 字段如实记录。
    """
    stack = np.stack([frames[i] for i in idxs])
    if len(idxs) < 3:
        return stack[0], "single_frame_fallback"
    mn, mx = stack.min(axis=0), stack.max(axis=0)
    # 主背景色：全部采样帧量化颜色的众数
    quant = (stack[::max(1, len(idxs) // 12)] // 16).reshape(-1, 3)
    keys, counts = np.unique(quant, axis=0, return_counts=True)
    dom = (keys[counts.argmax()].astype(np.float64) + 0.5) * 16
    dmin = np.abs(mn.astype(np.float64) - dom).sum(axis=2)
    dmax = np.abs(mx.astype(np.float64) - dom).sum(axis=2)
    bg_est = np.where(dmin[..., None] <= dmax[..., None], mn, mx)
    diff = np.abs(stack.astype(np.int16) - bg_est.astype(np.int16)).max(axis=3)
    k = np.ones((7, 7), np.uint8)
    masks = np.stack([cv2.dilate((d > 25).astype(np.uint8), k) for d in diff])
    valid = masks == 0
    cnt = valid.sum(axis=0)
    acc = np.where(valid[..., None], stack, 0).sum(axis=0, dtype=np.float64)
    bg = bg_est.copy()
    have = cnt > 0
    bg[have] = (acc[have] / cnt[have][..., None]).astype(np.uint8)
    # 常驻前景：两极值都远离主色且时间上几乎不变 → 用主色填补
    tstd = stack.astype(np.float32).std(axis=0).mean(axis=2)
    persistent = (np.minimum(dmin, dmax) > 40) & (tstd < 10)
    if persistent.any():
        bg[persistent] = dom.astype(np.uint8)
        return bg, "extreme+masked_mean+dominant_inpaint"
    return bg, "extreme+masked_mean"


def detect_components(frame, bg, diff_th=25, min_area_ratio=0.0004, max_area_ratio=0.92):
    """前景连通域。返回 [{bbox_px, area, mean_color, contrast}]。"""
    diff = np.abs(frame.astype(np.int16) - bg.astype(np.int16)).max(axis=2).astype(np.uint8)
    mask = (diff > diff_th).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    h, w = mask.shape
    out = []
    for k in range(1, n):
        x, y, bw, bh, area = stats[k]
        if area < max(24, min_area_ratio * w * h) or area > max_area_ratio * w * h:
            continue
        if bw < 4 or bh < 4:
            continue
        sel = labels[y:y + bh, x:x + bw] == k
        px = frame[y:y + bh, x:x + bw][sel]
        bgp = bg[y:y + bh, x:x + bw][sel]
        mean_color = px.mean(axis=0)
        contrast = float(np.abs(px.astype(np.float32) - bgp.astype(np.float32)).mean())
        out.append({
            "bbox_px": [int(x), int(y), int(bw), int(bh)],
            "centroid": [float(centroids[k][0]), float(centroids[k][1])],
            "area": int(area),
            "mean_color": [int(c) for c in mean_color],
            "contrast": round(contrast, 2),
        })
    return out


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0


def _match_cost(c1, c2, diag):
    iou = _iou(c1["bbox_px"], c2["bbox_px"])
    d = np.hypot(c1["centroid"][0] - c2["centroid"][0],
                 c1["centroid"][1] - c2["centroid"][1]) / diag
    cd = np.linalg.norm(np.array(c1["mean_color"]) - np.array(c2["mean_color"])) / 441.7
    return (1 - iou) + 0.6 * d + 0.3 * cd, iou


def track_shot(frames, idxs, times, bg, size, max_gap=2):
    """镜头内跨帧追踪。返回 tracklets：[{observations: [...], missed: n}]。"""
    w, h = size
    diag = np.hypot(w, h)
    tracks = []
    active = []
    for i in idxs:
        comps = detect_components(frames[i], bg)
        pairs = []
        for ti, tr in enumerate(active):
            last = tr["observations"][-1]["comp"]
            for ci, c in enumerate(comps):
                cost, iou = _match_cost(last, c, diag)
                if cost < 0.85 and (iou > 0.05 or cost < 0.35):
                    pairs.append((cost, ti, ci))
        pairs.sort()
        used_t, used_c, assigned = set(), set(), {}
        for cost, ti, ci in pairs:
            if ti in used_t or ci in used_c:
                continue
            used_t.add(ti)
            used_c.add(ci)
            assigned[ti] = ci
        for ti, tr in enumerate(active):
            if ti in assigned:
                c = comps[assigned[ti]]
                tr["observations"].append({"t": round(times[i], 3), "frame_index": i, "comp": c})
                tr["missed"] = 0
            else:
                tr["missed"] += 1
        tracks.extend(tr for tr in active if tr["missed"] > max_gap)
        active = [tr for tr in active if tr["missed"] <= max_gap]
        for ci, c in enumerate(comps):
            if ci not in used_c:
                active.append({"observations": [{"t": round(times[i], 3), "frame_index": i, "comp": c}],
                               "missed": 0})
    tracks.extend(active)
    return [tr for tr in tracks if len(tr["observations"]) >= 2]


def _norm_obs(obs, size):
    w, h = size
    x, y, bw, bh = obs["comp"]["bbox_px"]
    return {
        "t": obs["t"],
        "frame_index": obs["frame_index"],
        "position": [round((x + bw / 2) / w, 4), round((y + bh / 2) / h, 4)],
        "bbox_norm": [round(x / w, 4), round(y / h, 4), round(bw / w, 4), round(bh / h, 4)],
        "bbox_px": obs["comp"]["bbox_px"],
        "area_norm": round(obs["comp"]["area"] / (w * h), 5),
        "contrast": obs["comp"]["contrast"],
        "mean_color": obs["comp"]["mean_color"],
    }


def build_elements(tracklets, shot, size, ocr_regions=None):
    """tracklets → 元素对象（含类型判定、生命周期、代理属性）。"""
    elements = []
    for tr in tracklets:
        obs = [_norm_obs(o, size) for o in tr["observations"]]
        obs.sort(key=lambda o: o["t"])
        # 稳定参考：后 1/3 的中位数
        tail = obs[max(0, len(obs) - max(2, len(obs) // 3)):]
        ref_area = float(np.median([o["area_norm"] for o in tail]))
        ref_contrast = float(np.median([o["contrast"] for o in tail])) or 1.0
        for o in obs:
            o["scale_proxy"] = round(float(np.sqrt(o["area_norm"] / ref_area)) if ref_area else 1.0, 3)
            o["opacity_proxy"] = round(min(1.0, o["contrast"] / ref_contrast), 3)
        # 类型：与 OCR 框重合 → text
        etype, text = "graphic", None
        if ocr_regions:
            best = 0.0
            for r in ocr_regions:
                rb = r["bbox_norm"]
                rb_px = [rb[0] * size[0], rb[1] * size[1],
                         (rb[2] - rb[0]) * size[0], (rb[3] - rb[1]) * size[1]]
                mid = obs[len(obs) // 2]
                iou = _iou(mid["bbox_px"], rb_px)
                if iou > best:
                    best, text = iou, r.get("text")
            if best > 0.25:
                etype = "text"
        eid = "element_%s_%03d" % (shot["shot_id"], len(elements) + 1)
        elements.append({
            "element_id": eid,
            "shot_id": shot["shot_id"],
            "type": etype,
            "text": text,
            "role": "unknown",
            "start": obs[0]["t"],
            "end": obs[-1]["t"],
            "position": obs[-1]["position"],
            "size": {"width": obs[-1]["bbox_norm"][2], "height": obs[-1]["bbox_norm"][3]},
            "layer_order": {"value": None, "evidence_level": "pending",
                            "note": "层级需要遮挡关系证据，当前未判"},
            "track": obs,
            "occlusion_gaps": tr["missed"],
            "composite_note": "连通域无法分离粘连元素时为复合元素" if len(obs) and obs[-1]["area_norm"] > 0.25 else None,
            "proxy_note": "scale/opacity 为面积与对比度代理测量，非工程原值",
            "confidence": 0.8 if len(obs) >= 4 else 0.55,
            "evidence_level": "observed",
        })
    return elements