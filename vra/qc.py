"""质量评估与自动纠偏。方案 §十二。

技术检查 + 风格一致性对比 → quality_report.json + QC.md。
每条检查带 target_rule、观察值、目标值、差异和可执行改法。
"""

import os

import numpy as np

from .errors import err
from .media import frame_times, probe
from .schema import read_json, write_json, write_text
from .shots import detect_cuts


def _check(cid, dim, rule, observed, target, ok, fix=None, severity="minor"):
    return {"check_id": cid, "dimension": dim, "target_rule": rule,
            "observed_value": observed, "target_value": target,
            "passed": bool(ok), "severity": severity,
            "fix": fix if not ok else None}


def technical_checks(video, manifest):
    """可解码、时长、分辨率、帧率、音轨、黑屏、冻结帧。"""
    checks = []
    info, _ = probe(video)
    v = info["video"]
    want_w = manifest["canvas"]["width"]
    want_h = manifest["canvas"]["height"]
    checks.append(_check("QC_TECH_RES", "technical", "canvas",
                         "%dx%d" % (v["width"], v["height"]), "%dx%d" % (want_w, want_h),
                         v["width"] == want_w and v["height"] == want_h,
                         "检查 render_manifest.canvas 与后端缩放参数", "major"))
    want_dur = manifest["total_seconds"]
    # dissolve 会吃掉转场时长
    trans_total = sum(s.get("transition_seconds", 0) for s in manifest["shots"][:-1])
    lo = want_dur - trans_total - 0.5
    hi = want_dur + 0.5
    checks.append(_check("QC_TECH_DUR", "technical", "timeline",
                         round(info["duration"], 2), "%.2f–%.2f" % (lo, hi),
                         lo <= info["duration"] <= hi,
                         "核对每镜 -t 与 xfade offset；音频 -shortest 可能截断", "major"))
    fps_ok = abs((v["fps"] or 0) - manifest["fps"]) < 1.0
    checks.append(_check("QC_TECH_FPS", "technical", "fps", v["fps"], manifest["fps"],
                         fps_ok, "统一 -r 参数", "minor"))
    checks.append(_check("QC_TECH_AUD", "technical", "audio_track",
                         "有" if info["audio"] else "无", "有（可为静音）",
                         info["audio"] is not None, "补 anullsrc 静音轨", "major"))
    # 黑屏 / 冻结帧：流式灰度
    from .frames import decode_gray
    times, _ = frame_times(video)
    frames = {}
    for i, f in decode_gray(video, 160, meta=info):
        frames[i] = f.astype(np.uint8)
        if len(frames) > 12000:
            break
    # 黑屏判定：纯黑且无内容（std 极低）。深色风格底 + 文字不算黑屏；
    # 清单里声明的 fade_in 起始窗口是有意黑场，排除。
    fade_windows = [(s["start"], s["start"] + s.get("motion", {}).get("duration", 0.4))
                    for s in manifest["shots"] if s.get("motion", {}).get("type") == "fade_in"]
    def _in_fade(t):
        return any(a <= t < b for a, b in fade_windows)
    black = [times[i] for i in frames
             if float(frames[i].mean()) < 6.0 and float(frames[i].std()) < 1.5
             and not _in_fade(times[i])]
    black_seconds = len(black) / max(1, manifest["fps"])
    checks.append(_check("QC_TECH_BLACK", "technical", "no_black_frames",
                         "%.2fs 黑屏" % black_seconds,
                         "意外黑屏 ≤ 0.10s（片头单帧伪影容忍）", black_seconds <= 0.10,
                         "检查对应镜头卡片背景与 fade 参数", "major"))
    # 冻结帧：连续 >2.5s 帧差≈0 且该镜声明了运动
    frozen_spans = []
    run_start = None
    prev = None
    moving_shots = {s["shot_id"] for s in manifest["shots"]
                    if s.get("motion", {}).get("type") in ("scale_in", "pan", "zoom")}
    for i in sorted(frames):
        if prev is not None:
            d = float(np.abs(frames[i].astype(np.float32) - frames[prev].astype(np.float32)).mean())
            t = times[i]
            in_moving = any(s["start"] <= t < s["end"] and s["shot_id"] in moving_shots
                            for s in manifest["shots"])
            if d < 0.05 and in_moving:
                if run_start is None:
                    run_start = t
            else:
                if run_start is not None and times[prev] - run_start > 2.5:
                    frozen_spans.append((round(run_start, 2), round(times[prev], 2)))
                run_start = None
        prev = i
    checks.append(_check("QC_TECH_FREEZE", "technical", "no_unexpected_freeze",
                         frozen_spans or "无", "声明运动的镜头不应冻结 >2.5s",
                         not frozen_spans, "检查 zoompan 表达式与输入帧率", "minor"))
    return checks, info, frames, times


def style_checks(video, info, frames, times, manifest, style_rules):
    """色彩 / 节奏 / 字幕位置对比目标风格。"""
    from .analysis.visual import analyze_color
    from .frames import grab_frame
    import tempfile
    checks = []
    by_cat = {}
    for r in style_rules or []:
        by_cat.setdefault(r["category"], []).append(r)

    # 色彩：抽 3 帧测主色，与目标色板比 RGB 距离
    palette_rule = next((r for cat in ("color",) for r in by_cat.get(cat, [])
                         if r["name"] == "主色板"), None)
    if palette_rule:
        targets = [p["hex"] for p in palette_rule["parameters"]["palette"]]
        def rgb(h):
            h = h.lstrip("#")
            return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=float)
        tgt = np.stack([rgb(h) for h in targets])
        dists = []
        with tempfile.TemporaryDirectory() as td:
            for t in np.linspace(0.2, max(0.3, info["duration"] - 0.3), 3):
                fp = os.path.join(td, "f_%0.1f.jpg" % t)
                grab_frame(video, float(t), fp, width=320)
                c = analyze_color(fp, k=5)
                for p in c["palette"][:3]:
                    v = rgb(p["hex"])
                    dists.append(float(np.min(np.linalg.norm(tgt - v, axis=1))))
        mean_dist = round(float(np.mean(dists)), 1) if dists else 999
        checks.append(_check("QC_STYLE_COLOR", "color", palette_rule["rule_id"],
                             "主色平均 RGB 距离 %.1f" % mean_dist, "<= 60",
                             mean_dist <= 60,
                             "把 manifest.visual.background/palette 改回目标 HEX", "major"))
    # 节奏：实测切点数 vs 分镜数
    cuts = detect_cuts(times, frames)
    n_actual = len(cuts) + 1
    n_want = len(manifest["shots"])
    checks.append(_check("QC_STYLE_RHYTHM", "rhythm", "storyboard",
                         "%d 镜" % n_actual, "%d 镜" % n_want,
                         abs(n_actual - n_want) <= max(1, n_want // 4),
                         "切点检测阈值 40 可能把 zoompan 运动误判为切；人工核对差异镜", "minor"))
    # 字幕位置：OCR 一帧，看文字中心 y
    typo_rule = next((r for r in by_cat.get("typography", []) if "字幕" in r["name"]), None)
    if typo_rule:
        from .analysis.typography import analyze_keyframe
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "mid.jpg")
            grab_frame(video, info["duration"] * 0.5, fp)
            # 小字号字幕先放大 2 倍再 OCR，提高识别率
            from PIL import Image
            with Image.open(fp) as im:
                im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(fp)
            res = analyze_keyframe(fp, "MID", info["duration"] * 0.5)
            subs = [r for r in res.get("regions", []) if r["kind"] == "subtitle"]
            if subs:
                y = float(np.mean([r["center"][1] for r in subs]))
                target_y = typo_rule["parameters"]["center_y"]
                checks.append(_check("QC_STYLE_SUBPOS", "typography", typo_rule["rule_id"],
                                     round(y, 3), round(target_y, 3),
                                     abs(y - target_y) <= 0.12,
                                     "调整 manifest.visual.subtitle_center_y", "minor"))
            else:
                checks.append(_check("QC_STYLE_SUBPOS", "typography", typo_rule["rule_id"],
                                     "OCR 未识别到字幕", "center_y≈%.2f" % typo_rule["parameters"]["center_y"],
                                     False, "确认字幕字号/对比度；OCR 失败不等于没有字幕", "minor"))
    return checks


def run_qc(project_dir, manifest_path=None, style_rules=None, log=print):
    manifest_path = manifest_path or os.path.join(project_dir, "replication", "render_manifest.json")
    manifest = read_json(manifest_path)
    out_video = os.path.join(project_dir, "output", "new_video.mp4")
    if not os.path.isfile(out_video):
        raise err("RENDER_FAILED", "成片不存在：%s；先跑渲染" % out_video)
    log("技术检查…")
    tech, info, frames, times = technical_checks(out_video, manifest)
    log("风格一致性…")
    style = style_checks(out_video, info, frames, times, manifest, style_rules)
    checks = tech + style
    failed = [c for c in checks if not c["passed"]]
    report = {
        "schema_version": "1.0",
        "video": out_video,
        "manifest": manifest_path,
        "total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed),
        "checks": checks,
        "top_fixes": [c["fix"] for c in sorted(failed, key=lambda c: c["severity"] != "major")[:3]],
    }
    qdir = os.path.join(project_dir, "qc")
    write_json(os.path.join(qdir, "quality_report.json"), report)
    lines = ["# VRA 质量报告", "",
             "通过 %d/%d。" % (report["passed"], report["total"]), "",
             "| 检查 | 维度 | 观察值 | 目标 | 结果 | 改法 |",
             "|---|---|---|---|---|---|"]
    for c in checks:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            c["check_id"], c["dimension"], c["observed_value"], c["target_value"],
            "PASS" if c["passed"] else "FAIL", c["fix"] or "—"))
    write_text(os.path.join(qdir, "QC.md"), "\n".join(lines))
    return report