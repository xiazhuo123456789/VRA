"""规则数据模型与证据等级。方案 §7.2 / §7.3。

observed：直接观察或工具测量。保留原始数据和证据位置。
derived ：多个观察归纳。记录推导依据和样本范围。
inferred：模型推测。明确标注，不自动作为硬规则。
pending ：尚待确认。不得用于高置信度结论。
"""

import hashlib
import json

EVIDENCE_LEVELS = ("observed", "derived", "inferred", "pending")
RULE_STATUSES = ("candidate", "confirmed", "deprecated")

CATEGORIES = ("color", "composition", "typography", "rhythm", "camera",
              "motion", "transition", "graphics", "sound", "narrative")

# 2.x 规则五类（方案 §7.2）：
# stable   稳定规律：多数样本支持且参数集中
# elastic  弹性规律：多数样本支持但参数分布宽，用区间不用单点
# scene    场景规律：只在部分样本/场景出现，按条件使用
# one_off  单片特例：仅一条视频支持，不升级为整体风格
# conflict 冲突规律：样本间互相矛盾，保留分支不做平均
RULE_CLASSES = ("stable", "elastic", "scene", "one_off", "conflict")


def make_rule(category, name, description, parameters, evidence_level,
              confidence, source_shots, source_video_ids, status="candidate",
              rule_class=None, support_videos=None, frequency=None,
              parameter_range=None):
    assert category in CATEGORIES, category
    assert evidence_level in EVIDENCE_LEVELS, evidence_level
    assert status in RULE_STATUSES, status
    assert rule_class is None or rule_class in RULE_CLASSES, rule_class
    # inferred/pending 不允许高置信度
    if evidence_level in ("inferred", "pending"):
        confidence = min(confidence, 0.5)
    key = json.dumps([category, name, parameters], sort_keys=True, ensure_ascii=False)
    rid = "RULE_" + hashlib.sha1(key.encode()).hexdigest()[:10]
    r = {
        "rule_id": rid,
        "category": category,
        "name": name,
        "description": description,
        "parameters": parameters,
        "evidence_level": evidence_level,
        "confidence": round(float(confidence), 2),
        "source_shots": list(source_shots),
        "source_video_ids": list(source_video_ids),
        "status": status,
    }
    if rule_class is not None:
        r["rule_class"] = rule_class
    if support_videos is not None:
        r["support_videos"] = list(support_videos)
    if frequency is not None:
        r["frequency"] = round(float(frequency), 3)
    if parameter_range is not None:
        r["parameter_range"] = parameter_range
    return r


def validate_rule(r):
    from ..errors import err
    from ..schema import require
    require(r, {"rule_id": str, "category": str, "name": str, "parameters": dict,
                "evidence_level": str, "confidence": (int, float),
                "source_shots": list, "source_video_ids": list, "status": str}, "rule")
    if r["evidence_level"] not in EVIDENCE_LEVELS:
        raise err("SCHEMA_INVALID", "非法证据等级 %s" % r["evidence_level"])
    if r["evidence_level"] in ("inferred", "pending") and r["confidence"] > 0.5:
        raise err("SCHEMA_INVALID", "推断类规则置信度不得超过 0.5")
    return True