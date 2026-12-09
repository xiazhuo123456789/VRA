"""入口测试：URL 校验、SSRF、路径穿越、Provider 识别、本地导入、错误码。方案 §4。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vra.errors import VRAError
from vra.intake.manager import create_project, extract_url, intake, sha256_of
from vra.intake.registry import find_provider
from vra.intake.resolver import check_url_target, safe_filename, validate_url


def test_url_validation():
    assert validate_url("https://v.douyin.com/abc/")
    for bad in ("", "ftp://x.com/a", "file:///etc/passwd", "javascript:alert(1)", "http://"):
        with pytest.raises(VRAError) as e:
            validate_url(bad)
        assert e.value.code == "INVALID_URL"


def test_ssrf_guard():
    for host in ("http://localhost/x", "http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data/",
                 "http://10.0.0.8/x", "http://192.168.1.1/x", "http://[::1]/x",
                 "http://metadata.google.internal/"):
        with pytest.raises(VRAError) as e:
            check_url_target(host)
        assert e.value.code == "ACCESS_RESTRICTED"


def test_path_traversal():
    assert "/" not in safe_filename("../../etc/passwd")
    assert safe_filename("..\\..\\windows\\system32\\x.exe") == "windows_system32_x.exe"
    assert safe_filename("") == "video"


def test_provider_identification():
    assert find_provider("https://v.douyin.com/xyz").name == "douyin"
    assert find_provider("https://www.douyin.com/video/123").name == "douyin"
    assert find_provider("https://www.bilibili.com/video/BV1xx411c7mD").name == "bilibili"
    assert find_provider("https://b23.tv/abc").name == "bilibili"
    assert find_provider("https://example.com/v.mp4").name == "generic"


def test_extract_url_from_share_text():
    text = "7.43 复制打开抖音，看看【某人的作品】https://v.douyin.com/iAbCdEf/ 复制此链接"
    assert extract_url(text) == "https://v.douyin.com/iAbCdEf/"


def test_local_import(tmp_path, demo_video):
    proj = str(tmp_path / "proj")
    rec = intake(demo_video, proj)
    assert rec["retrieval_status"] == "success"
    assert rec["source_type"] == "local_file"
    assert rec["sha256"] == sha256_of(os.path.join(proj, rec["local_path"]))
    assert os.path.isfile(os.path.join(proj, "source.json"))


def test_corrupt_video(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x00" * 4096)
    with pytest.raises(VRAError) as e:
        intake(str(bad), str(tmp_path / "p2"))
    assert e.value.code in ("VIDEO_FILE_INVALID", "PROBE_FAILED")


def test_missing_file(tmp_path):
    with pytest.raises(VRAError):
        create_project(str(tmp_path / "p"), str(tmp_path / "nope.mp4"), "local_file")


def test_intake_ssrf_blocked(tmp_path):
    """核心层必须拦截内网目标，不依赖 Provider 自觉。"""
    with pytest.raises(VRAError) as e:
        intake("http://127.0.0.1/x.mp4", str(tmp_path / "p"))
    assert e.value.code == "ACCESS_RESTRICTED"


def test_intake_missing_path(tmp_path):
    with pytest.raises(VRAError) as e:
        intake("/nonexistent/file.mp4", str(tmp_path / "p"))
    assert e.value.code == "VIDEO_FILE_INVALID"