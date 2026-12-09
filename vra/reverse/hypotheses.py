"""假设对象与管理。方案 2.x §3.3。

status: supported / contradicted / pending
inferred 类假设置信度上限 0.5 的旧约束保留；
有测量证据支撑（observed/derived）的假设可以更高。
"""

import hashlib


class HypothesisStore:
    def __init__(self):
        self.items = {}

    def add(self, description, scope, evidence_ids, confidence,
            level="derived", counter_evidence=None, status=None):
        hid = "hyp_" + hashlib.sha1((description + str(scope)).encode()).hexdigest()[:10]
        if level == "inferred":
            confidence = min(confidence, 0.5)
        if status is None:
            status = "supported" if evidence_ids and confidence >= 0.5 else "pending"
        self.items[hid] = {
            "hypothesis_id": hid,
            "description": description,
            "scope": scope,
            "status": status,
            "evidence_level": level,
            "evidence_ids": list(evidence_ids),
            "counter_evidence": list(counter_evidence or []),
            "confidence": round(float(confidence), 2),
        }
        return hid

    def update(self, hid, evidence_ids=None, confidence=None, status=None,
               counter_evidence=None):
        h = self.items.get(hid)
        if h is None:
            return None
        if evidence_ids:
            h["evidence_ids"] = sorted(set(h["evidence_ids"]) | set(evidence_ids))
        if confidence is not None:
            c = confidence
            if h["evidence_level"] == "inferred":
                c = min(c, 0.5)
            h["confidence"] = round(float(c), 2)
        if counter_evidence:
            h["counter_evidence"] = sorted(set(h["counter_evidence"]) | set(counter_evidence))
            if h["counter_evidence"] and h["status"] == "supported":
                h["status"] = "contradicted" if len(h["counter_evidence"]) >= len(h["evidence_ids"]) else "supported"
        if status:
            h["status"] = status
        return h

    def to_list(self):
        return list(self.items.values())

    def dump(self):
        return {"schema_version": "1.0", "count": len(self.items),
                "hypotheses": self.to_list()}