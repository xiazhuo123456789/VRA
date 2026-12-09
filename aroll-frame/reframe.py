# -*- coding: utf-8 -*-
"""固定框版式 · 可换框位 / 可换描边

和 layout.py 的「风格一」同一套皮（点阵米白底、圆角卡、镜号、黑底字幕），
但两件事可调：

1. box / radius：框的位置和尺寸可以按参考片改，裁切窗口按框的宽高比自动算，不拉伸。
2. 描边在贴完画面之后画，不会被画面盖住；颜色和线宽可调。

用法：
    py -3.12 reframe.py --jobs jobs_boxA.json
"""
import argparse
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont, ImageFilter

LAYOUT_DIR = os.path.dirname(os.path.abspath(__file__))           # 同目录自带 layout.py 时优先用本目录
if not os.path.isfile(os.path.join(LAYOUT_DIR, "layout.py")):
    LAYOUT_DIR = r"E:\个人AI知识库\tools\motion-workbench\framed-layout"
sys.path.insert(0, LAYOUT_DIR)
import layout as L  # noqa: E402

ZM = Image.LANCZOS
BAND_TOP = 55      # 画面可用区域的上下边界，和 frame_it.py 一致
BAND_BOTTOM = 980


def crop_for_box(src, box, zoom=1.0, cx=None, cy=None):
    """按框的宽高比取窗口：窗口宽 = 1920/zoom，高 = 宽 * (框高/框宽)。"""
    w_c = 1920.0 / zoom
    h_c = w_c * (box[3] - box[1]) / float(box[2] - box[0])
    if cy is None:
        cy = (BAND_TOP + BAND_BOTTOM) / 2.0
    if cx is None:
        cx = 960
    x0 = min(max(cx - w_c / 2.0, 0), 1920 - w_c)
    y0 = min(max(cy - h_c / 2.0, BAND_TOP), BAND_BOTTOM - h_c)
    win = src.crop((int(round(x0)), int(round(y0)),
                    int(round(x0 + w_c)), int(round(y0 + h_c))))
    return win.resize((box[2] - box[0], box[3] - box[1]), ZM)


def make_canvas(tag, cfg, box, radius):
    W, H = cfg["w"], cfg["h"]
    x0, y0, x1, y1 = box
    img = Image.new("RGB", (W, H), cfg["bg"])
    d = ImageDraw.Draw(img)
    g = cfg["dot_gap"]
    for y in range(g // 2, H, g):
        for x in range(g // 2, W, g):
            d.ellipse([x - 1, y - 1, x + 1, y + 1], fill=cfg["dot"])

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + 10, x1, y1 + 10], radius,
                                         fill=(60, 50, 30, 26))
    img = Image.alpha_composite(img.convert("RGBA"),
                                sh.filter(ImageFilter.GaussianBlur(22))).convert("RGB")
    ImageDraw.Draw(img).rounded_rectangle(box, radius, fill=cfg["panel"])
    L._spaced(ImageDraw.Draw(img), cfg["tag_xy"],
              "%s · %s" % (cfg["tag_prefix"], tag),
              ImageFont.truetype(cfg["font_regular"], cfg["tag_size"]), cfg["tag_color"])
    return img


def make_mask(box, radius):
    w, h = box[2] - box[0], box[3] - box[1]
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], radius, fill=255)
    return m


def frame_one(item, cfg, box, radius, stroke, width):
    src = Image.open(item["src"]).convert("RGB").resize((1920, 1080), ZM)
    crop = crop_for_box(src, box, float(item.get("zoom", 1.0)),
                        item.get("cx"), item.get("cy"))
    base = make_canvas(item["sid"], cfg, box, radius)
    base.paste(crop, (box[0], box[1]), make_mask(box, radius))
    if width > 0:
        x0, y0, x1, y1 = box
        ImageDraw.Draw(base).rounded_rectangle(
            [x0 + 1, y0 + 1, x1 - 1, y1 - 1], max(radius - 1, 0),
            outline=stroke, width=width)
    sub_text = item.get("sub", "").strip()
    if sub_text:
        sub, sh = L.make_sub(sub_text, cfg)
        base.paste(sub, (0, cfg["sub_bottom"] - sh), sub)
    os.makedirs(os.path.dirname(os.path.abspath(item["out"])) or ".", exist_ok=True)
    base.save(item["out"])
    return item["out"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True)
    a = ap.parse_args()
    with open(a.jobs, "r", encoding="utf-8") as f:
        jobs = json.load(f)
    cfg = dict(L.CFG)
    cfg["tag_prefix"] = jobs.get("tag_prefix", cfg["tag_prefix"])
    box = tuple(jobs.get("box", cfg["box"]))
    radius = int(jobs.get("radius", cfg["radius"]))
    stroke = tuple(jobs.get("stroke", [31, 35, 30]))
    width = int(jobs.get("stroke_width", 3))
    for it in jobs["items"]:
        print("ok", frame_one(it, cfg, box, radius, stroke, width))


if __name__ == "__main__":
    main()
