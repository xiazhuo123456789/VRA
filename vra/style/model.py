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


def make_rule(category, name, description, parameters, evidence_level,
              confidence, source_shots, source_video_ids, status="candidate"):
    assert category in CATEGORIES, category
    assert evidence_level in EVIDENCE_LEVELS, evidence_level
    assert status in RULE_STATUSES, status
    # inferred/pending 不允许高置信度
    if evidence_level in ("inferred", "pending"):
        confidence = min(confidence, 0.5)
    key = json.dumps([category, name, parameters], sort_keys=True, ensure_ascii=False)
    rid = "RULE_" + hashlib.sha1(key.encode()).hexdigest()[:10]
    return {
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