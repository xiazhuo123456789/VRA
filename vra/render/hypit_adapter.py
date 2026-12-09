"""Hypit 可选后端适配器。方案 §11.2。

Hypit 不是不可替换的核心依赖：这里只做可用性探测与委托，
许可证（改良 Apache 2.0，禁多租户/商业再分发）由使用者自行确认。
不可用时返回结构化状态，核心闭环走 FFmpeg 后端。
"""

import os
import shutil
import subprocess

from ..errors import err
from .base import RenderAdapter


class HypitAdapter(RenderAdapter):
    name = "hypit"

    def __init__(self, repo=None):
        self.repo = repo or os.environ.get("HYPIT_HOME")

    def check_available(self):
        exe = shutil.which("hypit")
        if exe:
            return {"available": True, "reason": None, "entry": exe}
        if self.repo and os.path.isdir(self.repo):
            return {"available": True, "reason": None, "entry": self.repo,
                    "note": "仓库形态，需按其文档调用；build 需要凭证"}
        return {"available": False,
                "reason": "未找到 hypit CLI 或仓库（HYPIT_HOME）；许可与凭证需自行确认"}

    def validate(self, manifest):
        from ..replication.planner import validate_timeline
        validate_timeline(manifest["shots"])
        return True

    def render(self, manifest, output_path, workdir=None, log=print):
        st = self.check_available()
        if not st["available"]:
            raise err("BACKEND_UNAVAILABLE", st["reason"])
        # hypit 走 SVML 工作流，输入形态与 manifest 不同；
        # 第一版不做静默转换，明确报未实现，保留全部前序产物。
        raise err("RENDER_FAILED",
                  "hypit 后端当前仅支持可用性探测；manifest→SVML 转换未实现，"
                  "请用 ffmpeg 后端或按 hypit 文档手工出片",
                  manifest_kept=True)