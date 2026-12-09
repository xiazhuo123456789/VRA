"""平台 Provider：抖音 / B站 / 通用。方案 §4.1。

获取方式：只在存在合规、授权且可用的方式时下载（yt-dlp，不带任何登录态）。
需要登录 / 受限的内容一律返回对应错误码，引导本地导入，不绕过限制。
"""

import os
import re
import shutil
import subprocess

from ..errors import err
from .base import VideoProvider
from .resolver import resolve_redirects, safe_filename

YTDLP_TIMEOUT = 600
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024  # 2GB


def _ytdlp_available():
    return shutil.which("yt-dlp") is not None


def _fetch_with_ytdlp(url, output_dir, timeout=YTDLP_TIMEOUT):
    from .resolver import check_url_target
    check_url_target(url)  # 纵深防御：下载前再验一次目标
    if not _ytdlp_available():
        raise err("NO_AUTHORIZED_DOWNLOAD_METHOD",
                  "未安装 yt-dlp，无合规获取方式；请导入本地文件")
    os.makedirs(output_dir, exist_ok=True)
    tmpl = os.path.join(output_dir, "%(id)s.%(ext)s")
    cmd = ["yt-dlp", "--no-playlist", "--no-cookies-from-browser",
           "--max-filesize", str(MAX_FILE_BYTES),
           "--socket-timeout", "30", "--retries", "2",
           "-f", "mp4/bestvideo*+bestaudio/best",
           "--merge-output-format", "mp4",
           "-o", tmpl, url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise err("NETWORK_ERROR", "下载超时")
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        low = out.lower()
        if "login" in low or "sign in" in low or "登录" in out:
            raise err("LOGIN_REQUIRED", "该平台要求登录；不绕过限制，请导入本地文件")
        if "private" in low or "members only" in low or "付费" in out:
            raise err("ACCESS_RESTRICTED")
        if "429" in out or "too many requests" in low:
            raise err("RATE_LIMITED")
        if "not found" in low or "404" in out or "不存在" in out:
            raise err("VIDEO_NOT_FOUND")
        if "unsupported url" in low:
            raise err("UNSUPPORTED_PLATFORM")
        raise err("NO_AUTHORIZED_DOWNLOAD_METHOD", out.strip()[-300:])
    files = [os.path.join(output_dir, f) for f in os.listdir(output_dir)
             if not f.endswith((".part", ".ytdl"))]
    files = [f for f in files if os.path.isfile(f)]
    if not files:
        raise err("NO_AUTHORIZED_DOWNLOAD_METHOD", "yt-dlp 声称成功但没有产物")
    return max(files, key=os.path.getmtime)


def _metadata_with_ytdlp(url, timeout=60):
    if not _ytdlp_available():
        return {}
    try:
        r = subprocess.run(["yt-dlp", "--no-playlist", "--skip-download",
                            "--print", "%(title)s\t%(uploader)s\t%(duration)s", url],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode == 0 and r.stdout.strip():
            parts = r.stdout.strip().splitlines()[-1].split("\t")
            return {"title": parts[0] if parts else None,
                    "author": parts[1] if len(parts) > 1 else None,
                    "duration": float(parts[2]) if len(parts) > 2 and parts[2] not in ("NA", "") else None}
    except (subprocess.TimeoutExpired, ValueError):
        pass
    return {}


class DouyinProvider(VideoProvider):
    name = "douyin"
    PATTERNS = (r"v\.douyin\.com", r"(www\.)?douyin\.com", r"iesdouyin\.com")

    def can_handle(self, url):
        return any(re.search(p, url) for p in self.PATTERNS)

    def resolve(self, url):
        if "v.douyin.com" in url or "iesdouyin.com" in url:
            return resolve_redirects(url)
        return url

    def get_metadata(self, url):
        return _metadata_with_ytdlp(url)

    def fetch(self, url, output_dir):
        return _fetch_with_ytdlp(url, output_dir)


class BilibiliProvider(VideoProvider):
    name = "bilibili"
    PATTERNS = (r"(www\.)?bilibili\.com", r"b23\.tv", r"BV[0-9A-Za-z]{10}", r"av\d+")

    def can_handle(self, url):
        return any(re.search(p, url) for p in self.PATTERNS)

    def resolve(self, url):
        if "b23.tv" in url:
            return resolve_redirects(url)
        return url

    def get_metadata(self, url):
        return _metadata_with_ytdlp(url)

    def fetch(self, url, output_dir):
        return _fetch_with_ytdlp(url, output_dir)


class GenericProvider(VideoProvider):
    name = "generic"

    def can_handle(self, url):
        return url.startswith(("http://", "https://"))

    def resolve(self, url):
        return url

    def get_metadata(self, url):
        return _metadata_with_ytdlp(url)

    def fetch(self, url, output_dir):
        return _fetch_with_ytdlp(url, output_dir)