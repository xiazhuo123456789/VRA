"""元素级分镜与动画参数迁移。方案 2.x §9 / §10。

从参考片逆向产物提取"元素动画语法"（位置/尺寸/进入方式/缓动/时长），
把新文案装进同一套语法。迁移的是参数，不是像素。
"""

import os

from ..schema import read_json
from .planner import plan_storyboard

_EASING_TRANSFER = {"spring_like": "ease_out_back"}


def extract_grammar(reverse_dir):
    """逆向产物 → 每镜元素模板。只迁移证据充分（supported/observed）的动画。"""
    elements = read_json(os.path.join(reverse_dir, "elements.json"))["elements"]
    anims = {a["element_id"]: a["animation"]
             for a in read_json(os.path.join(reverse_dir, "animations.json"))["animations"]}
    shots = {}
    for e in elements:
        a = anims.get(e["element_id"], {})
        if a.get("type") in (None, "unknown") or a.get("confidence", 0) < 0.5:
            continue
        tpl = {"type": e["type"], "text": e.get("text"),
               "position": e["position"],
               "width": e["size"]["width"], "height": e["size"]["height"],
               "animation": {"duration": a.get("duration", 0.4),
                             "evidence_level": a.get("evidence_level"),
                             "confidence": a.get("confidence")}}
        slide = a.get("slide")
        if slide:
            tpl["animation"].update({
                "direction": slide["direction"],
                "distance_norm": slide["distance_norm"],
                "easing": _EASING_TRANSFER.get(slide["easing"]["name"], slide["easing"]["name"])})
        if a.get("opacity"):
            tpl["animation"]["opacity_from"] = a["opacity"]["from"]
        if a.get("scale"):
            tpl["animation"]["scale_from"] = a["scale"]["from"]
        shots.setdefault(e["shot_id"], []).append(tpl)
    return {"source": reverse_dir,
            "shots": [{"shot_id": sid, "elements": tpls} for sid, tpls in sorted(shots.items())]}


def _default_elements(shot, visual):
    """无参考语法时的默认元素布局（仍走元素级渲染）。"""
    els = []
    if visual.get("title"):
        els.append({"element_id": shot["shot_id"] + "_E01", "kind": "text",
                    "text": visual["title"], "color": visual.get("text_color", "#FFFFFF"),
                    "font_size": visual.get("title_size", 0.09), "position": [0.5, 0.32],
                    "layer": 2,
                    "animation": {"type": "slide_in", "duration": 0.5,
                                  "easing": "ease_out_cubic", "direction": "bottom_to_top",
                                  "distance_norm": 0.3, "opacity_from": 0.0, "scale_from": 0.85}})
    els.append({"element_id": shot["shot_id"] + "_E02", "kind": "text",
                "text": visual.get("subtitle", ""), "color": visual.get("text_color", "#FFFFFF"),
                "font_size": visual.get("subtitle_size", 0.045),
                "position": [0.5, visual.get("subtitle_center_y", 0.85)], "layer": 3,
                "animation": {"type": "fade_in", "duration": 0.4, "easing": "linear",
                              "opacity_from": 0.0}})
    return els


def plan_element_storyboard(content, rules, reference_reverse=None, canvas=(1920, 1080),
                            fps=30, asset_manager=None, max_shot_seconds=8.0):
    """基础分镜 + 元素动画语法 → 元素级分镜。"""
    sb = plan_storyboard(content, rules, canvas=canvas, fps=fps,
                         asset_manager=asset_manager, max_shot_seconds=max_shot_seconds)
    grammar = extract_grammar(reference_reverse) if reference_reverse else None
    gshots = grammar["shots"] if grammar else []
    palette = sb["shots"][0]["visual"].get("palette", ["#E8B84B"])
    for i, shot in enumerate(sb["shots"]):
        visual = shot["visual"]
        els = _default_elements(shot, visual)
        if gshots:
            tpl_shot = gshots[i % len(gshots)]
            text_tpls = [t for t in tpl_shot["elements"] if t["type"] == "text"]
            gfx_tpls = [t for t in tpl_shot["elements"] if t["type"] != "text"]
            # 文字元素：新文案继承参考文字元素的位置与动画
            text_els = [e for e in els if e["kind"] == "text"]
            for j, e in enumerate(text_els):
                if j < len(text_tpls):
                    t = text_tpls[j]
                    e["position"] = list(t["position"])
                    anim = dict(t["animation"])
                    anim.pop("evidence_level", None)
                    anim.pop("confidence", None)
                    e["animation"] = anim
                    e["migration"] = {"from": t.get("text"), "shot": tpl_shot["shot_id"],
                                      "note": "动画参数迁移自参考片测量"}
            # 图形元素：装饰色块继承参考图形的位置/尺寸/动画，颜色用本片色板
            for j, t in enumerate(gfx_tpls[:2]):
                anim = dict(t["animation"])
                anim.pop("evidence_level", None)
                anim.pop("confidence", None)
                els.append({"element_id": "%s_G%02d" % (shot["shot_id"], j + 1),
                            "kind": "rect", "color": palette[(j + 1) % len(palette)],
                            "position": list(t["position"]),
                            "width": t["width"], "height": t["height"], "layer": 1,
                            "animation": anim,
                            "migration": {"from_shot": tpl_shot["shot_id"],
                                          "note": "图形动画参数迁移；颜色替换为本片色板"}})
        shot["elements"] = els
    sb["element_level"] = True
    sb["grammar_source"] = grammar["source"] if grammar else None
    sb["note"] = (sb.get("note") or "") + "；元素级分镜：动画参数来自参考片逆向测量" if grammar \
        else (sb.get("note") or "") + "；元素级分镜：无参考语法，用默认布局"
    return sb