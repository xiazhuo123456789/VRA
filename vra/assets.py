"""独立素材管理。方案 §九。

素材全部由用户主动导入。不自动读取私人知识库或未授权目录。
"""

import os
import shutil
import time

from .errors import err
from .intake.resolver import safe_filename
from .schema import read_json, write_json

TYPE_BY_EXT = {
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image",
    ".mp4": "video", ".mov": "video", ".webm": "video",
    ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".ogg": "audio",
    ".ttf": "font", ".otf": "font", ".ttc": "font",
    ".json": "template",
}


class AssetManager:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.index_path = os.path.join(self.root, "assets.json")
        os.makedirs(self.root, exist_ok=True)
        self.index = read_json(self.index_path) if os.path.isfile(self.index_path) else {"assets": []}

    def _save(self):
        write_json(self.index_path, self.index)

    def import_asset(self, path, name=None, tags=None, license_note=None):
        if not os.path.isfile(path):
            raise err("ASSET_MISSING", path)
        ext = os.path.splitext(path)[1].lower()
        atype = TYPE_BY_EXT.get(ext)
        if atype is None:
            raise err("SCHEMA_INVALID", "不支持的素材类型 %s" % ext)
        subdir = os.path.join(self.root, atype + "s")
        os.makedirs(subdir, exist_ok=True)
        fname = safe_filename(name or os.path.basename(path))
        if not os.path.splitext(fname)[1]:
            fname += ext
        dest = os.path.join(subdir, fname)
        i = 0
        while os.path.exists(dest):
            i += 1
            stem, e = os.path.splitext(fname)
            dest = os.path.join(subdir, "%s_%d%s" % (stem, i, e))
        shutil.copyfile(path, dest)
        meta = {
            "asset_id": "asset_%s_%d" % (time.strftime("%H%M%S"), len(self.index["assets"])),
            "name": name or os.path.basename(path),
            "type": atype,
            "path": os.path.relpath(dest, self.root),
            "tags": tags or [],
            "source": "user_import",
            "license_note": license_note or "待用户确认",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if atype == "image":
            try:
                from PIL import Image
                with Image.open(dest) as im:
                    meta["width"], meta["height"] = im.size
            except Exception:
                pass
        self.index["assets"].append(meta)
        self._save()
        return meta

    def list_assets(self, atype=None):
        return [a for a in self.index["assets"] if atype is None or a["type"] == atype]

    def match(self, need_type=None, tags=None, limit=5):
        """按类型 + 标签重合度排序，返回候选与匹配理由。"""
        out = []
        for a in self.index["assets"]:
            if need_type and a["type"] != need_type:
                continue
            overlap = set(tags or []) & set(a["tags"])
            score = len(overlap)
            if tags and not overlap:
                continue
            out.append({"asset": a, "score": score,
                        "reason": ("标签命中 %s" % sorted(overlap)) if overlap else "类型匹配",
                        "license_note": a["license_note"]})
        out.sort(key=lambda x: -x["score"])
        return out[:limit]