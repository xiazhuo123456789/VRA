"""统一多轨时间轴。方案 2.x §6.1。

所有元素放到同一条时间线：镜头 / 文字 / 图形 / 动画事件 / 摄像机 / 音频。
时间全部来自真实媒体时间（PTS）。
"""


def build_timeline(shots, elements, animations, camera=None, audio=None):
    tracks = {
        "shots": [{"id": s["shot_id"], "start": s["start_seconds"], "end": s["end_seconds"],
                   "kind": s.get("kind", "unknown")} for s in shots],
        "text_elements": [],
        "graphic_elements": [],
        "animation_events": [],
        "camera": [],
        "audio_events": [],
    }
    for e in elements:
        item = {"id": e["element_id"], "shot_id": e["shot_id"],
                "start": e["start"], "end": e["end"],
                "type": e["type"], "text": e.get("text"),
                "position": e["position"]}
        key = "text_elements" if e["type"] == "text" else "graphic_elements"
        tracks[key].append(item)
    for a in animations:
        anim = a.get("animation", {})
        if anim.get("type") and anim["type"] != "unknown":
            tracks["animation_events"].append(
                {"element_id": a["element_id"], "shot_id": a["shot_id"],
                 "type": anim["type"], "duration": anim.get("duration"),
                 "direction": anim.get("direction"),
                 "evidence_level": anim.get("evidence_level")})
    for c in (camera or {}).get("per_shot", []):
        if c.get("type") not in (None, "unknown"):
            tracks["camera"].append({"shot_id": c["shot_id"], "type": c["type"],
                                     "evidence_level": c.get("evidence_level")})
    if audio and audio.get("has_audio"):
        for t in audio.get("onsets", []):
            tracks["audio_events"].append({"t": t, "type": "onset", "evidence_level": "observed"})
        for s in audio.get("silences", []):
            tracks["audio_events"].append({"start": s["start"], "end": s["end"],
                                           "type": "silence", "evidence_level": "observed"})
    return {"schema_version": "1.0", "time_source": "pts", "tracks": tracks}


def av_relations(timeline, shots):
    """音画关系表：切点/onset 邻近关系、元素出现与声音事件对应。方案 §6.3。"""
    onsets = [e["t"] for e in timeline["tracks"]["audio_events"] if e["type"] == "onset"]
    rel = []
    for s in shots[1:]:
        t = s["start_seconds"]
        near = min(onsets, key=lambda o: abs(o - t)) if onsets else None
        rel.append({"event": "cut", "shot_id": s["shot_id"], "t": t,
                    "nearest_onset": near,
                    "delta_seconds": round(abs(near - t), 3) if near is not None else None,
                    "on_beat_candidate": bool(near is not None and abs(near - t) < 0.12),
                    "evidence_level": "derived"})
    for e in timeline["tracks"]["text_elements"] + timeline["tracks"]["graphic_elements"]:
        t = e["start"]
        near = min(onsets, key=lambda o: abs(o - t)) if onsets else None
        rel.append({"event": "element_appear", "element_id": e["id"], "t": t,
                    "nearest_onset": near,
                    "delta_seconds": round(abs(near - t), 3) if near is not None else None,
                    "sync_candidate": bool(near is not None and abs(near - t) < 0.15),
                    "evidence_level": "derived"})
    return rel