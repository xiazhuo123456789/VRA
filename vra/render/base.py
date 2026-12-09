"""RenderAdapter 统一接口。方案 §11.1。渲染失败保留前序产物（§11.3）。"""


class RenderAdapter:
    name = "base"

    def check_available(self):
        """返回 {"available": bool, "reason": str|None, ...}。"""
        raise NotImplementedError

    def validate(self, manifest):
        """渲染前校验清单。不合法抛 VRAError(MANIFEST_INVALID)。"""
        raise NotImplementedError

    def render(self, manifest, output_path, workdir=None, log=print):
        """渲染成片，返回输出路径。失败抛 VRAError，保留 manifest。"""
        raise NotImplementedError

    def get_status(self, task_id):
        return {"task_id": task_id, "status": "unknown"}

    def cancel(self, task_id):
        return False