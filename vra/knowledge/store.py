"""知识库存储：本地文件存完整资产，SQLite 存索引/版本/检索。方案 §8.1 / §8.3。

目录：
    knowledge/
      index.sqlite
      styles/style_xxx/{profile.json, report.md, rules/, evidence/, versions/}
      learning_history/

向量检索是可选适配器，第一版不强制。
"""

import json
import os
import shutil
import sqlite3
import time

from ..errors import err
from ..schema import read_json, write_json, write_text
from ..style.model import validate_rule

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS styles(
  style_id TEXT PRIMARY KEY, name TEXT, created_at TEXT, updated_at TEXT,
  video_ids TEXT, tags TEXT, meta TEXT);
CREATE TABLE IF NOT EXISTS rules(
  rule_id TEXT, style_id TEXT, category TEXT, name TEXT, status TEXT,
  evidence_level TEXT, confidence REAL, parameters TEXT, source_shots TEXT,
  source_video_ids TEXT, version INTEGER,
  PRIMARY KEY(style_id, rule_id, version));
CREATE TABLE IF NOT EXISTS versions(
  version INTEGER, style_id TEXT, created_at TEXT, note TEXT, snapshot_path TEXT,
  PRIMARY KEY(style_id, version));
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY AUTOINCREMENT, style_id TEXT, rule_ids TEXT,
  task_id TEXT, created_at TEXT, outcome TEXT);
"""


class KnowledgeBase:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        os.makedirs(os.path.join(self.root, "styles"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "learning_history"), exist_ok=True)
        self.db = sqlite3.connect(os.path.join(self.root, "index.sqlite"))
        self.db.executescript(SCHEMA_SQL)
        self.db.commit()

    def close(self):
        self.db.close()

    # ---------- 保存 ----------
    def save_style(self, name, rules, video_ids, tags=None, meta=None, note="initial"):
        for r in rules:
            validate_rule(r)
        style_id = "style_%s" % time.strftime("%Y%m%d_%H%M%S")
        i = 0
        while os.path.exists(os.path.join(self.root, "styles", style_id)):
            i += 1
            style_id = "style_%s_%d" % (time.strftime("%Y%m%d_%H%M%S"), i)
        sdir = os.path.join(self.root, "styles", style_id)
        for sub in ("rules", "evidence", "versions"):
            os.makedirs(os.path.join(sdir, sub), exist_ok=True)
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        profile = {"schema_version": "1.0", "style_id": style_id, "name": name,
                   "created_at": now, "video_ids": video_ids, "tags": tags or [],
                   "rule_count": len(rules), "meta": meta or {}}
        write_json(os.path.join(sdir, "profile.json"), profile)
        for r in rules:
            write_json(os.path.join(sdir, "rules", r["rule_id"] + ".json"), r)
        write_text(os.path.join(sdir, "report.md"), self._report(name, rules, video_ids))
        self.db.execute("INSERT INTO styles VALUES(?,?,?,?,?,?,?)",
                        (style_id, name, now, now, json.dumps(video_ids),
                         json.dumps(tags or [], ensure_ascii=False),
                         json.dumps(meta or {}, ensure_ascii=False)))
        self._index_rules(style_id, rules, version=1)
        self._snapshot(style_id, 1, note)
        self.db.commit()
        return style_id

    @staticmethod
    def _report(name, rules, video_ids):
        lines = ["# 风格档案：%s" % name, "",
                 "来源视频：%s" % ", ".join(video_ids),
                 "规则数：%d" % len(rules), "",
                 "| 规则 | 类别 | 证据 | 置信度 | 状态 | 说明 |",
                 "|---|---|---|---|---|---|"]
        for r in sorted(rules, key=lambda x: (x["category"], -x["confidence"])):
            lines.append("| %s | %s | %s | %.2f | %s | %s |" % (
                r["rule_id"], r["category"], r["evidence_level"],
                r["confidence"], r["status"], r["description"]))
        lines += ["", "证据纪律：observed=测量；derived=归纳；inferred=推断（置信度≤0.5）；pending=未测。",
                  "推断类规则不得当作事实使用；候选规则需用户确认或测试后升级。"]
        return "\n".join(lines)

    def _index_rules(self, style_id, rules, version):
        for r in rules:
            self.db.execute("INSERT OR REPLACE INTO rules VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (r["rule_id"], style_id, r["category"], r["name"], r["status"],
                             r["evidence_level"], r["confidence"],
                             json.dumps(r["parameters"], ensure_ascii=False),
                             json.dumps(r["source_shots"]), json.dumps(r["source_video_ids"]),
                             version))

    def _snapshot(self, style_id, version, note):
        sdir = os.path.join(self.root, "styles", style_id)
        vdir = os.path.join(sdir, "versions", "v%d" % version)
        os.makedirs(vdir, exist_ok=True)
        for f in ("profile.json", "report.md"):
            src = os.path.join(sdir, f)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(vdir, f))
        rules_dir = os.path.join(sdir, "rules")
        vrules = os.path.join(vdir, "rules")
        if os.path.isdir(rules_dir):
            shutil.copytree(rules_dir, vrules, dirs_exist_ok=True)
        self.db.execute("INSERT OR REPLACE INTO versions VALUES(?,?,?,?,?)",
                        (version, style_id, time.strftime("%Y-%m-%dT%H:%M:%S"),
                         note, os.path.relpath(vdir, self.root)))
        self.db.commit()

    # ---------- 读取 / 检索 ----------
    def get_style(self, style_id):
        sdir = os.path.join(self.root, "styles", style_id)
        ppath = os.path.join(sdir, "profile.json")
        if not os.path.isfile(ppath):
            raise err("STYLE_NOT_FOUND", style_id)
        profile = read_json(ppath)
        rules = [read_json(os.path.join(sdir, "rules", f))
                 for f in sorted(os.listdir(os.path.join(sdir, "rules")))
                 if f.endswith(".json")]
        return {"profile": profile, "rules": rules, "dir": sdir}

    def list_styles(self):
        cur = self.db.execute("SELECT style_id, name, created_at, video_ids, tags FROM styles ORDER BY created_at")
        return [{"style_id": a, "name": b, "created_at": c,
                 "video_ids": json.loads(d), "tags": json.loads(e)} for a, b, c, d, e in cur]

    def search(self, query=None, category=None, tags=None, min_confidence=0.0):
        """按名称/标签/规则类别检索。返回风格 + 命中理由。"""
        results = []
        for s in self.list_styles():
            style = self.get_style(s["style_id"])
            hits, reasons = [], []
            for r in style["rules"]:
                if category and r["category"] != category:
                    continue
                if r["confidence"] < min_confidence:
                    continue
                if query and query.lower() not in (r["name"] + r["description"]).lower() \
                        and query.lower() not in s["name"].lower():
                    continue
                hits.append(r)
            if query and query.lower() in s["name"].lower():
                reasons.append("风格名命中「%s」" % query)
            if tags:
                overlap = set(tags) & set(s["tags"])
                if overlap:
                    reasons.append("标签命中 %s" % sorted(overlap))
            if hits:
                if category:
                    reasons.append("类别 %s 有 %d 条规则" % (category, len(hits)))
                results.append({"style_id": s["style_id"], "name": s["name"],
                                "matched_rules": len(hits), "reasons": reasons or ["默认匹配"],
                                "max_confidence": max(r["confidence"] for r in hits),
                                "evidence_levels": sorted({r["evidence_level"] for r in hits})})
        results.sort(key=lambda x: (-x["matched_rules"], -x["max_confidence"]))
        return results

    # ---------- 版本管理 ----------
    def update_rule(self, style_id, rule_id, new_params=None, new_status=None, note=""):
        """修改规则必须生成新版本，保留旧版本，不覆盖。"""
        style = self.get_style(style_id)
        target = next((r for r in style["rules"] if r["rule_id"] == rule_id), None)
        if target is None:
            raise err("STYLE_NOT_FOUND", "%s/%s" % (style_id, rule_id))
        updated = dict(target)
        if new_params is not None:
            updated["parameters"] = new_params
        if new_status is not None:
            if new_status not in ("candidate", "confirmed", "deprecated"):
                raise err("SCHEMA_INVALID", "非法状态 %s" % new_status)
            updated["status"] = new_status
        validate_rule(updated)
        ver = self.db.execute("SELECT MAX(version) FROM versions WHERE style_id=?",
                              (style_id,)).fetchone()[0] or 1
        nver = ver + 1
        write_json(os.path.join(style["dir"], "rules", rule_id + ".json"), updated)
        rules = [updated if r["rule_id"] == rule_id else r for r in style["rules"]]
        self._index_rules(style_id, [updated], nver)
        self._snapshot(style_id, nver, note or "update %s" % rule_id)
        self.db.execute("UPDATE styles SET updated_at=? WHERE style_id=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), style_id))
        self.db.commit()
        return {"version": nver, "rule": updated}

    def history(self, style_id):
        cur = self.db.execute("SELECT version, created_at, note, snapshot_path FROM versions WHERE style_id=? ORDER BY version", (style_id,))
        return [{"version": a, "created_at": b, "note": c, "snapshot": d} for a, b, c, d in cur]

    def record_usage(self, style_id, rule_ids, task_id, outcome=None):
        self.db.execute("INSERT INTO usage(style_id, rule_ids, task_id, created_at, outcome) VALUES(?,?,?,?,?)",
                        (style_id, json.dumps(rule_ids), task_id,
                         time.strftime("%Y-%m-%dT%H:%M:%S"), outcome))
        self.db.commit()

    def record_learning(self, entry):
        path = os.path.join(self.root, "learning_history",
                            time.strftime("%Y%m%d_%H%M%S") + ".json")
        write_json(path, entry)
        return path

    # ---------- 回滚 / 撤销 / 导入（2.x §8.4） ----------
    def rollback(self, style_id, version, note=None):
        """恢复到指定历史版本。生成新版本记录，不抹掉历史。"""
        style = self.get_style(style_id)
        vdir = os.path.join(style["dir"], "versions", "v%d" % version)
        vrules = os.path.join(vdir, "rules")
        if not os.path.isdir(vrules):
            raise err("STYLE_NOT_FOUND", "%s 无版本 v%d" % (style_id, version))
        rules = [read_json(os.path.join(vrules, f)) for f in sorted(os.listdir(vrules))
                 if f.endswith(".json")]
        for r in rules:
            validate_rule(r)
        cur = os.path.join(style["dir"], "rules")
        keep = {r["rule_id"] + ".json" for r in rules}
        for f in os.listdir(cur):
            if f.endswith(".json") and f not in keep:
                os.remove(os.path.join(cur, f))
        for r in rules:
            write_json(os.path.join(cur, r["rule_id"] + ".json"), r)
        ver = self.db.execute("SELECT MAX(version) FROM versions WHERE style_id=?",
                              (style_id,)).fetchone()[0] or 1
        nver = ver + 1
        self._index_rules(style_id, rules, nver)
        self._snapshot(style_id, nver, note or "rollback→v%d" % version)
        self.db.execute("UPDATE styles SET updated_at=? WHERE style_id=?",
                        (time.strftime("%Y-%m-%dT%H:%M:%S"), style_id))
        self.db.commit()
        return {"version": nver, "restored_from": version, "rules": len(rules)}

    def undo(self, style_id):
        """撤销最近一次变更：回到上一版本。"""
        hist = self.history(style_id)
        if len(hist) < 2:
            raise err("SCHEMA_INVALID", "%s 没有可撤销的变更" % style_id)
        return self.rollback(style_id, hist[-2]["version"], note="undo")

    def export_style(self, style_id, dest):
        """导出单个风格为 JSON 包（可导入）。"""
        style = self.get_style(style_id)
        bundle = {"schema_version": "1.0", "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "profile": style["profile"], "rules": style["rules"]}
        write_json(dest, bundle)
        return dest

    def import_style(self, src, name=None):
        """导入风格 JSON 包或导出目录。生成新 style_id，不覆盖现有风格。"""
        if os.path.isdir(src):
            profile = read_json(os.path.join(src, "profile.json"))
            rules = [read_json(os.path.join(src, "rules", f))
                     for f in sorted(os.listdir(os.path.join(src, "rules")))
                     if f.endswith(".json")]
        else:
            bundle = read_json(src)
            profile, rules = bundle["profile"], bundle["rules"]
        for r in rules:
            validate_rule(r)
        return self.save_style(name or (profile.get("name", "导入风格") + "（导入）"),
                               rules, profile.get("video_ids", []),
                               tags=profile.get("tags", []), meta=profile.get("meta", {}),
                               note="import")

    # ---------- 导出 / 备份 ----------
    def export(self, dest):
        self.db.commit()
        shutil.copytree(self.root, dest, dirs_exist_ok=True)
        return dest