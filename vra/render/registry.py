"""渲染后端注册表。新工具加 Adapter 即可，不改核心数据模型。"""

from .element_adapter import ElementAdapter
from .ffmpeg_adapter import FFmpegAdapter
from .hypit_adapter import HypitAdapter

_BACKENDS = {"ffmpeg": FFmpegAdapter, "hypit": HypitAdapter, "element": ElementAdapter}


def register(name, cls):
    _BACKENDS[name] = cls


def get_backend(name):
    cls = _BACKENDS.get(name)
    return cls() if cls else None


def available_backends():
    out = {}
    for name, cls in _BACKENDS.items():
        try:
            out[name] = cls().check_available()
        except Exception as e:
            out[name] = {"available": False, "reason": str(e)}
    return out