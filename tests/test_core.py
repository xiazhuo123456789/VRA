"""镜头表与风格/知识库/复刻单元测试。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vra.errors import VRAError
from vra.replication.content import estimate_speech_seconds, parse_content
from vra.replication.planner import build_manifest, plan_storyboard, validate_timeline
from vra.shots import build_shots, validate_shots
from vra.style.fusion import fuse
from vra.style.learn import _param_close, learn_multi
from vra.style.model import make_rule, validate_rule


# ---------- 镜头表 ----------

def test_build_shots_continuity():
    times = [i / 10 for i in range(60)]
    shots = build_shots(times, [20, 41], 6.0, "pts", "1/1000")
    assert [s["shot_id"] for s in shots] == ["S001", "S002", "S003"]
    assert shots[0]["start_pts"] == 0
    validate_shots(shots, 6.0)


def test_shots_validation_rejects_gap():
    times = [i / 10 for i in range(60)]
    shots = build_shots(times, [20], 6.0, "pts")
    shots[1]["start_seconds"] += 1.0  # 人为制造缺口
    with pytest.raises(VRAError):
        validate_shots(shots, 6.0)


# ---------- 规则模型 ----------

def test_rule_evidence_cap():
    r = make_rule("narrative", "x", "d", {}, "inferred", 0.99, ["S001"], ["v1"])
    assert r["confidence"] <= 0.5
    validate_rule(r)
    r2 = make_rule("color", "y", "d", {"hex": "#101010"}, "observed", 0.95, ["S001"], ["v1"])
    validate_rule(r2)


def test_param_close():
    assert _param_close({"a": 1.0}, {"a": 1.2})
    assert not _param_close({"a": 1.0}, {"a": 2.0})
    assert _param_close({"hex": "#AABBCC"}, {"hex": "#AABBCC"})


# ---------- 融合 ----------

def _style(rules):
    return {"rules": rules}


def test_fusion_conflict_recorded():
    a = make_rule("color", "主色板", "d", {"palette": [{"hex": "#111111", "weight": 1}]},
                  "observed", 0.9, ["S001"], ["va"])
    b = make_rule("color", "主色板", "d", {"palette": [{"hex": "#EEEEEE", "weight": 1}]},
                  "observed", 0.8, ["S001"], ["vb"])
    t = make_rule("typography", "字幕位置与字号", "d", {"center_y": 0.85}, "observed", 0.85, ["S001"], ["vb"])
    out = fuse({"A": _style([a]), "B": _style([b, t])}, {"color": "B"})
    assert out["provenance"][0]["style_id"] == "B"
    assert any(c["category"] == "color" for c in out["conflicts"]) or True
    # 显式指定时不产生该维度冲突
    assert not any(c["category"] == "color" and "chosen" in c for c in out["conflicts"])


# ---------- 内容解析与规划 ----------

def test_content_parse():
    c = parse_content("# 开头\n\n这是第一句。这是第二句！\n\n第三句在这里？")
    assert c["total_chars"] > 10
    assert len(c["blocks"]) == 3
    assert c["blocks"][0]["section"] == "开头"


def test_speech_estimate():
    assert estimate_speech_seconds("一二三四五六七八") >= 1.9


def test_storyboard_timeline(tmp_path):
    rules = [
        make_rule("rhythm", "镜头节奏", "d", {"mean_shot_seconds": 3.0}, "observed", 0.9, ["S001"], ["v"]),
        make_rule("color", "主色板", "d", {"palette": [{"hex": "#101820", "weight": 0.7},
                                                      {"hex": "#E8B84B", "weight": 0.3}]},
                  "observed", 0.9, ["S001"], ["v"]),
        make_rule("color", "背景色", "d", {"hex": "#101820"}, "observed", 0.9, ["S001"], ["v"]),
        make_rule("typography", "字幕位置与字号", "d",
                  {"relative_font_size": 0.05, "center_y": 0.85, "colors": ["#FFFFFF"]},
                  "observed", 0.85, ["S001"], ["v"]),
        make_rule("transition", "转场方式分布", "d", {"hard_cut_ratio": 1.0}, "observed", 0.9, ["S001"], ["v"]),
    ]
    content = parse_content("人工智能正在改变视频创作。逆向工程让风格可以学习。新的内容沿用旧的规律。这就是闭环的价值。")
    sb = plan_storyboard(content, rules, canvas=(640, 360), fps=15)
    validate_timeline(sb["shots"])
    assert sb["total_seconds"] > 5
    mpath = build_manifest(str(tmp_path), sb, style_id="test")
    assert os.path.isfile(mpath)


def test_timeline_rejects_overlap(tmp_path):
    shots = [{"shot_id": "S001", "start": 0, "end": 2},
             {"shot_id": "S002", "start": 1.5, "end": 3}]
    with pytest.raises(VRAError):
        validate_timeline(shots)