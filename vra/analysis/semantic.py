"""叙事与节奏分析。方案 §6.8。

叙事解释属于推断。这里全部基于测量数据做规则推断，逐条标 inferred/derived，
与可观察证据分开保存。接入 LLM 后可替换推断层（见 adapters.llm_status）。
"""

import numpy as np

from .adapters import llm_status


def analyze(shots, motion_stats, audio_result, typo_summary):
    n = len(shots)
    durs = [s["duration_seconds"] for s in shots]
    marks = []

    def mark(role, shot, basis, level="inferred"):
        marks.append({"role": role, "shot_id": shot["shot_id"],
                      "start_seconds": shot["start_seconds"],
                      "end_seconds": shot["end_seconds"],
                      "basis": basis, "evidence_level": level})

    # 开场钩子：第一镜（行业惯例推断）
    mark("hook", shots[0], "首镜默认为开场钩子；内容是否构成悬念需人工确认")
    # 视觉高潮：运动面积最大的镜
    if motion_stats:
        peak = max(motion_stats, key=lambda m: m.get("motion_area_ratio", 0))
        sid = peak["shot_id"]
        sh = next((s for s in shots if s["shot_id"] == sid), None)
        if sh and n > 2:
            mark("visual_peak", sh,
                 "运动面积 %.1f%% 为全片最高（测量值），据此推断视觉高潮" % peak.get("motion_area_ratio", 0))
    # 听觉重音：onset 密度最高的镜
    rel = (audio_result or {}).get("shot_audio_relation") or []
    if rel and n > 2:
        top = max(rel, key=lambda r: r["onset_per_second"])
        sh = next((s for s in shots if s["shot_id"] == top["shot_id"]), None)
        if sh and top["onset_per_second"] > 0:
            mark("audio_peak", sh,
                 "能量突变密度 %.2f 次/秒为全片最高（测量值）" % top["onset_per_second"])
    # 收束：末镜
    mark("closing", shots[-1], "末镜默认为收束；是否有总结/CTA 需看文字内容")
    # 节奏分段：镜头时长趋势
    thirds = np.array_split(np.array(durs), 3) if n >= 3 else [np.array(durs)]
    pace = [round(float(t.mean()), 2) for t in thirds if len(t)]
    trend = "stable"
    if len(pace) == 3:
        if pace[2] < pace[0] * 0.7:
            trend = "accelerating"
        elif pace[2] > pace[0] * 1.4:
            trend = "decelerating"
    # 标题文字出现在哪些镜（OCR 观察）
    title_shots = sorted({r["shot_id"] for r in (typo_summary or {}).get("title_regions", [])})
    return {
        "llm": llm_status(),
        "structure_markers": marks,
        "pace": {
            "mean_shot_seconds": round(float(np.mean(durs)), 2),
            "median_shot_seconds": round(float(np.median(durs)), 2),
            "shot_seconds_min": round(float(min(durs)), 2),
            "shot_seconds_max": round(float(max(durs)), 2),
            "cuts_per_minute": round((n - 1) / max(1e-6, sum(durs) / 60), 1),
            "pace_by_thirds": pace,
            "pace_trend": trend,
            "evidence_level": "observed",
        },
        "title_shots": {"shots": title_shots, "evidence_level": "observed"},
        "note": "结构角色（钩子/高潮/收束）为推断；节奏数值为测量。两者分开标注。",
    }