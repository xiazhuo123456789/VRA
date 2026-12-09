"""入口编排：项目创建、获取、校验、source.json。方案 §4.2 / §4.5。

下载先写临时目录，SHA-256 + 可解码校验通过后原子移动到 project/source/。
失败输出结构化错误码，引导本地导入。
"""

import hashlib
import os
import re
import shutil
import tempfile
import time

from ..errors import VRAError, err
from ..media import probe
from ..schema import write_json
from .registry import find_provider
from .resolver import safe_filename, validate_url

_URL_IN_TEXT = re.compile(r"https?://[^\s\u4e00-\u9fff，。；！？]+")


def extract_url(text):
    """分享文案里常混着中文说明，先把 URL 抠出来。"""
    m = _URL_IN_TEXT.search(text or "")
    return m.group(0) if m else None


def sha256_of(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            b = fp.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _validate_video(path):
    if not os.path.isfile(path) or os.path.getsize(path) < 1024:
        raise err("VIDEO_FILE_INVALID", "文件缺失或过小")
    info, _ = probe(path)  # 可解码性 + 有视频流 + 有效时长
    return info


def create_project(project_dir, video_path, source_type, source_url=None,
                   platform=None, retrieval_method=None, rights_note=None, meta=None):
    """把已验证的视频原子落盘到 project/source/ 并写 source.json。"""
    info = _validate_video(video_path)
    src_dir = os.path.join(project_dir, "source")
    os.makedirs(src_dir, exist_ok=True)
    ext = os.path.splitext(video_path)[1] or ".mp4"
    dest = os.path.join(src_dir, "reference" + ext)
    digest = sha256_of(video_path)
    if os.path.abspath(video_path) != os.path.abspath(dest):
        fd, tmp = tempfile.mkstemp(dir=src_dir, suffix=".part")
        os.close(fd)
        shutil.copyfile(video_path, tmp)
        if sha256_of(tmp) != digest:
            os.unlink(tmp)
            raise err("VIDEO_FILE_INVALID", "复制后校验不一致")
        os.replace(tmp, dest)
    record = {
        "schema_version": "1.0",
        "asset_id": "video_" + digest[:12],
        "platform": platform or "local",
        "source_type": source_type,
        "source_url": source_url,
        "retrieval_status": "success",
        "retrieval_method": retrieval_method or "local_import",
        "local_path": os.path.relpath(dest, project_dir),
        "sha256": digest,
        "file_size": os.path.getsize(dest),
        "rights_note": rights_note or "用户确认具有分析和使用权限",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "metadata": meta or {},
        "media": {"duration": info["duration"],
                  "width": info["video"]["width"], "height": info["video"]["height"]},
    }
    write_json(os.path.join(project_dir, "source.json"), record)
    return record


def intake(source, project_dir):
    """统一入口：本地路径或 URL。返回 source.json 记录；失败抛 VRAError。"""
    source = (source or "").strip()
    if os.path.isfile(source):
        return create_project(project_dir, source, "local_file")
    # 看起来是路径但不是文件：明确报文件缺失，不当 URL 处理
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", source) and "://" not in source \
            and not source.startswith(("http:", "https:")):
        if source.startswith(("/", ".", "~")) or re.match(r"^[a-zA-Z]:[\\/]", source):
            raise err("VIDEO_FILE_INVALID", "文件不存在：%s" % source)
    url = extract_url(source) or source
    validate_url(url)
    # SSRF 防线在核心层统一执行，不依赖各 Provider 自觉（§4.6）
    from .resolver import check_url_target
    check_url_target(url)
    provider = find_provider(url)
    if provider is None:
        raise err("UNSUPPORTED_PLATFORM")
    resolved = provider.resolve(url)
    meta = {}
    try:
        meta = provider.get_metadata(resolved)
    except VRAError:
        raise
    except Exception:
        meta = {}
    tmp_dir = tempfile.mkdtemp(prefix="vra_fetch_")
    try:
        fetched = provider.fetch(resolved, tmp_dir)
        _validate_video(fetched)
        return create_project(project_dir, fetched, "url", source_url=url,
                              platform=provider.name, retrieval_method="authorized_provider",
                              meta=meta)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)