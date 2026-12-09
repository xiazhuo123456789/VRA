"""知识库持久化测试：保存 → 关闭重开 → 检索 → 版本更新 → 导出。方案 §8 / §20 第 5 步。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vra.errors import VRAError
from vra.knowledge.store import KnowledgeBase
from vra.style.model import make_rule


def _rules():
    return [
        make_rule("color", "主色板", "深色底金色强调",
                  {"palette": [{"hex": "#101820", "weight": 0.7}, {"hex": "#E8B84B", "weight": 0.3}]},
                  "observed", 0.95, ["S001", "S002"], ["v1"]),
        make_rule("rhythm", "镜头节奏", "平均 2 秒", {"mean_shot_seconds": 2.0},
                  "observed", 0.9, ["S001"], ["v1"]),
        make_rule("narrative", "叙事结构", "推断", {"markers": []}, "inferred", 0.4, ["S001"], ["v1"]),
    ]


def test_save_reopen_search(tmp_path):
    root = str(tmp_path / "kb")
    kb = KnowledgeBase(root)
    sid = kb.save_style("深色科技", _rules(), ["v1"], tags=["科技", "深色"])
    kb.close()
    # 模拟程序重启
    kb2 = KnowledgeBase(root)
    style = kb2.get_style(sid)
    assert len(style["rules"]) == 3
    hits = kb2.search(query="深色")
    assert hits and hits[0]["style_id"] == sid
    hits2 = kb2.search(category="rhythm")
    assert hits2[0]["matched_rules"] == 1
    kb2.close()


def test_version_update(tmp_path):
    root = str(tmp_path / "kb")
    kb = KnowledgeBase(root)
    rules = _rules()
    sid = kb.save_style("s", rules, ["v1"])
    rid = rules[1]["rule_id"]
    res = kb.update_rule(sid, rid, new_params={"mean_shot_seconds": 2.4}, note="实测修正")
    assert res["version"] == 2
    hist = kb.history(sid)
    assert len(hist) == 2
    # 旧版本快照仍在
    old = os.path.join(root, hist[0]["snapshot"], "rules", rid + ".json")
    assert os.path.isfile(old)
    import json
    assert json.load(open(old))["parameters"]["mean_shot_seconds"] == 2.0
    # 确认状态
    res2 = kb.update_rule(sid, rid, new_status="confirmed", note="用户确认")
    assert res2["rule"]["status"] == "confirmed"
    kb.close()


def test_missing_style(tmp_path):
    kb = KnowledgeBase(str(tmp_path / "kb"))
    with pytest.raises(VRAError) as e:
        kb.get_style("style_nope")
    assert e.value.code == "STYLE_NOT_FOUND"
    kb.close()


def test_export_and_usage(tmp_path):
    root = str(tmp_path / "kb")
    kb = KnowledgeBase(root)
    sid = kb.save_style("s", _rules(), ["v1"])
    kb.record_usage(sid, ["r1"], "task_x", outcome="pending")
    dest = str(tmp_path / "backup")
    kb.export(dest)
    kb.close()
    kb2 = KnowledgeBase(dest)
    assert kb2.get_style(sid)["profile"]["name"] == "s"
    kb2.close()