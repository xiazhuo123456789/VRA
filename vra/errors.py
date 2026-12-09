"""统一错误码与结构化错误。方案 §4.4。"""


class VRAError(Exception):
    """带错误码的结构化错误。所有模块失败必须抛这个或返回它的 dict 形式。"""

    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    def to_dict(self):
        return {"error_code": self.code, "message": self.message, "detail": self.detail}


# 入口错误码（方案 §4.4 原表）
INTAKE_CODES = {
    "INVALID_URL": "链接格式错误",
    "UNSUPPORTED_PLATFORM": "暂不支持的平台",
    "SHORT_URL_RESOLUTION_FAILED": "短链接解析失败",
    "VIDEO_NOT_FOUND": "视频不存在或不可访问",
    "ACCESS_RESTRICTED": "访问受限",
    "LOGIN_REQUIRED": "需要登录",
    "NO_AUTHORIZED_DOWNLOAD_METHOD": "无合规获取方式",
    "RATE_LIMITED": "请求受限",
    "NETWORK_ERROR": "网络异常",
    "VIDEO_FILE_INVALID": "视频文件损坏或格式异常",
    "UNKNOWN_ERROR": "未知错误",
}

# 其他阶段错误码
PIPELINE_CODES = {
    "TOOL_MISSING": "缺少外部工具",
    "PROBE_FAILED": "媒体探测失败",
    "DECODE_FAILED": "解码失败",
    "SCHEMA_INVALID": "产物未通过 schema 校验",
    "STYLE_NOT_FOUND": "风格不存在",
    "ASSET_MISSING": "素材缺失",
    "MANIFEST_INVALID": "渲染清单不合法",
    "RENDER_FAILED": "渲染失败",
    "BACKEND_UNAVAILABLE": "渲染后端不可用",
    "CONTENT_EMPTY": "新内容为空",
    "STAGE_FAILED": "阶段执行失败",
    "PROVIDER_UNAVAILABLE": "ASR/TTS 引擎不可用或未适配",
}


def err(code, message=None, **detail):
    msg = message or INTAKE_CODES.get(code) or PIPELINE_CODES.get(code) or code
    return VRAError(code, msg, detail)