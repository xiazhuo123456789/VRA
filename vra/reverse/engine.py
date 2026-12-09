"""多轮逆向调查引擎。方案 2.x §3.1 / §3.2。

循环：读现有分析 → 找未解释事件 → 生成调查问题 → 规划工具 → 补充采样 →
更新假设 → 判断证据是否足够 → 输出结论 + 完整调查记录。

硬预算：最大轮数 / 最大补采帧数 / 单任务超时。失败保留部分结果。
"""

import os
import time

import numpy as np

from ..errors import err
from ..media import frame_times, probe
from ..schema import read_json, write_json, write_text
from . import elements as el
from .animation import analyze_element
from .evidence import EvidenceStore
from .hypotheses import HypothesisStore
from .timeline import av_relations, build_timeline

DEFAULT_BUDGET = {"max_rounds": 2, "max_extra_frames": 900, "timeout_seconds": 600,
                  "base_max_frames": 480, "dense_shot_cap": 300}


def _load(adir, name, default=None):
    p = os.path.join(adir, name)
    return read_json(p) if os.path.isfile(p) else default


def _ocr_regions_for_shot(typo, shot):
    out = []
    for r in (typo or {}).get("subtitle_regions", []) + (typo or {}).get("title_regions", []):
        if r.get("shot_id") == shot["shot_id"]:
            out.append(r)
    return out


def _process_shot(frames, idxs, times, shot, size, typo):
    bg, bg_method = el.shot_background(frames, idxs)
    tracks = el.track_shot(frames, idxs, times, bg, size)
    elements = el.build_elements(tracks, shot, size, _ocr_regions_for_shot(typo, shot))
    return elements, bg_method


def reverse_project(project_dir, budget=None, log=print):
    budget = dict(DEFAULT_BUDGET, **(budget or {}))
    t_start = time.time()
    src = read_json(os.path.join(project_dir, "source.json"))
    video = os.path.join(project_dir, src["local_path"])
    adir = os.path.join(project_dir, "analysis")
    rdir = os.path.join(project_dir, "reverse")
    os.makedirs(rdir, exist_ok=True)
    shots_doc = _load(adir, "shots.json")
    if not shots_doc:
        raise err("STAGE_FAILED", "先跑 analyze 再跑 reverse")
    shots = shots_doc["shots"]
    typo = _load(adir, "typography.json", {})
    camera = _load(adir, "camera_motion.json", {})
    audio = _load(adir, "audio_analysis.json", {})
    meta, _ = probe(video)
    times, time_source = frame_times(video)

    evidence = EvidenceStore()
    hypotheses = HypothesisStore()
    investigation = []
    extra_frames_used = 0

    log("逆向 1/4 基础采样…")
    frames, stride, size = el.sample_frames(video, meta, times,
                                            max_frames=budget["base_max_frames"])
    all_elements = []
    shot_frames = {}
    for shot in shots:
        idxs = [i for i in sorted(frames)
                if shot["start_frame"] <= i <= shot["end_frame"]]
        if len(idxs) < 2:
            continue
        shot_frames[shot["shot_id"]] = idxs
        elements, bg_method = _process_shot(frames, idxs, times, shot, size, typo)
        all_elements.extend(elements)
    log("  基础识别 %d 个元素" % len(all_elements))

    # ---- 调查循环 ----
    for rnd in range(1, budget["max_rounds"] + 1):
        if time.time() - t_start > budget["timeout_seconds"]:
            investigation.append({"round": rnd, "stopped": "timeout"})
            break
        animations = [analyze_element(e) for e in all_elements]
        anim_by_id = {a["element_id"]: a for a in animations}
        unknowns = []
        for e in all_elements:
            a = anim_by_id[e["element_id"]]["animation"]
            entry_samples = a.get("samples", 0)
            easing_conf = a.get("slide", {}).get("easing", {}).get("confidence", 1.0)
            if a.get("type") == "unknown" or entry_samples < 4 or easing_conf < 0.5:
                unknowns.append({"element_id": e["element_id"], "shot_id": e["shot_id"],
                                 "question": "进入动画证据不足（样本%d，缓动置信%.2f），需要加密采样"
                                             % (entry_samples, easing_conf)})
        if not unknowns:
            investigation.append({"round": rnd, "unknowns": 0, "result": "证据充分，结束调查"})
            break
        # 规划：按镜头分组加密采样（真实帧率，stride=1）
        if stride == 1:
            investigation.append({"round": rnd, "unknowns": unknowns,
                                  "result": "基础采样已逐帧，加密无增益；未知项保持 pending"})
            break
        target_shots = sorted({u["shot_id"] for u in unknowns})
        actions, results = [], []
        for sid in target_shots:
            shot = next(s for s in shots if s["shot_id"] == sid)
            n_frames = shot["end_frame"] - shot["start_frame"] + 1
            if n_frames > budget["dense_shot_cap"] or \
                    extra_frames_used + n_frames > budget["max_extra_frames"]:
                results.append({"shot_id": sid, "action": "skip",
                                "reason": "超出补采预算（%d 帧）" % n_frames})
                continue
            actions.append({"shot_id": sid, "action": "dense_resample", "frames": n_frames})
            dense = {}
            for i, f in el.decode_rgb(video, size[0], size[1]):
                if shot["start_frame"] <= i <= shot["end_frame"]:
                    dense[i] = f
                if i > shot["end_frame"]:
                    break
            extra_frames_used += len(dense)
            idxs = sorted(dense)
            new_elements, _ = _process_shot(dense, idxs, times, shot, size, typo)
            # 用加密结果替换该镜头元素
            all_elements = [e for e in all_elements if e["shot_id"] != sid] + new_elements
            results.append({"shot_id": sid, "action": "dense_resample",
                            "frames_used": len(dense), "elements": len(new_elements)})
        investigation.append({"round": rnd, "unknowns": unknowns,
                              "actions": actions, "results": results,
                              "extra_frames_used_total": extra_frames_used})
        log("逆向 调查第%d轮：%d 个未知，补采 %d 帧" % (rnd, len(unknowns), extra_frames_used))
        if not actions:
            break

    log("逆向 2/4 动画测量与证据登记…")
    animations = [analyze_element(e) for e in all_elements]
    for e in all_elements:
        ev = evidence.add("element_track", "connected_components+iou_tracker",
                          e["start"], e["end"],
                          {"element_id": e["element_id"], "samples": len(e["track"]),
                           "type": e["type"]}, "observed", e["shot_id"])
        e["evidence_ids"] = [ev]
    for a in animations:
        anim = a["animation"]
        if anim.get("type") in (None, "unknown"):
            hypotheses.add("元素 %s 的动画方式未知" % a["element_id"], a["shot_id"],
                           [], 0.2, "inferred", status="pending")
            continue
        ev = evidence.add("animation_measurement", "track_analysis+easing_fit",
                          anim.get("duration", 0), anim.get("duration", 0),
                          {"element_id": a["element_id"], "type": anim["type"],
                           "easing": anim.get("slide", {}).get("easing")},
                          anim.get("evidence_level", "derived"), a["shot_id"])
        desc = "元素 %s 采用 %s" % (a["element_id"], anim["type"])
        if anim.get("direction"):
            desc += "（%s）" % anim["direction"]
        if anim.get("slide"):
            desc += "，时长 %.2fs，缓动 %s" % (anim["duration"], anim["slide"]["easing"]["name"])
        hypotheses.add(desc, a["shot_id"], [ev], anim.get("confidence", 0.5),
                       anim.get("evidence_level", "derived"))

    log("逆向 3/4 统一时间轴…")
    timeline = build_timeline(shots, all_elements, animations, camera, audio)
    relations = av_relations(timeline, shots) if audio.get("has_audio") else []

    log("逆向 4/4 落盘…")
    write_json(os.path.join(rdir, "elements.json"),
               {"schema_version": "1.0", "count": len(all_elements), "elements": all_elements})
    write_json(os.path.join(rdir, "animations.json"),
               {"schema_version": "1.0", "animations": animations})
    write_json(os.path.join(rdir, "timeline.json"), timeline)
    write_json(os.path.join(rdir, "av_relations.json"), {"relations": relations})
    write_json(os.path.join(rdir, "evidence.json"), evidence.dump())
    write_json(os.path.join(rdir, "hypotheses.json"), hypotheses.dump())
    write_json(os.path.join(rdir, "investigation_log.json"),
               {"budget": budget, "extra_frames_used": extra_frames_used,
                "elapsed_seconds": round(time.time() - t_start, 1),
                "rounds": investigation})
    _write_report(rdir, all_elements, animations, hypotheses, investigation)
    return {"elements": len(all_elements), "animations": len(animations),
            "hypotheses": len(hypotheses.items), "rounds": len(investigation),
            "extra_frames": extra_frames_used}


def _write_report(rdir, elements, animations, hypotheses, investigation):
    lines = ["# VRA 逆向调查报告", "",
             "元素 %d 个；假设 %d 条；调查 %d 轮。" % (len(elements), len(hypotheses.items), len(investigation)),
             "", "## 元素与动画", "",
             "| 元素 | 镜头 | 类型 | 生命周期 | 动画 | 时长 | 缓动 | 置信度 |",
             "|---|---|---|---|---|---|---|---|"]
    amap = {a["element_id"]: a["animation"] for a in animations}
    for e in elements:
        a = amap.get(e["element_id"], {})
        easing = a.get("slide", {}).get("easing", {})
        lines.append("| %s | %s | %s | %.2f–%.2f | %s | %s | %s | %.2f |" % (
            e["element_id"], e["shot_id"], e["type"], e["start"], e["end"],
            a.get("type", "?"), a.get("duration", "?"),
            easing.get("name", "—"), a.get("confidence", 0)))
    lines += ["", "## 假设（证据驱动）", ""]
    for h in hypotheses.to_list():
        lines.append("- [%s] %s（置信 %.2f，证据 %d 条）" % (
            h["status"], h["description"], h["confidence"], len(h["evidence_ids"])))
    lines += ["", "## 调查记录", ""]
    for r in investigation:
        lines.append("- 第 %s 轮：%s" % (r.get("round"), r.get("result") or
                     "%d 个未知 → %d 个动作" % (len(r.get("unknowns", [])), len(r.get("actions", [])))))
    lines += ["", "纪律：scale/opacity 为代理测量；缓动为曲线拟合估计；未证实的标 pending。"]
    write_text(os.path.join(rdir, "REVERSE.md"), "\n".join(lines))