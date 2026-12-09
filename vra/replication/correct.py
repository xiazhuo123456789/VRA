"""自动纠偏闭环。方案 2.x §12。

成片 → 再逆向 → 与目标分镜逐项对比 → 偏差表（目标/实际/偏差/建议）→
可自动修复项生成修正清单 → 渲染新版本。绝不覆盖原成片。
"""

import copy
import json
import os

from ..errors import err
from ..schema import read_json, write_json, write_text

TOL = {"duration": 0.2, "position": 0.05}


def _family(easing):
    if not easing:
        return None
    if easing.startswith("ease_out") or easing == "spring_like":
        return "ease_out"
    if easing.startswith("ease_in"):
        return "ease_in"
    return easing


def compare(manifest, reverse_dir):
    """目标元素动画 vs 成片实测。返回偏差表。"""
    elements = read_json(os.path.join(reverse_dir, "elements.json"))["elements"]
    anims = {a["element_id"]: a["animation"]
             for a in read_json(os.path.join(reverse_dir, "animations.json"))["animations"]}
    deviations = []
    for shot in manifest["shots"]:
        targets = [e for e in shot.get("elements", []) if e.get("animation")]
        # 时间窗重叠的实测元素
        cands = [e for e in elements
                 if e["start"] < shot["end"] and e["end"] > shot["start"]]
        used = set()
        for t in targets:
            tp = t.get("position", [0.5, 0.5])
            best, best_d = None, 1e9
            for e in cands:
                if e["element_id"] in used:
                    continue
                if t["kind"] == "text" and e["type"] != "text":
                    continue
                d = sum((a - b) ** 2 for a, b in zip(e["position"], tp)) ** 0.5
                if d < best_d:
                    best, best_d = e, d
            if best is None or best_d > 0.3:
                deviations.append({"shot_id": shot["shot_id"], "element": t["element_id"],
                                   "attribute": "presence", "target": "存在",
                                   "actual": "未匹配到实测元素", "deviation": None,
                                   "suggestion": "检查渲染是否丢元素或逆向是否漏检",
                                   "auto_fixable": False})
                continue
            used.add(best["element_id"])
            a = anims.get(best["element_id"], {})
            ta = t["animation"]
            # 时长
            if ta.get("duration") and a.get("duration") is not None:
                dev = round(a["duration"] - ta["duration"], 3)
                if abs(dev) > TOL["duration"]:
                    # 实测偏短多为透明度阈值延迟，可补偿；实测偏长可能含静止段，先复核
                    shorter = dev < 0
                    deviations.append({"shot_id": shot["shot_id"], "element": t["element_id"],
                                       "matched": best["element_id"], "attribute": "duration",
                                       "target": ta["duration"], "actual": a["duration"],
                                       "deviation": dev,
                                       "suggestion": "实测偏短：按偏差补偿进入时长" if shorter
                                       else "实测偏长：可能含静止段或遮挡，先复核不自动改",
                                       "auto_fixable": shorter})
            # 方向
            if ta.get("direction"):
                actual_dir = a.get("direction")
                if actual_dir != ta["direction"]:
                    deviations.append({"shot_id": shot["shot_id"], "element": t["element_id"],
                                       "matched": best["element_id"], "attribute": "direction",
                                       "target": ta["direction"], "actual": actual_dir,
                                       "deviation": "方向不一致",
                                       "suggestion": "检查位移向量符号", "auto_fixable": True})
            # 缓动族
            if ta.get("easing") and a.get("slide"):
                tf, af = _family(ta["easing"]), _family(a["slide"]["easing"]["name"])
                if tf != af:
                    deviations.append({"shot_id": shot["shot_id"], "element": t["element_id"],
                                       "matched": best["element_id"], "attribute": "easing",
                                       "target": ta["easing"], "actual": a["slide"]["easing"]["name"],
                                       "deviation": "缓动族不一致",
                                       "suggestion": "曲线拟合可能受采样窗口截断影响，先复核再改",
                                       "auto_fixable": False})
            # 终点位置
            dev_pos = [round(best["position"][i] - tp[i], 4) for i in range(2)]
            if max(abs(d) for d in dev_pos) > TOL["position"]:
                deviations.append({"shot_id": shot["shot_id"], "element": t["element_id"],
                                   "matched": best["element_id"], "attribute": "position",
                                   "target": tp, "actual": best["position"],
                                   "deviation": dev_pos,
                                   "suggestion": "位置偏移；检查画布比例与锚点", "auto_fixable": True})
    return deviations


def apply_fixes(manifest, deviations):
    """只修可自动修复且定义明确的项。返回 (修正清单, 修复记录)。"""
    fixed = copy.deepcopy(manifest)
    log = []
    by_key = {}
    for s in fixed["shots"]:
        for e in s.get("elements", []):
            by_key[(s["shot_id"], e["element_id"])] = e
    for d in deviations:
        if not d.get("auto_fixable") or d.get("deviation") is None:
            continue
        e = by_key.get((d["shot_id"], d["element"]))
        if e is None:
            continue
        if d["attribute"] == "duration":
            # 测量偏短多为透明度阈值延迟：按偏差补偿，但不超过原时长 1.5 倍
            comp = min(-d["deviation"], e["animation"]["duration"] * 0.5)
            if comp > 0.05:
                e["animation"]["duration"] = round(e["animation"]["duration"] + comp, 3)
                log.append({"element": d["element"], "fix": "duration",
                            "added_seconds": round(comp, 3)})
        elif d["attribute"] == "direction":
            # 目标分镜是真值来源：实测方向不一致时把元素设回目标方向
            e["animation"]["direction"] = d["target"]
            log.append({"element": d["element"], "fix": "direction",
                        "set_to": e["animation"]["direction"]})
        elif d["attribute"] == "position":
            e["position"] = [round(e["position"][i] - d["deviation"][i], 4) for i in range(2)]
            log.append({"element": d["element"], "fix": "position", "set_to": e["position"]})
    return fixed, log


def correct_project(project_dir, backend_name="element", log=print):
    """完整纠偏：再逆向 → 偏差表 → 修复 → 渲染 v2（不覆盖原片）。"""
    from ..intake.manager import intake
    from ..analysis.engine import analyze_project
    from ..render.registry import get_backend
    from ..reverse.engine import reverse_project

    manifest = read_json(os.path.join(project_dir, "replication", "render_manifest.json"))
    film = os.path.join(project_dir, "output", "new_video.mp4")
    if not os.path.isfile(film):
        raise err("STAGE_FAILED", "没有成片可纠偏：%s" % film)
    cdir = os.path.join(project_dir, "correction")
    os.makedirs(cdir, exist_ok=True)
    rproj = os.path.join(cdir, "reverse_proj")
    log("纠偏 1/4 对成片再逆向…")
    intake(film, rproj)
    analyze_project(rproj, moodreel_repo=None, log=lambda *a: None)
    reverse_project(rproj, log=lambda *a: None)
    log("纠偏 2/4 对比目标与实测…")
    deviations = compare(manifest, os.path.join(rproj, "reverse"))
    write_json(os.path.join(cdir, "deviations.json"),
               {"tolerances": TOL, "count": len(deviations), "deviations": deviations})
    fixed, fixes = apply_fixes(manifest, deviations)
    write_json(os.path.join(cdir, "manifest_v2.json"), fixed)
    out2 = os.path.join(project_dir, "output", "new_video_v2.mp4")
    if fixes:
        log("纠偏 3/4 自动修复 %d 项，渲染 v2…" % len(fixes))
        backend = get_backend(backend_name)
        if backend is None:
            raise err("BACKEND_UNAVAILABLE", backend_name)
        backend.render(fixed, out2, log=lambda *a: None)
    else:
        log("纠偏 3/4 无可自动修复项，不渲染 v2")
    lines = ["# 纠偏报告", "",
             "偏差 %d 项；自动修复 %d 项。" % (len(deviations), len(fixes)),
             "原成片保留：%s" % film,
             ("新版本：%s" % out2) if fixes else "未生成新版本（无可行修复）", "",
             "| 镜头 | 元素 | 属性 | 目标 | 实际 | 偏差 | 可自动修复 |",
             "|---|---|---|---|---|---|---|"]
    for d in deviations:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            d["shot_id"], d["element"], d["attribute"], d["target"],
            d["actual"], d["deviation"], d["auto_fixable"]))
    lines += ["", "纪律：缓动族偏差不自动改（拟合受采样窗口影响）；修复只生成新版本。"]
    write_text(os.path.join(cdir, "CORRECTION.md"), "\n".join(lines))
    log("纠偏 4/4 完成")
    return {"deviations": len(deviations), "fixes": len(fixes),
            "v2": out2 if fixes else None, "original_kept": film}