"""证据对象。方案 2.x §3.3。

每条证据：唯一 ID、来源工具、时间范围、数据、等级。
所有重要结论必须引用证据 ID；没有证据就标 pending。
"""

import hashlib
import json


class EvidenceStore:
    def __init__(self):
        self.items = {}

    def add(self, kind, source_tool, t0, t1, data, level="observed", scope=None):
        key = json.dumps([kind, source_tool, round(t0, 3), round(t1, 3), scope],
                         sort_keys=True, ensure_ascii=False)
        eid = "ev_" + hashlib.sha1(key.encode()).hexdigest()[:10]
        if eid not in self.items:
            self.items[eid] = {
                "evidence_id": eid,
                "kind": kind,
                "source_tool": source_tool,
                "time_range": [round(float(t0), 3), round(float(t1), 3)],
                "scope": scope,
                "evidence_level": level,
                "data": data,
            }
        return eid

    def get(self, eid):
        return self.items.get(eid)

    def to_list(self):
        return list(self.items.values())

    def dump(self):
        return {"schema_version": "1.0", "count": len(self.items),
                "evidence": self.to_list()}