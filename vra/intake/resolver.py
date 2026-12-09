"""URL 校验与安全解析。方案 §4.6。

- 只允许 http/https。
- 每一跳重定向目标都做 SSRF 校验：拒绝 localhost、内网、链路本地、云元数据地址。
- 文件名规范化，防路径穿越。
"""

import ipaddress
import os
import re
import socket
from urllib.parse import urlparse

from ..errors import err

ALLOWED_SCHEMES = {"http", "https"}
MAX_REDIRECTS = 5
METADATA_HOSTS = {"metadata.google.internal", "metadata.goog"}


def validate_url(url):
    if not isinstance(url, str) or not url.strip():
        raise err("INVALID_URL")
    url = url.strip()
    p = urlparse(url)
    if p.scheme.lower() not in ALLOWED_SCHEMES:
        raise err("INVALID_URL", "只允许 http/https：%s" % p.scheme)
    if not p.hostname:
        raise err("INVALID_URL", "没有主机名")
    return url


def is_public_host(hostname):
    """主机是否指向公网地址。解析失败按不安全处理。"""
    if not hostname:
        return False
    h = hostname.lower().rstrip(".")
    if h in METADATA_HOSTS or h in ("localhost", "localhost.localdomain"):
        return False
    try:
        infos = socket.getaddrinfo(h, None)
    except socket.gaierror:
        return False
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return False
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False
        # IPv4 映射的 IPv6 也要查内层
        if getattr(ip, "ipv4_mapped", None) is not None:
            inner = ip.ipv4_mapped
            if inner.is_private or inner.is_loopback or inner.is_link_local:
                return False
    return True


def check_url_target(url):
    validate_url(url)
    host = urlparse(url).hostname
    if not is_public_host(host):
        raise err("ACCESS_RESTRICTED", "目标指向内网/本机地址，拒绝访问：%s" % host)
    return url


def resolve_redirects(url, timeout=10):
    """手动跟重定向，每一跳都校验。返回最终 URL。"""
    import requests
    check_url_target(url)
    cur = url
    for _ in range(MAX_REDIRECTS):
        try:
            r = requests.head(cur, allow_redirects=False, timeout=timeout,
                              headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code in (405, 403, 400):  # 有些站不支持 HEAD
                r = requests.get(cur, allow_redirects=False, timeout=timeout, stream=True,
                                 headers={"User-Agent": "Mozilla/5.0"})
                r.close()
        except requests.RequestException as e:
            raise err("NETWORK_ERROR", str(e)[:200])
        if r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("Location")
            if not loc:
                raise err("SHORT_URL_RESOLUTION_FAILED", "重定向没有 Location")
            from urllib.parse import urljoin
            cur = urljoin(cur, loc)
            check_url_target(cur)
            continue
        if r.status_code == 404:
            raise err("VIDEO_NOT_FOUND")
        if r.status_code == 429:
            raise err("RATE_LIMITED")
        return cur
    raise err("SHORT_URL_RESOLUTION_FAILED", "重定向超过 %d 跳" % MAX_REDIRECTS)


_SAFE_NAME = re.compile(r"[^\w\u4e00-\u9fff.-]+")


def safe_filename(name, default="video"):
    """规范化文件名：去路径分隔符与控制字符，防穿越。"""
    name = os.path.basename(str(name or ""))
    name = _SAFE_NAME.sub("_", name).strip("._")
    return name[:120] or default