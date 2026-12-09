"""共享夹具：小尺寸合成视频（带硬切和音轨），跑得快，测得真。"""

import os
import shutil
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "demo", "demo.mp4")


def make_clip(path, segments, size="320x180", fps=15, with_audio=True):
    """segments: [(color, seconds)]，硬切拼接；音轨为整段正弦音。"""
    inputs, vlabels = [], []
    for i, (color, sec) in enumerate(segments):
        inputs += ["-f", "lavfi", "-i", "color=c=%s:s=%s:r=%d:d=%.2f" % (color, size, fps, sec)]
        vlabels.append("[%d:v]" % i)
    n = len(segments)
    if with_audio:
        inputs += ["-f", "lavfi", "-i",
                   "sine=frequency=440:sample_rate=44100:duration=%.2f" % sum(s for _, s in segments)]
    fc = "%sconcat=n=%d:v=1:a=0[vout]" % ("".join(vlabels), n)
    cmd = ["ffmpeg", "-v", "error"] + inputs + ["-filter_complex", fc, "-map", "[vout]"]
    if with_audio:
        cmd += ["-map", "%d:a" % n, "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps), path, "-y"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return path


@pytest.fixture(scope="session")
def clip_a(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("clips") / "a.mp4")
    return make_clip(p, [("0x101820", 2.0), ("0xE8B84B", 2.0), ("0x203040", 2.0)])


@pytest.fixture(scope="session")
def clip_b(tmp_path_factory):
    p = str(tmp_path_factory.mktemp("clips") / "b.mp4")
    return make_clip(p, [("0x101820", 2.0), ("0xE8B84B", 2.0), ("0x203040", 2.0)])


@pytest.fixture(scope="session")
def demo_video():
    if not os.path.isfile(DEMO):
        pytest.skip("demo.mp4 不在仓库")
    return DEMO