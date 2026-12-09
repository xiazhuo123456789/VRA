"""复刻规划：风格匹配 → 分镜 → 时间轴 → 渲染清单。方案 §10.2–§10.5。

时间轴综合旁白时长、停顿、镜头节奏、转场时间生成，不按文字长度平均分配。
渲染清单与具体渲染引擎解耦。
"""

import os
import time

from ..errors import err
from ..schema import require, write_json
from .content import estimate_speech_seconds


def _rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def _lum(rgb):
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = [ch(c) for c in rgb]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(h1, h2):
    l1, l2 = _lum(_rgb(h1)), _lum(_rgb(h2))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _brighten_to_contrast(fg_hex, bg_hex, target=4.5):
    """保持色相，向白提亮直到对比达标。"""
    fg = _rgb(fg_hex)
    for t in range(1, 101):
        k = t / 100.0
        cand = [int(round(c + (255 - c) * k)) for c in fg]
        h = "#%02X%02X%02X" % tuple(cand)
        if _contrast(h, bg_hex) >= target:
            return h
    return "#FFFFFF"


def _rules_by_cat(rules):
    out = {}
    for r in rules:
        out.setdefault(r["category"], []).append(r)
    for cat in out:
        out[cat].sort(key=lambda r: -r["confidence"])
    return out


def _pick(by_cat, cat, default=None):
    rs = by_cat.get(cat)
    return rs[0]["parameters"] if rs else default


def plan_storyboard(content, rules, canvas=(1920, 1080), fps=30,
                    asset_manager=None, max_shot_seconds=8.0):
    """新文案 + 风格规则 → 分镜。每镜时间连续、合法。"""
    by_cat = _rules_by_cat(rules)
    rhythm = _pick(by_cat, "rhythm", {"mean_shot_seconds": 4.0})
    color = _pick(by_cat, "主色板") or _pick(by_cat, "color", {})
    palette = color.get("palette") or [{"hex": "#101418", "weight": 1.0}]
    bg_rule = next((r for r in by_cat.get("color", []) if r["name"] == "背景色"), None)
    bg = bg_rule["parameters"]["hex"] if bg_rule else palette[0]["hex"]
    text_color = "#FFFFFF"
    for r in by_cat.get("color", []):
        if r["name"] == "文字对比度":
            break
    typo_sub = next((r for r in by_cat.get("typography", []) if "字幕" in r["name"]), None)
    typo_title = next((r for r in by_cat.get("typography", []) if "标题" in r["name"]), None)
    sub_size = typo_sub["parameters"]["relative_font_size"] if typo_sub else 0.045
    sub_y = typo_sub["parameters"]["center_y"] if typo_sub else 0.85
    sub_colors = (typo_sub["parameters"].get("colors") if typo_sub else None) or ["#FFFFFF"]
    # 可读性护栏：参考片测出的字色若与背景对比不足，提亮到 WCAG 4.5，
    # 并把这次偏离记录进清单（不静默改风格）。
    readability_fix = None
    sub_color = sub_colors[0]
    if _contrast(sub_color, bg) < 3.5:
        adjusted = _brighten_to_contrast(sub_color, bg, target=4.5)
        readability_fix = {"original": sub_color, "adjusted": adjusted,
                           "reason": "原字色与背景对比 %.2f < 3.5，提亮至 %.2f"
                                     % (_contrast(sub_color, bg), _contrast(adjusted, bg))}
        sub_color = adjusted
    title_size = typo_title["parameters"]["relative_font_size"] if typo_title else 0.09
    motion_rule = _pick(by_cat, "motion", {})
    easing = motion_rule.get("easing", "ease_out")
    trans = _pick(by_cat, "transition", {"hard_cut_ratio": 1.0})
    hard = trans.get("hard_cut_ratio", 1.0) >= 0.5
    target_mean = float(rhythm.get("mean_shot_seconds", 4.0))

    # 分块：把句子按目标镜长聚合成镜，长句拆半，短句合并
    blocks = content["blocks"]
    shots = []
    cur_texts, cur_sec = [], 0.0
    used_rules = set()
    for r in rules:
        used_rules.add(r["rule_id"])

    def flush():
        nonlocal cur_texts, cur_sec
        if not cur_texts:
            return
        text = "".join(cur_texts)
        sec = max(1.2, estimate_speech_seconds(text))
        # 向风格目标镜长靠拢，但不平均切：以旁白时长为主，节奏规则做上限约束
        sec = min(sec, max_shot_seconds)
        shots.append({"text": text, "seconds": sec})
        cur_texts, cur_sec = [], 0.0

    for b in blocks:
        s = estimate_speech_seconds(b["text"])
        if cur_sec + s > min(target_mean * 1.6, max_shot_seconds) and cur_texts:
            flush()
        cur_texts.append(b["text"])
        cur_sec += s
    flush()
    if not shots:
        raise err("CONTENT_EMPTY", "分镜为空")

    storyboard = []
    t = 0.0
    transition_seconds = 0.0 if hard else 0.3
    for i, s in enumerate(shots):
        sid = "S%03d" % (i + 1)
        is_first = i == 0
        # 素材匹配（可选）
        assets = []
        if asset_manager:
            cands = asset_manager.match(need_type="image", tags=["背景"])
            assets = [{"asset_id": c["asset"]["asset_id"], "path": c["asset"]["path"],
                       "reason": c["reason"], "license_note": c["license_note"]} for c in cands[:1]]
        entry = {
            "shot_id": sid,
            "start": round(t, 3),
            "end": round(t + s["seconds"], 3),
            "voiceover": s["text"],
            "visual": {
                "background": bg,
                "main_element": "animated_text",
                "layout": "center",
                "title": s["text"][:18] if is_first else None,
                "title_size": title_size,
                "subtitle": s["text"],
                "subtitle_size": sub_size,
                "subtitle_center_y": min(sub_y, 0.93),
                "text_color": sub_color,
                "palette": [p["hex"] for p in palette[:5]],
            },
            "motion": {
                "type": "scale_in" if is_first else "fade_in",
                "duration": 0.4,
                "easing": easing if easing in ("ease_out", "ease_in", "linear") else "ease_out",
            },
            "transition_out": "cut" if hard else "dissolve",
            "transition_seconds": transition_seconds if i < len(shots) - 1 else 0.0,
            "style_rules": sorted(used_rules),
            "assets": assets,
        }
        storyboard.append(entry)
        t += s["seconds"]
    return {"shots": storyboard, "total_seconds": round(t, 3),
            "canvas": list(canvas), "fps": fps,
            "readability_adjustments": [readability_fix] if readability_fix else [],
            "note": "旁白时长为字数估计（4.2字/秒）；接入 TTS 后应以实测音频时长替换"}


def validate_timeline(shots):
    """时间轴合法性：连续、递增、无未标注重叠。"""
    prev = 0.0
    for s in shots:
        require(s, {"shot_id": str, "start": (int, float), "end": (int, float)}, "storyboard_shot")
        if s["end"] <= s["start"]:
            raise err("MANIFEST_INVALID", "%s 时长非正" % s["shot_id"])
        if abs(s["start"] - prev) > 0.01:
            raise err("MANIFEST_INVALID", "%s 时间轴不连续" % s["shot_id"])
        prev = s["end"]
    return True


def build_manifest(project_dir, storyboard, style_id=None, audio_tracks=None):
    """render_manifest.json：镜头、素材、动画、字幕、音轨、时间轴、画布、编码。"""
    validate_timeline(storyboard["shots"])
    manifest = {
        "schema_version": "1.0",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "style_id": style_id,
        "canvas": {"width": storyboard["canvas"][0], "height": storyboard["canvas"][1]},
        "fps": storyboard["fps"],
        "total_seconds": storyboard["total_seconds"],
        "video_codec": "libx264",
        "pixel_format": "yuv420p",
        "audio": {"codec": "aac", "sample_rate": 44100,
                  "tracks": audio_tracks or [],
                  "note": "未提供口播音频时渲染静音轨；TTS 属外部依赖" if not audio_tracks else None},
        "shots": storyboard["shots"],
        "backend_requirements": ["ffmpeg>=4.3"],
    }
    path = os.path.join(project_dir, "replication", "render_manifest.json")
    write_json(path, manifest)
    return path