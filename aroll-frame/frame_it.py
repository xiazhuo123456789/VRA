# -*- coding: utf-8 -*-
"""把 A-roll 裸图套进横屏固定框版式，出成片帧。

2026-12-09 改：框位、圆角、描边全部从 layout.CFG 读，裁切窗口按框的宽高比自动算；
描边在贴完画面之后画，不会被画面盖住（旧版先画描边再贴图，实测边缘是画面色，看不到描边）。

单张：
    python frame_it.py --src ok_S011.png --sid S011 --sub "先别急着下载安装" --out out/S011.png

全身镜要推近：
    python frame_it.py --src ok_S048.png --sid S048 --sub "..." --out out/S048.png --zoom 1.23 --cx 960 --cy 640

批量（jobs.json）：
    {"layout_dir": "E:\\...\\framed-layout",
     "items": [{"src": "...", "sid": "S011", "sub": "...", "out": "...", "zoom": 1.0, "cx": 960, "cy": 517}]}
    python frame_it.py --jobs jobs.json

依赖同目录外部的 layout.py（提供 CFG / make_base / make_mask / make_sub / draw_stroke）。
路径解析顺序：--layout 参数 > jobs.json 里的 layout_dir > 环境变量 FRAMED_LAYOUT
> 默认 E:\\个人AI知识库\\tools\\motion-workbench\\framed-layout
"""
import argparse
import json
import os
import sys

from PIL import Image

DEFAULT_LAYOUT = os.path.dirname(os.path.abspath(__file__))       # 同目录自带 layout.py 时优先用本目录
if not os.path.isfile(os.path.join(DEFAULT_LAYOUT, "layout.py")):
    DEFAULT_LAYOUT = r"E:\个人AI知识库\tools\motion-workbench\framed-layout"
BAND_TOP = 55          # 画面可用区域的上下边界
BAND_BOTTOM = 980


def load_layout(path):
    path = os.path.abspath(path)
    if not os.path.isfile(os.path.join(path, "layout.py")):
        raise SystemExit("找不到 layout.py：%s" % path)
    sys.path.insert(0, path)
    import layout
    return layout


def crop_window(src, box, zoom=1.0, cx=None, cy=None):
    """按框的宽高比取窗口，再缩到框内尺寸。不做拉伸。"""
    src = src.convert("RGB").resize((1920, 1080), Image.LANCZOS)
    bw, bh = box[2] - box[0], box[3] - box[1]
    w = 1920.0 / zoom
    h = w * bh / float(bw)
    if cy is None:
        cy = (BAND_TOP + BAND_BOTTOM) / 2.0
    if cx is None:
        cx = 960
    x0 = min(max(cx - w / 2.0, 0), 1920 - w)
    y0 = min(max(cy - h / 2.0, BAND_TOP), BAND_BOTTOM - h)
    return src.crop((int(round(x0)), int(round(y0)),
                     int(round(x0 + w)), int(round(y0 + h)))).resize((bw, bh), Image.LANCZOS)


def frame_one(L, item, mask, default_tag_prefix=None):
    src = Image.open(item["src"])

    cfg = dict(L.CFG)
    if default_tag_prefix:
        cfg["tag_prefix"] = default_tag_prefix
    box = tuple(cfg["box"])

    crop = crop_window(src, box, float(item.get("zoom", 1.0)),
                       item.get("cx"), item.get("cy"))
    base = L.make_base(item["sid"], cfg)
    base.paste(crop, (box[0], box[1]), mask)
    L.draw_stroke(base, cfg)          # 描边压在画面之上

    sub_text = item.get("sub", "").strip()
    if sub_text:
        sub, sh = L.make_sub(sub_text, cfg)
        base.paste(sub, (0, cfg["sub_bottom"] - sh), sub)

    out = item["out"]
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    base.save(out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src")
    ap.add_argument("--sid")
    ap.add_argument("--sub", default="")
    ap.add_argument("--out")
    ap.add_argument("--zoom", type=float, default=1.0)
    ap.add_argument("--cx", type=float)
    ap.add_argument("--cy", type=float)
    ap.add_argument("--jobs")
    ap.add_argument("--layout")
    ap.add_argument("--tag-prefix", help="镜号前缀，例如 XLiz")
    a = ap.parse_args()

    jobs = None
    if a.jobs:
        with open(a.jobs, "r", encoding="utf-8") as f:
            jobs = json.load(f)
        items = jobs["items"]
        layout_dir = a.layout or jobs.get("layout_dir") or os.environ.get("FRAMED_LAYOUT") or DEFAULT_LAYOUT
        prefix = a.tag_prefix or jobs.get("tag_prefix")
    else:
        if not (a.src and a.sid and a.out):
            raise SystemExit("单张模式要给 --src --sid --out")
        items = [{"src": a.src, "sid": a.sid, "sub": a.sub, "out": a.out,
                  "zoom": a.zoom, "cx": a.cx, "cy": a.cy}]
        layout_dir = a.layout or os.environ.get("FRAMED_LAYOUT") or DEFAULT_LAYOUT
        prefix = a.tag_prefix

    L = load_layout(layout_dir)
    mask = L.make_mask(L.CFG)
    for it in items:
        print("ok", frame_one(L, it, mask, prefix))


if __name__ == "__main__":
    main()
