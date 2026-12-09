"""分析引擎编排。方案 §6.1。

流程：探测 → 真实时间戳 → 流式解码 → 统一镜头表（moodreel origin 优先，
内置检测器兜底）→ 关键帧 → 八个维度产物 → INDEX.md。

产物（analysis/）：
    media_info.json / probe.json / shots.json / keyframes/ / audio/
    shot_structure.json / composition.json / color_profile.json / typography.json
    motion_analysis.json / camera_motion.json / audio_analysis.json / semantic_analysis.json
    INDEX.md
"""

import os

import numpy as np

from ..errors import err
from ..frames import extract_keyframes
from ..media import frame_times, probe, save_probe
from ..schema import read_json, write_json, write_text
from ..shots import build_shots, detect_cuts, from_origin, save_shots, validate_shots
from . import audio as audio_mod
from . import semantic, typography
from .motion import camera_motion, easing_hint, shot_motion_stats
from .visual import analyze_color, analyze_composition

MAX_CACHED_FRAMES = 24000  # 160 宽 uint8，约 350MB 上限，4GB 机器安全


def _load_frames(video, meta, width=160):
    from ..frames import decode_gray
    v = meta["video"]
    h = max(2, int(round(v["height"] / v["width"] * width / 2.0)) * 2)
    frames = {}
    for i, f in decode_gray(video, width, h, meta=meta):
        frames[i] = f.astype(np.uint8)
        if len(frames) >= MAX_CACHED_FRAMES:
            break
    return frames, (width, h)


def _transitions(shots, frames_small):
    """切点类型：边界帧差 >=100 硬切；20-100 渐变/叠化候选；其余标 unknown。"""
    out = []
    for prev, cur in zip(shots[:-1], shots[1:]):
        i = cur["start_frame"]
        a, b = frames_small.get(i - 1), frames_small.get(i)
        if a is None or b is None:
            out.append({"after_shot": prev["shot_id"], "type": "unknown", "evidence_level": "pending"})
            continue
        d = float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())
        t = "hard_cut" if d >= 100 else ("dissolve_candidate" if d >= 20 else "soft_or_continuous")
        out.append({"after_shot": prev["shot_id"], "type": t,
                    "boundary_diff": round(d, 1), "evidence_level": "observed"})
    return out


def analyze_project(project_dir, moodreel_repo=None, width=160, log=print, force=False):
    src = read_json(os.path.join(project_dir, "source.json"))
    video = os.path.join(project_dir, src["local_path"])
    adir = os.path.join(project_dir, "analysis")
    os.makedirs(adir, exist_ok=True)

    log("1/8 媒体探测…")
    meta, raw = probe(video)
    save_probe(project_dir, meta, raw)

    log("2/8 真实帧时间戳…")
    times, time_source = frame_times(video)
    if len(times) > MAX_CACHED_FRAMES:
        log("  帧数 %d 超缓存上限，分析截断到前 %d 帧（时间戳仍完整）" % (len(times), MAX_CACHED_FRAMES))

    log("3/8 流式解码（%d 宽）…" % width)
    frames_small, small_size = _load_frames(video, meta, width)
    if not frames_small:
        raise err("DECODE_FAILED", "一帧都没解出来")

    log("4/8 统一镜头表…")
    origin_path = None
    if moodreel_repo:
        from ..moodreel_bridge import origin_shots
        origin_path = origin_shots(moodreel_repo, video, os.path.join(adir, "origin"))
    if origin_path:
        shots = from_origin(origin_path, times, meta["duration"], meta["video"].get("time_base"))
        shot_source = "moodreel_origin"
    else:
        cuts = detect_cuts(times, frames_small)
        shots = build_shots(times, cuts, meta["duration"], time_source,
                            meta["video"].get("time_base"))
        shot_source = "fallback_detector"
    validate_shots(shots, meta["duration"])
    save_shots(project_dir, shots, {"source": shot_source, "time_source": time_source})
    log("  %d 镜（来源 %s，时间源 %s）" % (len(shots), shot_source, time_source))

    log("5/8 关键帧…")
    kf_dir = os.path.join(adir, "keyframes")
    keyframes = extract_keyframes(video, shots, times, frames_small, kf_dir)

    log("6/8 视觉维度（色彩/构图/文字）…")
    color_per_shot, comp_per_frame, typo_frames = {}, [], []
    seen_shots = set()
    for kf in keyframes:
        img = os.path.join(adir, kf["path"])
        if not os.path.isfile(img):
            continue
        comp_per_frame.append(dict(analyze_composition(img), shot_id=kf["shot_id"], t=kf["t"]))
        typo_frames.append(typography.analyze_keyframe(img, kf["shot_id"], kf["t"]))
        if kf["shot_id"] not in seen_shots:
            seen_shots.add(kf["shot_id"])
            color_per_shot[kf["shot_id"]] = dict(analyze_color(img), t=kf["t"])
    typo_summary = typography.summarize(typo_frames, shots)

    log("7/8 运动 / 运镜 / 音频…")
    motion_stats = [shot_motion_stats(frames_small, s) for s in shots]
    camera = [camera_motion(times, frames_small, s) for s in shots]
    easings = [dict(easing_hint(frames_small, s, times), shot_id=s["shot_id"]) for s in shots]
    audio_result = audio_mod.run(video, os.path.join(adir, "audio"), shots)

    log("8/8 叙事与汇总…")
    sem = semantic.analyze(shots, motion_stats, audio_result, typo_summary)
    transitions = _transitions(shots, frames_small)

    shot_structure = {"shots": shots, "transitions": transitions,
                      "shot_source": shot_source, "time_source": time_source,
                      "evidence_level": "observed"}
    write_json(os.path.join(adir, "shot_structure.json"), shot_structure)
    write_json(os.path.join(adir, "color_profile.json"),
               {"per_shot": color_per_shot, "evidence_level": "observed"})
    write_json(os.path.join(adir, "composition.json"),
               {"per_frame": comp_per_frame, "evidence_level": "observed"})
    write_json(os.path.join(adir, "typography.json"), typo_summary)
    write_json(os.path.join(adir, "motion_analysis.json"),
               {"per_shot": motion_stats, "easing_hints": easings})
    write_json(os.path.join(adir, "camera_motion.json"), {"per_shot": camera})
    write_json(os.path.join(adir, "semantic_analysis.json"), sem)

    _write_index(project_dir, meta, shots, motion_stats, audio_result, sem, shot_source, time_source)
    return {"shots": len(shots), "keyframes": len(keyframes),
            "shot_source": shot_source, "time_source": time_source,
            "has_audio": audio_result.get("has_audio", False)}


def _write_index(project_dir, meta, shots, motion_stats, audio_result, sem, shot_source, time_source):
    v = meta["video"]
    lines = ["# VRA 分析总表", "",
             "- 源片：%s（%dx%d，%.2f 秒，fps=%s）" % (meta["file"], v["width"], v["height"], meta["duration"], v["fps"]),
             "- 镜头表来源：%s；时间源：%s" % (shot_source, time_source),
             "- 镜头数：%d；平均镜长：%.2f 秒" % (len(shots), sem["pace"]["mean_shot_seconds"]),
             "- 音轨：%s" % ("有" if audio_result.get("has_audio") else "无"),
             "", "## 镜头表", "",
             "| 镜 | 起(s) | 止(s) | 时长 | 静止% | 运动面积% | 运镜 |",
             "|---|---|---|---|---|---|---|"]
    mm = {m["shot_id"]: m for m in motion_stats}
    for s in shots:
        m = mm.get(s["shot_id"], {})
        lines.append("| %s | %.2f | %.2f | %.2f | %s | %s | %s |" % (
            s["shot_id"], s["start_seconds"], s["end_seconds"], s["duration_seconds"],
            m.get("static_ratio", "?"), m.get("motion_area_ratio", "?"), s.get("kind", "unknown")))
    lines += ["", "## 产物导航", "",
              "- shot_structure.json：镜头 + 转场", "- color_profile.json：逐镜色板（HEX）",
              "- composition.json：逐帧构图", "- typography.json：OCR 文字区域与字幕规律",
              "- motion_analysis.json：区域运动 + 缓动粗判", "- camera_motion.json：全局运镜估计",
              "- audio_analysis.json：静音/响度/onset", "- semantic_analysis.json：叙事推断（标 inferred）",
              "", "证据纪律：observed=测量；derived=归纳；inferred=推断；pending=未测。"]
    write_text(os.path.join(project_dir, "analysis", "INDEX.md"), "\n".join(lines))