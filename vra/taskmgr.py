"""任务状态、阶段缓存、断点续跑、日志。方案 §3 / §18.2。

task.json 记录每个阶段的状态与产物；重跑只补缺的阶段。
日志带任务 ID 和阶段 ID。
"""

import hashlib
import json
import os
import time

from .schema import read_json, write_json


class TaskManager:
    def __init__(self, project_dir):
        self.project = os.path.abspath(project_dir)
        os.makedirs(self.project, exist_ok=True)
        self.path = os.path.join(self.project, "task.json")
        self.log_dir = os.path.join(self.project, "logs")
        os.makedirs(self.log_dir, exist_ok=True)
        if os.path.isfile(self.path):
            self.state = read_json(self.path)
        else:
            self.state = {"task_id": "task_" + hashlib.sha1(self.project.encode()).hexdigest()[:10],
                          "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "stages": {}}

    def log(self, stage, msg):
        line = "%s [%s/%s] %s" % (time.strftime("%H:%M:%S"), self.state["task_id"], stage, msg)
        print(line, flush=True)
        with open(os.path.join(self.log_dir, "vra.log"), "a", encoding="utf-8") as fp:
            fp.write(line + "\n")

    def stage_done(self, name, outputs):
        """outputs: 产物路径列表。全部存在才算完成（不许只看文件存在就判成功——
        调用方必须先确认阶段真实执行成功）。"""
        missing = [p for p in outputs if not os.path.exists(p)]
        self.state["stages"][name] = {
            "status": "done" if not missing else "partial",
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "outputs": outputs, "missing": missing,
        }
        self._save()
        return not missing

    def stage_failed(self, name, error):
        self.state["stages"][name] = {
            "status": "failed",
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "error": error if isinstance(error, dict) else {"message": str(error)},
        }
        self._save()

    def is_done(self, name, outputs, force=False):
        if force:
            return False
        st = self.state["stages"].get(name)
        if not st or st.get("status") != "done":
            return False
        return all(os.path.exists(p) for p in outputs)

    def _save(self):
        self.state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        write_json(self.path, self.state)

    def summary(self):
        return {"task_id": self.state["task_id"],
                "stages": {k: v.get("status") for k, v in self.state["stages"].items()}}