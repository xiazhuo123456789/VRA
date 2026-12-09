"""时间体系测试：PTS 转换、VFR 时间戳来源。方案 §5.2。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vra.media import frame_times, probe, pts_to_seconds, seconds_to_pts


def test_pts_roundtrip():
    tb = "1/960"
    for sec in (0.0, 1.5, 3.2, 10.667):
        pts = seconds_to_pts(sec, tb)
        assert abs(pts_to_seconds(pts, tb) - sec) < 1 / 960 + 1e-9


def test_pts_conversion_known():
    assert pts_to_seconds(3072, "1/960") == 3.2
    assert seconds_to_pts(3.2, "1/960") == 3072


def test_frame_times_real(demo_video):
    times, source = frame_times(demo_video)
    assert source == "pts"
    assert len(times) > 100
    assert times[0] <= 0.05
    # 单调递增
    assert all(b > a for a, b in zip(times[:-1], times[1:]))
    info, _ = probe(demo_video)
    assert abs(times[-1] - info["duration"]) < 0.2


def test_probe_schema(demo_video):
    info, raw = probe(demo_video)
    assert info["video"]["width"] == 1920
    assert info["duration"] == 8.0
    assert "streams" in raw  # 原始探测 JSON 保留