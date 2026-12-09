"""音频分析。方案 §6.7。

测得到的：静音区间、能量包络、响度、节拍点（能量突变）、口播/音乐粗分。
ASR 走 Adapter；引擎不在就标 NOT_AVAILABLE。
口播 vs 音乐分类是启发式，标 inferred。
"""

import os
import shutil
import subprocess

import numpy as np

from ..errors import err
from ..schema import write_json
from .adapters import asr_status

SR = 16000
HOP = 0.05  # 50ms 包络


def extract_audio(video, out_dir, timeout=600):
    """抽 16k 单声道 WAV。无音轨返回 None。"""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise err("TOOL_MISSING", "找不到 ffmpeg")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "audio_16k.wav")
    r = subprocess.run([exe, "-v", "error", "-i", video, "-vn",
                        "-ac", "1", "-ar", str(SR), "-f", "wav", out, "-y"],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) < 1000:
        return None
    return out


def _read_wav(path):
    import wave
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        sr = w.getframerate()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    return data, sr


def analyze_audio(wav_path, silence_db=-45.0, min_silence=0.4):
    """能量包络 + 静音区间 + onset（能量突变点）+ 响度统计。全部 observed。"""
    x, sr = _read_wav(wav_path)
    hop = int(sr * HOP)
    n = len(x) // hop
    if n < 2:
        return {"status": "too_short"}
    frames = x[:n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)
    times = np.arange(n) * HOP
    # 静音区间
    silent = db < silence_db
    silences = []
    start = None
    for i, s in enumerate(silent):
        if s and start is None:
            start = i
        elif not s and start is not None:
            if (i - start) * HOP >= min_silence:
                silences.append({"start": round(float(times[start]), 2),
                                 "end": round(float(times[i]), 2)})
            start = None
    if start is not None and (n - start) * HOP >= min_silence:
        silences.append({"start": round(float(times[start]), 2),
                         "end": round(float(times[-1] + HOP), 2)})
    # onset：能量上跳超过 8dB 的点
    flux = np.diff(db)
    onsets = [round(float(times[i + 1]), 2) for i in np.where(flux > 8.0)[0]]
    # 合并 0.15s 内的相邻 onset
    merged = []
    for t in onsets:
        if not merged or t - merged[-1] > 0.15:
            merged.append(t)
    active_db = db[~silent] if (~silent).any() else db
    # 口播/音乐粗分：谱平坦度（白噪/打击乐偏平坦，人声谐波结构强）
    spec = np.abs(np.fft.rfft(frames, axis=1)) + 1e-9
    flatness = np.exp(np.log(spec).mean(axis=1)) / spec.mean(axis=1)
    speech_like = float(np.mean(flatness[~silent] < 0.15)) if (~silent).any() else 0.0
    return {
        "status": "ok",
        "duration": round(len(x) / sr, 3),
        "sample_rate": sr,
        "hop_seconds": HOP,
        "loudness": {
            "mean_dbfs": round(float(active_db.mean()), 1),
            "peak_dbfs": round(float(db.max()), 1),
            "dynamic_range_db": round(float(np.percentile(active_db, 95) - np.percentile(active_db, 5)), 1),
        },
        "silence_ratio": round(float(silent.mean()), 3),
        "silences": silences,
        "onsets": merged,
        "onset_density_per_min": round(len(merged) / max(1e-6, len(x) / sr / 60), 1),
        "speech_like_ratio": round(speech_like, 2),
        "content_guess": {"value": "speech_dominant" if speech_like > 0.6 else
                          ("music_dominant" if speech_like < 0.3 else "mixed"),
                          "evidence_level": "inferred",
                          "note": "谱平坦度启发式，非分离模型"},
        "envelope_db": [round(float(v), 1) for v in db[::4]],  # 200ms 粒度供绘表
        "evidence_level": "observed",
    }


def run(video, out_dir, shots):
    wav = extract_audio(video, out_dir)
    st = asr_status()
    if wav is None:
        result = {"has_audio": False, "asr": {"status": "NOT_AVAILABLE", "engine": st},
                  "note": "源片无音轨或抽取失败"}
    else:
        result = analyze_audio(wav)
        result["has_audio"] = True
        result["wav_path"] = os.path.relpath(wav, os.path.dirname(out_dir))
        result["asr"] = {"status": "NOT_AVAILABLE" if not st["available"] else "not_run",
                         "engine": st,
                         "text": None,
                         "note": None if not st["available"] else "ASR 引擎在位，按需另行调用"}
        # 音画关系：每镜内的 onset 数与静音占比（derived）
        rel = []
        for s in shots:
            t0, t1 = s["start_seconds"], s["end_seconds"]
            n_on = sum(1 for t in result.get("onsets", []) if t0 <= t < t1)
            rel.append({"shot_id": s["shot_id"], "onsets_in_shot": n_on,
                        "onset_per_second": round(n_on / max(0.1, t1 - t0), 2),
                        "evidence_level": "derived"})
        result["shot_audio_relation"] = rel
    write_json(os.path.join(out_dir, "..", "audio_analysis.json"), result)
    return result