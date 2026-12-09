"""2.x P1 验收：规则五类 / 禁止简单平均 / 知识库回滚导入 / 元素级复刻。"""
import json
import os

import pytest

from vra.knowledge.store import KnowledgeBase
from vra.style import learn as L
from vra.style.model import make_rule, validate_rule


# ---------- 规则五类 ----------
def test_rule_classes_field():
    r = make_rule("color", "背景色", "测试", {"hex": "#000000"}, "observed", 0.9,
                  ["S001"], ["v1"], rule_class="stable", support_videos=["v1", "v2"],
                  frequency=1.0, parameter_range={"x": {"min": 0, "max": 1}})
    assert validate_rule(r)
    assert r["rule_class"] == "stable" and r["frequency"] == 1.0
    with pytest.raises(AssertionError):
        make_rule("color", "x", "x", {}, "observed", 0.9, [], [], rule_class="bogus")


def test_classify_boundaries():
    assert L._classify(1.0, 0.1, False) == "stable"
    assert L._classify(1.0, 0.8, False) == "elastic"
    assert L._classify(0.5, 0.1, False) == "scene"
    assert L._classify(1.0, 0.1, True) == "conflict"


def test_no_color_averaging():
    """黑底和白底不能平均成灰底：聚类保留两个分支。"""
    pals = [[{"hex": "#000000", "weight": 1.0}], [{"hex": "#FFFFFF", "weight": 1.0}]]
    merged = L._merge_palettes(pals)
    hexes = {p["hex"] for p in merged}
    assert hexes == {"#000000", "#FFFFFF"}, merged
    assert "#808080" not in hexes


def test_param_range_and_spread():
    params = [{"duration": 0.4}, {"duration": 0.6}]
    rng = L._param_range(params)
    assert rng["duration"] == {"min": 0.4, "max": 0.6}
    assert 0.3 < L._spread(params) < 0.4


def test_learn_multi_classes(monkeypatch):
    """多视频聚合：稳定/弹性/冲突分类与 support/frequency 字段。"""
    def fake_single(project, vid):
        base = [make_rule("rhythm", "平均镜长", "镜长", {"mean_shot_seconds": 4.0},
                          "observed", 0.9, ["S001"], [vid]),
                make_rule("motion", "进入时长", "进入", {"duration": 0.4 if vid != "v3" else 1.2},
                          "observed", 0.9, ["S001"], [vid])]
        return base
    monkeypatch.setattr(L, "learn_single", fake_single)
    res = L.learn_multi(["p1", "p2", "v3dir"], ["v1", "v2", "v3"])
    by_name = {r["name"]: r for r in res["common"]}
    assert by_name["平均镜长"]["rule_class"] == "stable"
    assert by_name["平均镜长"]["frequency"] == 1.0
    assert by_name["平均镜长"]["support_videos"] == ["v1", "v2", "v3"]
    # 进入时长：v1/v2 一致（0.4），v3 离群（1.2）→ 冲突标记
    assert by_name["进入时长"]["rule_class"] == "conflict"
    assert res["conflicts"], "离群样本必须记录为冲突而不是静默丢弃"


# ---------- 知识库回滚 / 撤销 / 导入 ----------
def _kb(tmp_path):
    kb = KnowledgeBase(str(tmp_path / "kb"))
    r = make_rule("color", "背景色", "背景", {"hex": "#101418"}, "observed", 0.9,
                  ["S001"], ["v1"])
    sid = kb.save_style("测试风格", [r], ["v1"])
    return kb, sid, r


def test_undo_and_rollback(tmp_path):
    kb, sid, r = _kb(tmp_path)
    kb.update_rule(sid, r["rule_id"], new_params={"hex": "#FFFFFF"}, note="改白底")
    assert kb.get_style(sid)["rules"][0]["parameters"]["hex"] == "#FFFFFF"
    kb.undo(sid)
    assert kb.get_style(sid)["rules"][0]["parameters"]["hex"] == "#101418"
    kb.update_rule(sid, r["rule_id"], new_params={"hex": "#000000"}, note="改黑底")
    out = kb.rollback(sid, 1)
    assert kb.get_style(sid)["rules"][0]["parameters"]["hex"] == "#101418"
    assert out["restored_from"] == 1
    hist = kb.history(sid)
    assert len(hist) >= 4, "回滚必须生成新版本，不抹历史"
    kb.close()


def test_export_import_style(tmp_path):
    kb, sid, r = _kb(tmp_path)
    bundle = str(tmp_path / "style.json")
    kb.export_style(sid, bundle)
    new_id = kb.import_style(bundle)
    assert new_id != sid
    style = kb.get_style(new_id)
    assert style["rules"][0]["parameters"] == r["parameters"]
    assert "导入" in style["profile"]["name"]
    kb.close()


# ---------- 元素级复刻（集成） ----------
def test_element_level_replication(tmp_path):
    from vra.testing import make_animation_clip
    from vra.intake.manager import intake
    from vra.analysis.engine import analyze_project
    from vra.reverse.engine import reverse_project
    from vra.replication.elements import extract_grammar, plan_element_storyboard
    from vra.replication.content import parse_content
    from vra.replication.planner import build_manifest, validate_timeline
    from vra.render.element_adapter import ElementAdapter
    from vra.media import probe

    # 参考片：已知动画
    ref_video = str(tmp_path / "ref.mp4")
    make_animation_clip(ref_video, enter_duration=0.5, y0=0.85, y1=0.5,
                        opacity0=0.0, scale0=0.8, easing="ease_out_cubic")
    ref_proj = str(tmp_path / "ref_proj")
    intake(ref_video, ref_proj)
    analyze_project(ref_proj, moodreel_repo=None, log=lambda *a: None)
    reverse_project(ref_proj, log=lambda *a: None)

    grammar = extract_grammar(os.path.join(ref_proj, "reverse"))
    assert grammar["shots"], "参考片语法提取为空"
    tpl = next(t for t in grammar["shots"][0]["elements"] if t["type"] == "text")
    assert tpl["animation"]["direction"] == "bottom_to_top"

    # 新文案 → 元素级分镜
    content = parse_content("这是全新的文案内容。它和参考片没有任何文字重复。")
    rules = [make_rule("rhythm", "平均镜长", "镜长", {"mean_shot_seconds": 4.0},
                       "derived", 0.8, ["S001"], ["v1"])]
    sb = plan_element_storyboard(content, rules,
                                 reference_reverse=os.path.join(ref_proj, "reverse"),
                                 canvas=(640, 360), fps=30)
    assert sb["element_level"]
    validate_timeline(sb["shots"])
    assert all(s.get("elements") for s in sb["shots"])
    migrated = [e for s in sb["shots"] for e in s["elements"] if e.get("migration")]
    assert migrated, "没有发生动画参数迁移"

    # 元素级渲染
    proj = str(tmp_path / "new_proj")
    os.makedirs(os.path.join(proj, "replication"), exist_ok=True)
    mpath = build_manifest(proj, sb)
    manifest = json.load(open(mpath))
    out = str(tmp_path / "out.mp4")
    ElementAdapter().render(manifest, out, log=lambda *a: None)
    meta, _ = probe(out)
    assert abs(meta["duration"] - sb["total_seconds"]) < 0.2
    assert meta["video"]["width"] == 640

    # 对成片再逆向：迁移的动画应被测量出来
    out_proj = str(tmp_path / "out_proj")
    intake(out, out_proj)
    analyze_project(out_proj, moodreel_repo=None, log=lambda *a: None)
    reverse_project(out_proj, log=lambda *a: None)
    anims = json.load(open(os.path.join(out_proj, "reverse", "animations.json")))["animations"]
    slides = [a["animation"] for a in anims if a["animation"].get("slide")]
    assert slides, "成片未测出位移动画"
    assert any(s["slide"]["direction"] == "bottom_to_top" for s in slides)