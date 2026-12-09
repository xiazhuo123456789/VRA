"""集成测试：分析 → 学习 → 多视频共性 → 复刻 → 渲染 → 质检（小尺寸合成片）。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vra.analysis.engine import analyze_project
from vra.intake.manager import intake
from vra.knowledge.store import KnowledgeBase
from vra.qc import run_qc
from vra.render.ffmpeg_adapter import FFmpegAdapter
from vra.replication.content import parse_content
from vra.replication.planner import build_manifest, plan_storyboard
from vra.schema import read_json
from vra.style.learn import learn_multi, learn_single


@pytest.fixture(scope="module")
def analyzed(tmp_path_factory, clip_a):
    proj = str(tmp_path_factory.mktemp("proj_a"))
    intake(clip_a, proj)
    res = analyze_project(proj, moodreel_repo=None, log=lambda m: None)
    return proj, res


def test_analysis_products(analyzed):
    proj, res = analyzed
    adir = os.path.join(proj, "analysis")
    for f in ("media_info.json", "probe.json", "shots.json", "shot_structure.json",
              "color_profile.json", "composition.json", "typography.json",
              "motion_analysis.json", "camera_motion.json", "audio_analysis.json",
              "semantic_analysis.json", "INDEX.md"):
        assert os.path.isfile(os.path.join(adir, f)), f
    shots = read_json(os.path.join(adir, "shots.json"))["shots"]
    assert len(shots) == 3  # 合成片 3 段硬切
    assert res["time_source"] == "pts"
    color = read_json(os.path.join(adir, "color_profile.json"))["per_shot"]
    first = color["S001"]
    assert first["dominant_hex"].startswith("#")
    audio = read_json(os.path.join(adir, "audio_analysis.json"))
    assert audio["has_audio"] and audio["status"] == "ok"
    sem = read_json(os.path.join(adir, "semantic_analysis.json"))
    assert all(m["evidence_level"] in ("inferred", "derived", "observed")
               for m in sem["structure_markers"])


def test_learn_and_multi(analyzed, tmp_path, clip_b):
    proj, _ = analyzed
    rules = learn_single(proj, "v1")
    assert any(r["category"] == "color" for r in rules)
    assert any(r["category"] == "rhythm" for r in rules)
    proj2 = str(tmp_path / "proj_b")
    intake(clip_b, proj2)
    analyze_project(proj2, moodreel_repo=None, log=lambda m: None)
    multi = learn_multi([proj, proj2], ["v1", "v2"])
    assert multi["coverage"]["common_rules"] >= 2
    assert multi["coverage"]["videos"] == 2


def test_replicate_render_qc(analyzed, tmp_path):
    proj, _ = analyzed
    rules = learn_single(proj, "v1")
    kb = KnowledgeBase(str(tmp_path / "kb"))
    sid = kb.save_style("测试风格", rules, ["v1"])
    kb.close()
    kb = KnowledgeBase(str(tmp_path / "kb"))
    style = kb.get_style(sid)
    content = parse_content("这是一段全新的文案。它和参考片内容完全不同。风格却被完整迁移过来。")
    sb = plan_storyboard(content, style["rules"], canvas=(640, 360), fps=15)
    out_proj = str(tmp_path / "out")
    mpath = build_manifest(out_proj, sb, style_id=sid)
    manifest = read_json(mpath)
    adapter = FFmpegAdapter()
    out = os.path.join(out_proj, "output", "new_video.mp4")
    adapter.render(manifest, out, log=lambda m: None)
    assert os.path.isfile(out) and os.path.getsize(out) > 10000
    report = run_qc(out_proj, style_rules=style["rules"], log=lambda m: None)
    assert report["total"] >= 5
    assert os.path.isfile(os.path.join(out_proj, "qc", "QC.md"))
    # 分辨率必须精确命中
    res = next(c for c in report["checks"] if c["check_id"] == "QC_TECH_RES")
    assert res["passed"]
    kb.close()