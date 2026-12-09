"""2.x 自动纠偏与 Provider 验收。"""
import hashlib
import json
import os

from vra.replication.correct import apply_fixes, compare
from vra.schema import write_json


def _manifest():
    return {"shots": [{"shot_id": "S001", "start": 0.0, "end": 3.0,
                       "elements": [{"element_id": "S001_E01", "kind": "text",
                                     "position": [0.5, 0.5],
                                     "animation": {"duration": 0.5, "direction": "bottom_to_top",
                                                   "easing": "ease_out_cubic", "distance_norm": 0.3}}]}]}


def _reverse(tmp_path, direction="top_to_bottom", duration=0.2, position=(0.5, 0.56)):
    rdir = str(tmp_path / "reverse")
    os.makedirs(rdir, exist_ok=True)
    write_json(os.path.join(rdir, "elements.json"),
               {"elements": [{"element_id": "element_S001_001", "shot_id": "S001",
                              "type": "text", "start": 0.1, "end": 2.9,
                              "position": list(position)}]})
    write_json(os.path.join(rdir, "animations.json"),
               {"animations": [{"element_id": "element_S001_001", "shot_id": "S001",
                                "animation": {"duration": duration, "direction": direction,
                                              "type": "slide_in",
                                              "slide": {"direction": direction,
                                                        "easing": {"name": "ease_out_cubic"}}}}]})
    return rdir


def test_compare_detects_deviations(tmp_path):
    rdir = _reverse(tmp_path)
    devs = compare(_manifest(), rdir)
    attrs = {d["attribute"] for d in devs}
    assert "direction" in attrs and "duration" in attrs and "position" in attrs
    easing = [d for d in devs if d["attribute"] == "easing"]
    assert not easing, "缓动族一致时不应报偏差"


def test_apply_fixes_and_limits(tmp_path):
    rdir = _reverse(tmp_path)
    devs = compare(_manifest(), rdir)
    fixed, log = apply_fixes(_manifest(), devs)
    e = fixed["shots"][0]["elements"][0]
    assert e["animation"]["direction"] == "bottom_to_top"
    assert e["position"] == [0.5, 0.44]  # 0.5 - 0.06
    assert e["animation"]["duration"] > 0.5  # 时长补偿
    assert e["animation"]["duration"] <= 0.75  # 不超过原时长 1.5 倍
    kinds = {l["fix"] for l in log}
    assert kinds == {"direction", "position", "duration"}


def test_easing_not_auto_fixed(tmp_path):
    rdir = _reverse(tmp_path, direction="bottom_to_top", duration=0.5, position=(0.5, 0.5))
    # 篡改缓动为 linear → 应报偏差但不可自动修复
    p = os.path.join(rdir, "animations.json")
    doc = json.load(open(p))
    doc["animations"][0]["animation"]["slide"]["easing"]["name"] = "linear"
    write_json(p, doc)
    devs = compare(_manifest(), rdir)
    easing = [d for d in devs if d["attribute"] == "easing"]
    assert easing and easing[0]["auto_fixable"] is False
    _, log = apply_fixes(_manifest(), devs)
    assert not log


def test_providers_honest_status():
    from vra.providers import asr_status, tts_status, transcribe
    a = asr_status()
    assert a["status"] in ("AVAILABLE", "NOT_AVAILABLE")
    if a["status"] == "NOT_AVAILABLE":
        r = transcribe("whatever.wav")
        assert r["status"] == "NOT_AVAILABLE" and r["text"] is None
    t = tts_status()
    assert t["status"] in ("AVAILABLE", "NOT_AVAILABLE")


def test_correct_keeps_original(tmp_path):
    """纠偏集成：原成片必须保留，v2 是独立文件。"""
    from vra.replication.correct import correct_project
    from vra.render.element_adapter import ElementAdapter

    proj = str(tmp_path / "proj")
    os.makedirs(os.path.join(proj, "replication"), exist_ok=True)
    os.makedirs(os.path.join(proj, "output"), exist_ok=True)
    sb = {"shots": [{"shot_id": "S001", "start": 0.0, "end": 2.0,
                     "visual": {"background": "#101820"},
                     "elements": [{"element_id": "S001_E01", "kind": "text",
                                   "text": "纠偏测试", "color": "#FFFFFF",
                                   "font_size": 0.1, "position": [0.5, 0.5], "layer": 1,
                                   "animation": {"duration": 0.5, "direction": "bottom_to_top",
                                                 "distance_norm": 0.3, "opacity_from": 0.0,
                                                 "scale_from": 0.8, "easing": "ease_out_cubic"}}]}],
          "total_seconds": 2.0, "canvas": [640, 360], "fps": 30}
    from vra.replication.planner import build_manifest
    mpath = build_manifest(proj, sb)
    manifest = json.load(open(mpath))
    film = os.path.join(proj, "output", "new_video.mp4")
    ElementAdapter().render(manifest, film, log=lambda *a: None)
    h0 = hashlib.sha1(open(film, "rb").read()).hexdigest()
    res = correct_project(proj, log=lambda *a: None)
    h1 = hashlib.sha1(open(film, "rb").read()).hexdigest()
    assert h0 == h1, "原成片被改动"
    assert res["original_kept"] == film
    assert os.path.isfile(os.path.join(proj, "correction", "deviations.json"))
    assert os.path.isfile(os.path.join(proj, "correction", "CORRECTION.md"))
    if res["v2"]:
        assert res["v2"] != film and os.path.isfile(res["v2"])