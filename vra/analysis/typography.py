"""文字与字幕分析。方案 §6.5。

OCR 走 Adapter（tesseract）。测得到的：文本、框、相对字号、位置、颜色。
测不到的：字体名、入场动画方式 —— 标 pending / inferred，不伪造。
字幕出现时间以镜头边界为据，标 derived。
"""

import numpy as np
from PIL import Image

from .adapters import ocr_image, ocr_status
from .visual import hex_of


def _classify_region(box, w, h):
    cy = (box["y"] + box["h"] / 2) / h
    rel_h = box["h"] / h
    if cy > 0.72:
        return "subtitle"
    if cy < 0.28 and rel_h > 0.06:
        return "title"
    if rel_h > 0.10:
        return "headline"
    return "label"


def _box_color(arr, box):
    """框内文字色：取与框背景对比最强的 10% 像素均值。"""
    x, y, bw, bh = box["x"], box["y"], box["w"], box["h"]
    patch = arr[y:y + bh, x:x + bw]
    if patch.size == 0:
        return None
    flat = patch.reshape(-1, 3).astype(np.float32)
    bg = np.median(flat, axis=0)
    dist = np.abs(flat - bg).sum(axis=1)
    n = max(1, len(flat) // 10)
    idx = np.argsort(-dist)[:n]
    return hex_of(flat[idx].mean(axis=0))


def analyze_keyframe(image_path, shot_id, t, lang=None):
    im = Image.open(image_path).convert("RGB")
    w, h = im.size
    arr = np.asarray(im)
    words = ocr_image(image_path, lang=lang)
    if words is None:
        return {"shot_id": shot_id, "t": t, "ocr": "NOT_AVAILABLE", "regions": []}
    # 按行聚合：y 中心相近、水平相邻的词合成一个区域
    regions = []
    used = [False] * len(words)
    words_sorted = sorted(words, key=lambda b: (b["y"], b["x"]))
    for i, b in enumerate(words_sorted):
        if used[i]:
            continue
        group = [b]
        used[i] = True
        for j in range(i + 1, len(words_sorted)):
            if used[j]:
                continue
            o = words_sorted[j]
            same_line = abs((o["y"] + o["h"] / 2) - (b["y"] + b["h"] / 2)) < max(b["h"], o["h"]) * 0.6
            near = o["x"] - (group[-1]["x"] + group[-1]["w"]) < max(b["h"], o["h"]) * 2.5
            if same_line and near:
                group.append(o)
                used[j] = True
        x0 = min(g["x"] for g in group)
        y0 = min(g["y"] for g in group)
        x1 = max(g["x"] + g["w"] for g in group)
        y1 = max(g["y"] + g["h"] for g in group)
        box = {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}
        kind = _classify_region(box, w, h)
        regions.append({
            "text": " ".join(g["text"] for g in group),
            "kind": kind,
            "bbox_norm": [round(x0 / w, 3), round(y0 / h, 3), round(x1 / w, 3), round(y1 / h, 3)],
            "relative_font_size": round(box["h"] / h, 4),
            "center": [round((x0 + x1) / 2 / w, 3), round((y0 + y1) / 2 / h, 3)],
            "color_hex": _box_color(arr, box),
            "confidence": round(min(g["conf"] for g in group) / 100, 2),
            "evidence_level": "observed",
        })
    return {"shot_id": shot_id, "t": t, "ocr": "ok",
            "image_size": [w, h], "regions": regions}


def summarize(per_frame, shots):
    """汇总全片字幕规律。出现/消失时间用镜头边界推，标 derived。"""
    st = ocr_status()
    subs, titles = [], []
    for fr in per_frame:
        for r in fr.get("regions", []):
            if r["kind"] == "subtitle":
                subs.append(dict(r, shot_id=fr["shot_id"], t=fr["t"]))
            elif r["kind"] in ("title", "headline"):
                titles.append(dict(r, shot_id=fr["shot_id"], t=fr["t"]))

    def _stats(items):
        if not items:
            return None
        return {
            "count": len(items),
            "mean_relative_size": round(float(np.mean([i["relative_font_size"] for i in items])), 4),
            "mean_center_y": round(float(np.mean([i["center"][1] for i in items])), 3),
            "colors": sorted({i["color_hex"] for i in items if i["color_hex"]}),
            "in_bottom_safe_area": bool(np.mean([i["center"][1] for i in items]) > 0.72),
        }

    timings = []
    shot_map = {s["shot_id"]: s for s in shots}
    seen = set()
    for s in subs:
        if s["shot_id"] in seen:
            continue
        seen.add(s["shot_id"])
        sh = shot_map.get(s["shot_id"])
        if sh:
            timings.append({"shot_id": s["shot_id"],
                            "appear_seconds": sh["start_seconds"],
                            "disappear_seconds": sh["end_seconds"],
                            "evidence_level": "derived",
                            "note": "按镜头边界推定；逐字/弹出等动画方式未测，标 pending"})
    return {
        "ocr_engine": st,
        "subtitle_stats": _stats(subs),
        "title_stats": _stats(titles),
        "subtitle_regions": subs,
        "title_regions": titles,
        "subtitle_timing": timings,
        "animation_style": {"value": "pending", "evidence_level": "pending",
                            "note": "入场动画需要逐帧对比，当前未测"},
        "font_family": {"value": "unknown", "evidence_level": "pending"},
    }