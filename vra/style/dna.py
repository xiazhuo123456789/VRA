"""从分析产物提取风格 DNA 规则。方案 §7.1 / §7.4。

每条规则带来源镜头、证据等级、置信度。抽象词（科技感/高级黑）一律换成可执行参数。
"""

import os

import numpy as np

from ..schema import read_json
from .model import make_rule


def _load(adir, name, default=None):
    p = os.path.join(adir, name)
    return read_json(p) if os.path.isfile(p) else default


def extract_rules(project_dir, video_id):
    adir = os.path.join(project_dir, "analysis")
    shots_doc = _load(adir, "shots.json", {})
    shots = shots_doc.get("shots", [])
    sids = [s["shot_id"] for s in shots]
    color = _load(adir, "color_profile.json", {})
    comp = _load(adir, "composition.json", {})
    typo = _load(adir, "typography.json", {})
    motion = _load(adir, "motion_analysis.json", {})
    camera = _load(adir, "camera_motion.json", {})
    audio = _load(adir, "audio_analysis.json", {})
    sem = _load(adir, "semantic_analysis.json", {})
    structure = _load(adir, "shot_structure.json", {})
    rules = []

    def add(cat, name, desc, params, level, conf, src=None):
        rules.append(make_rule(cat, name, desc, params, level, conf,
                               src or sids, [video_id]))

    # ---- 色彩体系 ----
    per_shot = color.get("per_shot", {})
    if per_shot:
        # 全片主色：按各镜主色聚合
        agg = {}
        for sid, c in per_shot.items():
            for p in c.get("palette", [])[:3]:
                agg[p["hex"]] = agg.get(p["hex"], 0) + p["share"]
        top = sorted(agg.items(), key=lambda kv: -kv[1])[:5]
        total = sum(v for _, v in top) or 1
        add("color", "主色板", "全片出现频率最高的颜色及占比",
            {"palette": [{"hex": h, "weight": round(v / total, 3)} for h, v in top]},
            "observed", 0.95, list(per_shot))
        bgs = [c["background_hex"] for c in per_shot.values() if c.get("background_hex")]
        if bgs:
            from collections import Counter
            bg = Counter(bgs).most_common(1)[0][0]
            add("color", "背景色", "画面边缘测得的背景色", {"hex": bg}, "observed", 0.9)
        contrasts = [c["text_bg_contrast"] for c in per_shot.values() if c.get("text_bg_contrast")]
        if contrasts:
            add("color", "文字对比度", "文字候选色与背景的对比度（WCAG 比值）",
                {"min": round(float(min(contrasts)), 2), "median": round(float(np.median(contrasts)), 2)},
                "observed", 0.85)

    # ---- 镜头节奏 ----
    pace = (sem or {}).get("pace")
    if pace:
        add("rhythm", "镜头节奏", "平均/中位镜长与切点密度",
            {"mean_shot_seconds": pace["mean_shot_seconds"],
             "median_shot_seconds": pace["median_shot_seconds"],
             "cuts_per_minute": pace["cuts_per_minute"],
             "pace_trend": pace["pace_trend"]}, "observed", 0.95)

    # ---- 转场体系 ----
    trans = (structure or {}).get("transitions", [])
    if trans:
        from collections import Counter
        cnt = Counter(t["type"] for t in trans)
        n = sum(cnt.values())
        add("transition", "转场方式分布", "切点类型占比（帧差测量）",
            {"distribution": {k: round(v / n, 3) for k, v in cnt.items()},
             "hard_cut_ratio": round(cnt.get("hard_cut", 0) / n, 3)}, "observed", 0.9)

    # ---- 动效体系 ----
    ms = (motion or {}).get("per_shot", [])
    if ms:
        static_shots = [m["shot_id"] for m in ms if m.get("is_mostly_static")]
        add("motion", "静动比例", "以静止为主的镜头占比与典型运动面积",
            {"static_shot_ratio": round(len(static_shots) / len(ms), 3),
             "median_motion_area_percent": round(float(np.median([m.get("motion_area_ratio", 0) for m in ms])), 1)},
            "observed", 0.9)
        easings = [e["value"] for e in (motion or {}).get("easing_hints", [])
                   if e.get("value") not in ("unknown", "none")]
        if easings:
            from collections import Counter
            e = Counter(easings).most_common(1)[0][0]
            add("motion", "缓动倾向", "运动量首尾对比粗判的缓动类型",
                {"easing": e}, "derived", 0.6)

    # ---- 运镜 ----
    cams = (camera or {}).get("per_shot", [])
    known = [c for c in cams if c.get("type") not in ("unknown", None)]
    if known:
        from collections import Counter
        cnt = Counter(c["type"] for c in known)
        add("camera", "运镜倾向", "全局位移估计的运镜类型分布",
            {"distribution": dict(cnt),
             "static_ratio": round(cnt.get("static", 0) / len(known), 3)},
            "derived", 0.7)

    # ---- 字体与字幕 ----
    ss = (typo or {}).get("subtitle_stats")
    if ss:
        add("typography", "字幕位置与字号", "字幕相对字号、垂直位置、颜色（OCR 测量）",
            {"relative_font_size": ss["mean_relative_size"],
             "center_y": ss["mean_center_y"],
             "in_bottom_safe_area": ss["in_bottom_safe_area"],
             "colors": ss["colors"][:3]}, "observed", 0.85,
            [r["shot_id"] for r in typo.get("subtitle_regions", [])])
    ts = (typo or {}).get("title_stats")
    if ts:
        add("typography", "标题字号", "标题相对字号与颜色",
            {"relative_font_size": ts["mean_relative_size"],
             "colors": ts["colors"][:3]}, "observed", 0.8,
            [r["shot_id"] for r in typo.get("title_regions", [])])

    # ---- 构图 ----
    cf = (comp or {}).get("per_frame", [])
    if cf:
        add("composition", "构图倾向", "视觉重心、留白与对称性（逐帧测量汇总）",
            {"mean_visual_center": [round(float(np.mean([c["visual_center"][0] for c in cf])), 3),
                                    round(float(np.mean([c["visual_center"][1] for c in cf])), 3)],
             "mean_negative_space": round(float(np.mean([c["negative_space_ratio"] for c in cf])), 3),
             "mean_symmetry": round(float(np.mean([c["symmetry_score"] for c in cf])), 3),
             "on_thirds_ratio": round(float(np.mean([c["on_thirds"] for c in cf])), 3)},
            "observed", 0.85)

    # ---- 声音设计 ----
    if (audio or {}).get("has_audio") and audio.get("status") == "ok":
        add("sound", "声音结构", "响度、静音占比与能量突变密度",
            {"mean_dbfs": audio["loudness"]["mean_dbfs"],
             "silence_ratio": audio["silence_ratio"],
             "onset_density_per_min": audio["onset_density_per_min"]},
            "observed", 0.9)
        cg = audio.get("content_guess", {})
        if cg.get("value"):
            add("sound", "音轨内容倾向", "口播/音乐粗分（谱平坦度启发式）",
                {"content": cg["value"]}, "inferred", 0.4)

    # ---- 叙事节奏 ----
    markers = (sem or {}).get("structure_markers", [])
    if markers:
        add("narrative", "叙事结构", "钩子/高潮/收束位置（规则推断）",
            {"markers": [{"role": m["role"], "shot_id": m["shot_id"]} for m in markers]},
            "inferred", 0.4, [m["shot_id"] for m in markers])

    return rules