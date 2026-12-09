"""媒体探测与统一时间体系。方案 §5.1 / §5.2。

规矩：
- 所有镜头和事件统一用秒；VFR 视频必须用真实帧时间戳（PTS），不能拿 r_frame_rate 推。
- 帧号只作辅助索引。探测结果过 schema 校验，原始 ffprobe JSON 原样保留。
"""

import json
import os
import shutil
import subprocess

from .errors import err
from .schema import require, write_json

DEFAULT_TIMEOUT = 600


def _run(cmd, timeout=DEFAULT_TIMEOUT):
    exe = shutil.which(cmd[0])
    if not exe:
        raise err("TOOL_MISSING", "找不到 %s，请先安装 ffmpeg" % cmd[0])
    try:
        r = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise err("PROBE_FAILED", "%s 超时（%ds）" % (cmd[0], timeout))
    if r.returncode != 0:
        raise err("PROBE_FAILED", (r.stderr or "").strip()[:500], cmd=cmd[0])
    return r.stdout


def probe(path, timeout=DEFAULT_TIMEOUT):
    """完整探测：容器 + 视频流 + 音频流。返回 (规范化信息, 原始JSON)。"""
    if not os.path.isfile(path):
        raise err("VIDEO_FILE_INVALID", "文件不存在：%s" % path)
    raw = _run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path], timeout)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise err("PROBE_FAILED", "ffprobe 输出不是合法 JSON")
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        raise err("VIDEO_FILE_INVALID", "没有视频流")
    fmt = data.get("format") or {}

    def _fps(st):
        for key in ("avg_frame_rate", "r_frame_rate"):
            val = st.get(key) or "0/0"
            try:
                num, den = val.split("/")
                if float(den) > 0 and float(num) > 0:
                    return float(num) / float(den)
            except (ValueError, ZeroDivisionError):
                continue
        return None

    duration = None
    for src in (v.get("duration"), fmt.get("duration")):
        try:
            if src is not None:
                duration = float(src)
                break
        except ValueError:
            pass
    if not duration or duration <= 0:
        raise err("VIDEO_FILE_INVALID", "读不到有效时长")

    info = {
        "file": os.path.basename(path),
        "path": os.path.abspath(path),
        "container": fmt.get("format_name"),
        "duration": round(duration, 3),
        "size_bytes": int(fmt.get("size") or os.path.getsize(path)),
        "video": {
            "codec": v.get("codec_name"),
            "width": int(v["width"]),
            "height": int(v["height"]),
            "r_frame_rate": v.get("r_frame_rate"),
            "avg_frame_rate": v.get("avg_frame_rate"),
            "fps": round(_fps(v), 3) if _fps(v) else None,
            "nb_frames": int(v["nb_frames"]) if str(v.get("nb_frames", "")).isdigit() else None,
            "time_base": v.get("time_base"),
            "is_vfr_hint": v.get("r_frame_rate") != v.get("avg_frame_rate"),
        },
        "audio": None if a is None else {
            "codec": a.get("codec_name"),
            "channels": a.get("channels"),
            "sample_rate": int(a["sample_rate"]) if str(a.get("sample_rate", "")).isdigit() else None,
            "time_base": a.get("time_base"),
        },
    }
    require(info, {"duration": (int, float), "video": dict, "container": str}, "media_info")
    require(info["video"], {"width": int, "height": int}, "media_info.video")
    return info, data


def audio_duration(path, timeout=DEFAULT_TIMEOUT):
    """纯音频文件时长（秒）。probe 要求视频流，音频用这个。"""
    raw = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "json", path], timeout)
    try:
        return float(json.loads(raw)["format"]["duration"])
    except (json.JSONDecodeError, KeyError, ValueError, TypeError):
        raise err("PROBE_FAILED", "拿不到音频时长：%s" % path)


def frame_times(path, timeout=DEFAULT_TIMEOUT):
    """逐帧真实时间戳（秒）。VFR 的唯一正确来源。

    返回 (times, source)。拿不到 PTS 时退回帧率推算并明确标 source=frame_rate。
    """
    raw = _run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "frame=best_effort_timestamp_time",
                "-of", "json", path], timeout)
    try:
        frames = json.loads(raw).get("frames") or []
        times = [float(f["best_effort_timestamp_time"]) for f in frames
                 if f.get("best_effort_timestamp_time") not in (None, "N/A")]
    except (json.JSONDecodeError, ValueError, TypeError):
        times = []
    if len(times) >= 2:
        return times, "pts"
    info, _ = probe(path, timeout)
    fps = info["video"]["fps"]
    if not fps:
        raise err("PROBE_FAILED", "既拿不到 PTS 也拿不到帧率")
    n = info["video"]["nb_frames"] or int(round(info["duration"] * fps))
    return [i / fps for i in range(n)], "frame_rate"


def pts_to_seconds(pts, time_base):
    """PTS → 秒。time_base 形如 '1/960'。统一转换函数，测试覆盖。"""
    num, den = time_base.split("/")
    return float(pts) * float(num) / float(den)


def seconds_to_pts(seconds, time_base):
    num, den = time_base.split("/")
    return int(round(float(seconds) * float(den) / float(num)))


def save_probe(project_dir, info, raw):
    adir = os.path.join(project_dir, "analysis")
    write_json(os.path.join(adir, "media_info.json"), info)
    write_json(os.path.join(adir, "probe.json"), raw)
    return os.path.join(adir, "media_info.json")