"""VRA 命令行入口。python -m vra <命令>。

闭环：intake → analyze → learn → replicate → render → qc → feedback。
"""

import argparse
import json
import os
import sys

from . import __version__
from .errors import VRAError


def _p(*parts):
    return os.path.join(*parts)


def cmd_intake(a):
    from .intake.manager import intake
    rec = intake(a.source, a.project)
    print(json.dumps(rec, ensure_ascii=False, indent=1))


def cmd_analyze(a):
    from .analysis.engine import analyze_project
    from .moodreel_bridge import find_repo
    from .taskmgr import TaskManager
    tm = TaskManager(a.project)
    outputs = [_p(a.project, "analysis", f) for f in
               ("shots.json", "shot_structure.json", "color_profile.json", "typography.json",
                "motion_analysis.json", "audio_analysis.json", "semantic_analysis.json", "INDEX.md")]
    if tm.is_done("analyze", outputs, a.force):
        tm.log("analyze", "已有完整产物，跳过（--force 重跑）")
        return
    repo = find_repo(a.moodreel) if not a.no_moodreel else None
    try:
        res = analyze_project(a.project, moodreel_repo=repo, log=lambda m: tm.log("analyze", m))
        tm.stage_done("analyze", outputs)
        print(json.dumps(res, ensure_ascii=False))
    except VRAError as e:
        tm.stage_failed("analyze", e.to_dict())
        raise


def cmd_reverse(a):
    from .reverse.engine import reverse_project
    from .taskmgr import TaskManager
    tm = TaskManager(a.project)
    outputs = [_p(a.project, "reverse", f) for f in
               ("elements.json", "animations.json", "timeline.json", "evidence.json",
                "hypotheses.json", "investigation_log.json", "REVERSE.md")]
    if tm.is_done("reverse", outputs, a.force):
        tm.log("reverse", "已有完整产物，跳过（--force 重跑）")
        return
    budget = {}
    if a.max_rounds is not None:
        budget["max_rounds"] = a.max_rounds
    if a.max_frames is not None:
        budget["base_max_frames"] = a.max_frames
    if a.timeout is not None:
        budget["timeout_seconds"] = a.timeout
    try:
        res = reverse_project(a.project, budget=budget,
                              log=lambda m: tm.log("reverse", m))
        tm.stage_done("reverse", outputs)
        print(json.dumps(res, ensure_ascii=False))
    except VRAError as e:
        tm.stage_failed("reverse", e.to_dict())
        raise


def cmd_learn(a):
    from .knowledge.store import KnowledgeBase
    from .style.learn import learn_multi, learn_single
    from .schema import read_json
    kb = KnowledgeBase(a.knowledge)
    vids = [read_json(_p(p, "source.json"))["asset_id"] for p in a.projects]
    if len(a.projects) == 1:
        rules = learn_single(a.projects[0], vids[0])
        extra = {}
    else:
        multi = learn_multi(a.projects, vids)
        rules = multi["common"] + [r for rs in multi["per_video_unique"].values() for r in rs]
        extra = {"conflicts": multi["conflicts"], "coverage": multi["coverage"]}
    sid = kb.save_style(a.name, rules, vids, tags=a.tags, meta=extra)
    kb.record_learning({"projects": a.projects, "video_ids": vids, "style_id": sid,
                        "rule_count": len(rules)})
    kb.close()
    print(json.dumps({"style_id": sid, "rules": len(rules), **extra}, ensure_ascii=False))


def cmd_styles(a):
    from .knowledge.store import KnowledgeBase
    kb = KnowledgeBase(a.knowledge)
    if a.search or a.category:
        out = kb.search(query=a.search, category=a.category)
    else:
        out = kb.list_styles()
    kb.close()
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_assets(a):
    from .assets import AssetManager
    am = AssetManager(a.assets)
    if a.action == "import":
        meta = am.import_asset(a.path, name=a.name, tags=a.tags, license_note=a.license)
        print(json.dumps(meta, ensure_ascii=False))
    else:
        print(json.dumps(am.list_assets(), ensure_ascii=False, indent=1))


def cmd_replicate(a):
    from .assets import AssetManager
    from .knowledge.store import KnowledgeBase
    from .replication.content import load_content
    from .replication.planner import build_manifest, plan_storyboard
    from .schema import write_json
    from .taskmgr import TaskManager
    kb = KnowledgeBase(a.knowledge)
    style = kb.get_style(a.style)
    rules = [r for r in style["rules"] if r["status"] != "deprecated"]
    content = load_content(a.text)
    am = AssetManager(a.asset_dir) if a.asset_dir else None
    if a.element_level:
        from .replication.elements import plan_element_storyboard
        ref = _p(a.reference, "reverse") if a.reference else None
        if ref and not os.path.isdir(ref):
            from .errors import err
            raise err("STAGE_FAILED", "参考项目没有 reverse 产物，先跑 vra reverse")
        sb = plan_element_storyboard(content, rules, reference_reverse=ref,
                                     canvas=(a.width, a.height), fps=a.fps, asset_manager=am)
    else:
        sb = plan_storyboard(content, rules, canvas=(a.width, a.height), fps=a.fps, asset_manager=am)
    tm = TaskManager(a.project)
    rdir = _p(a.project, "replication")
    write_json(_p(rdir, "content.json"), content)
    tracks = [{"path": os.path.abspath(t), "start_seconds": 0.0} for t in (a.audio or [])]
    if a.tts:
        from .media import audio_duration
        from .providers import synthesize
        adir = _p(rdir, "audio")
        os.makedirs(adir, exist_ok=True)
        t = 0.0
        tts_tracks = []
        for s in sb["shots"]:
            apath = _p(adir, s["shot_id"] + ".mp3")
            r = synthesize(s["voiceover"], apath)
            if r["status"] != "OK":
                from .errors import err
                raise err("PROVIDER_UNAVAILABLE", r.get("reason"))
            adur = audio_duration(apath)
            dur = round(adur + 0.15, 3)
            s["start"], s["end"] = round(t, 3), round(t + dur, 3)
            tts_tracks.append({"path": os.path.abspath(apath), "start_seconds": round(t, 3)})
            t += dur
            tm.log("replicate", "TTS %s 实测 %.2fs" % (s["shot_id"], adur))
        sb["total_seconds"] = round(t, 3)
        sb["note"] = (sb.get("note") or "") + "；镜长以 TTS 实测音频时长为准"
        tracks = tts_tracks + tracks
    write_json(_p(rdir, "storyboard.json"), sb)
    mpath = build_manifest(a.project, sb, style_id=a.style, audio_tracks=tracks)
    kb.record_usage(a.style, sorted({rid for s in sb["shots"] for rid in s["style_rules"]}),
                    tm.state["task_id"])
    kb.close()
    tm.stage_done("replicate", [_p(rdir, "storyboard.json"), mpath])
    print(json.dumps({"manifest": mpath, "shots": len(sb["shots"]),
                      "total_seconds": sb["total_seconds"]}, ensure_ascii=False))


def cmd_render(a):
    from .render.registry import get_backend
    from .schema import read_json
    from .taskmgr import TaskManager
    tm = TaskManager(a.project)
    manifest = read_json(_p(a.project, "replication", "render_manifest.json"))
    backend = get_backend(a.backend)
    if backend is None:
        from .errors import err
        raise err("BACKEND_UNAVAILABLE", a.backend)
    out = _p(a.project, "output", "new_video.mp4")
    try:
        backend.render(manifest, out, log=lambda m: tm.log("render", m))
        tm.stage_done("render", [out])
        print(json.dumps({"output": out, "backend": a.backend}, ensure_ascii=False))
    except VRAError as e:
        tm.stage_failed("render", e.to_dict())
        tm.log("render", "失败但保留分镜/时间轴/manifest：%s" % e.message)
        raise


def cmd_qc(a):
    from .qc import run_qc
    from .taskmgr import TaskManager
    rules = None
    if a.knowledge and a.style:
        from .knowledge.store import KnowledgeBase
        kb = KnowledgeBase(a.knowledge)
        rules = kb.get_style(a.style)["rules"]
        kb.close()
    tm = TaskManager(a.project)
    report = run_qc(a.project, style_rules=rules, log=lambda m: tm.log("qc", m))
    tm.stage_done("qc", [_p(a.project, "qc", "quality_report.json")])
    print(json.dumps({"passed": report["passed"], "total": report["total"],
                      "top_fixes": report["top_fixes"]}, ensure_ascii=False))


def cmd_feedback(a):
    from .knowledge.store import KnowledgeBase
    kb = KnowledgeBase(a.knowledge)
    params = json.loads(a.params) if a.params else None
    res = kb.update_rule(a.style, a.rule, new_params=params,
                         new_status="confirmed" if a.confirm else None,
                         note=a.note or "user feedback")
    kb.close()
    print(json.dumps({"version": res["version"], "rule_id": a.rule,
                      "status": res["rule"]["status"]}, ensure_ascii=False))


def cmd_backends(a):
    from .providers import asr_status, tts_status
    from .render.registry import available_backends
    out = available_backends()
    out["asr"] = asr_status()
    out["tts"] = tts_status()
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_correct(a):
    from .replication.correct import correct_project
    from .taskmgr import TaskManager
    tm = TaskManager(a.project)
    try:
        res = correct_project(a.project, backend_name=a.backend,
                              log=lambda m: tm.log("correct", m))
        tm.stage_done("correct", [_p(a.project, "correction", "deviations.json"),
                                  _p(a.project, "correction", "CORRECTION.md")])
        print(json.dumps(res, ensure_ascii=False))
    except VRAError as e:
        tm.stage_failed("correct", e.to_dict())
        raise


def cmd_run(a):
    """端到端：intake → analyze → learn → replicate → render → qc。"""
    from .taskmgr import TaskManager
    tm = TaskManager(a.project)
    steps = []

    def step(name, fn):
        try:
            fn()
            steps.append((name, "PASS"))
        except VRAError as e:
            steps.append((name, "FAIL: %s %s" % (e.code, e.message)))
            raise

    ns = argparse.Namespace(source=a.source, project=a.project)
    if not tm.is_done("intake", [_p(a.project, "source.json")], a.force):
        step("intake", lambda: cmd_intake(ns))
        tm.stage_done("intake", [_p(a.project, "source.json")])
    ns = argparse.Namespace(project=a.project, moodreel=a.moodreel,
                            no_moodreel=a.no_moodreel, force=a.force)
    step("analyze", lambda: cmd_analyze(ns))
    style_id = a.style
    if not style_id:
        from .knowledge.store import KnowledgeBase
        from .schema import read_json
        kb = KnowledgeBase(a.knowledge)
        vid = read_json(_p(a.project, "source.json"))["asset_id"]
        existing = [s for s in kb.list_styles() if vid in s["video_ids"]]
        kb.close()
        if existing and not a.force:
            style_id = existing[0]["style_id"]
            tm.log("learn", "该视频已有风格 %s，复用" % style_id)
        else:
            ns = argparse.Namespace(projects=[a.project], knowledge=a.knowledge,
                                    name=a.name or "auto_style", tags=a.tags)
            out = {}
            def _learn():
                from .style.learn import learn_single
                kb2 = KnowledgeBase(a.knowledge)
                rules = learn_single(a.project, vid)
                out["sid"] = kb2.save_style(a.name or "auto_style", rules, [vid], tags=a.tags)
                kb2.close()
            step("learn", _learn)
            style_id = out["sid"]
    ns = argparse.Namespace(knowledge=a.knowledge, style=style_id, text=a.text,
                            project=a.project, asset_dir=a.asset_dir,
                            width=a.width, height=a.height, fps=a.fps, audio=a.audio)
    step("replicate", lambda: cmd_replicate(ns))
    ns = argparse.Namespace(project=a.project, backend=a.backend)
    step("render", lambda: cmd_render(ns))
    ns = argparse.Namespace(project=a.project, knowledge=a.knowledge, style=style_id)
    step("qc", lambda: cmd_qc(ns))
    print(json.dumps({"steps": steps, "style_id": style_id,
                      "output": _p(a.project, "output", "new_video.mp4")}, ensure_ascii=False))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vra", description="VRA · 逆影万物 — 视频逆向工程与智能复刻")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("intake", help="视频入口：URL 或本地文件")
    s.add_argument("source")
    s.add_argument("--project", required=True)
    s.set_defaults(fn=cmd_intake)

    s = sub.add_parser("analyze", help="深度分析")
    s.add_argument("--project", required=True)
    s.add_argument("--moodreel", help="moodreel 仓库路径")
    s.add_argument("--no-moodreel", action="store_true", help="强制用内置检测器")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("reverse", help="元素级逆向：追踪/动画测量/调查循环/时间轴")
    s.add_argument("--project", required=True)
    s.add_argument("--max-rounds", type=int, help="最大调查轮数（默认 2）")
    s.add_argument("--max-frames", type=int, help="基础采样帧上限（默认 480）")
    s.add_argument("--timeout", type=int, help="调查超时秒数（默认 600）")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_reverse)

    s = sub.add_parser("learn", help="风格学习（单/多视频）")
    s.add_argument("projects", nargs="+")
    s.add_argument("--knowledge", required=True)
    s.add_argument("--name", required=True)
    s.add_argument("--tags", nargs="*", default=[])
    s.set_defaults(fn=cmd_learn)

    s = sub.add_parser("styles", help="风格列表 / 检索")
    s.add_argument("--knowledge", required=True)
    s.add_argument("--search")
    s.add_argument("--category")
    s.set_defaults(fn=cmd_styles)

    s = sub.add_parser("assets", help="素材导入 / 列表")
    s.add_argument("action", choices=["import", "list"])
    s.add_argument("path", nargs="?")
    s.add_argument("--assets", required=True, help="素材库目录")
    s.add_argument("--name")
    s.add_argument("--tags", nargs="*", default=[])
    s.add_argument("--license")
    s.set_defaults(fn=cmd_assets)

    s = sub.add_parser("replicate", help="新内容 + 旧风格 → 分镜与渲染清单")
    s.add_argument("--knowledge", required=True)
    s.add_argument("--style", required=True)
    s.add_argument("--text", required=True, help="文案文件路径或直接文本")
    s.add_argument("--project", required=True)
    s.add_argument("--asset-dir")
    s.add_argument("--width", type=int, default=1920)
    s.add_argument("--height", type=int, default=1080)
    s.add_argument("--fps", type=int, default=30)
    s.add_argument("--audio", nargs="*", help="口播/音乐音频文件")
    s.add_argument("--element-level", action="store_true", help="元素级分镜（动画参数迁移）")
    s.add_argument("--reference", help="参考项目路径（需已有 reverse 产物）")
    s.add_argument("--tts", action="store_true", help="TTS 配音并按实测音频时长定镜长")
    s.set_defaults(fn=cmd_replicate)

    s = sub.add_parser("render", help="渲染成片")
    s.add_argument("--project", required=True)
    s.add_argument("--backend", default="ffmpeg")
    s.set_defaults(fn=cmd_render)

    s = sub.add_parser("qc", help="质量评估")
    s.add_argument("--project", required=True)
    s.add_argument("--knowledge")
    s.add_argument("--style")
    s.set_defaults(fn=cmd_qc)

    s = sub.add_parser("feedback", help="确认/修改规则（版本化）")
    s.add_argument("--knowledge", required=True)
    s.add_argument("--style", required=True)
    s.add_argument("--rule", required=True)
    s.add_argument("--confirm", action="store_true")
    s.add_argument("--params", help="新参数 JSON")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_feedback)

    s = sub.add_parser("backends", help="渲染后端与 ASR/TTS 可用性")
    s.set_defaults(fn=cmd_backends)

    s = sub.add_parser("correct", help="自动纠偏：成片再逆向→偏差表→修复→v2（不覆盖原片）")
    s.add_argument("--project", required=True)
    s.add_argument("--backend", default="element")
    s.set_defaults(fn=cmd_correct)

    s = sub.add_parser("run", help="端到端闭环")
    s.add_argument("source")
    s.add_argument("--project", required=True)
    s.add_argument("--knowledge", required=True)
    s.add_argument("--text", required=True)
    s.add_argument("--name")
    s.add_argument("--tags", nargs="*", default=[])
    s.add_argument("--style", help="复用已有风格 ID")
    s.add_argument("--moodreel")
    s.add_argument("--no-moodreel", action="store_true")
    s.add_argument("--asset-dir")
    s.add_argument("--backend", default="ffmpeg")
    s.add_argument("--width", type=int, default=1920)
    s.add_argument("--height", type=int, default=1080)
    s.add_argument("--fps", type=int, default=30)
    s.add_argument("--audio", nargs="*")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_run)

    a = ap.parse_args(argv)
    try:
        a.fn(a)
        return 0
    except VRAError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())