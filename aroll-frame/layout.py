# -*- coding: utf-8 -*-
"""固定框版式的底图 / 蒙版 / 字幕生成器。

用法：改下面 CFG 里的几个值，然后

    from layout import CFG, make_all
    make_all(["S01", "S02", ...], {"S01": "你敢相信吗", "S02": "..."})

会输出 bg/S01.png、mask.png、sub/S01.png，并返回每个镜号的字幕高度。
渲染阶段按 wiki 页「版式-固定框骨架」第四节的滤镜链走。
"""
import os
from PIL import Image, ImageDraw, ImageFont, ImageFilter

CFG = {
    "out_dir": r"E:\个人AI知识库\tools\motion-workbench\framed-layout\out",
    "w": 1920, "h": 1080,
    "box": (83, 116, 1836, 904),     # 左上右下，1753×788（2.22:1）2026-12-09 改自参考片一
    "radius": 20,
    # 描边：贴完画面之后再画，画在画面之上，才看得见。2026-12-09 实测参考片一 #1F231E / 参考片二 #40454E
    "stroke": (31, 35, 30),
    "stroke_width": 3,
    "bg": (247, 245, 241),
    "dot": (236, 232, 223),
    "dot_gap": 26,
    "panel": (253, 252, 249),
    "line": (223, 218, 208),
    "tag_prefix": "XLiz",
    "tag_color": (162, 155, 140),
    "tag_size": 21,
    "tag_xy": (56, 24),              # 画面最左上角，不跟框左对齐
    "font_bold": r"C:\Windows\Fonts\msyhbd.ttc",
    "font_regular": r"C:\Windows\Fonts\msyh.ttc",
    "sub_bottom": 1046,              # 字幕条底边
    "sub_maxw": 1300,
    "sub_fonts": (44, 40, 36, 32, 28),
    "sub_fill": (12, 12, 16, 238),
    # 左下角 IP 头像：贴图左上角，圆底边落在框底。2026-12-07 起默认关闭。
    "avatar_on": False,
    "avatar_size": (250, 310),
    "avatar_xy": (97, 590),
}


def _spaced(d, xy, text, font, fill, gap=2):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += d.textlength(ch, font=font) + gap


def make_base(tag, cfg=CFG):
    W, H = cfg["w"], cfg["h"]
    x0, y0, x1, y1 = cfg["box"]
    img = Image.new("RGB", (W, H), cfg["bg"])
    d = ImageDraw.Draw(img)
    g = cfg["dot_gap"]
    for y in range(g // 2, H, g):
        for x in range(g // 2, W, g):
            d.ellipse([x - 1, y - 1, x + 1, y + 1], fill=cfg["dot"])

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + 10, x1, y1 + 10], cfg["radius"], fill=(60, 50, 30, 26))
    img = Image.alpha_composite(img.convert("RGBA"), sh.filter(ImageFilter.GaussianBlur(22))).convert("RGB")

    ImageDraw.Draw(img).rounded_rectangle(cfg["box"], cfg["radius"], fill=cfg["panel"])
    _spaced(ImageDraw.Draw(img), cfg["tag_xy"], "%s · %s" % (cfg["tag_prefix"], tag),
            ImageFont.truetype(cfg["font_regular"], cfg["tag_size"]), cfg["tag_color"])
    return img


def draw_stroke(img, cfg=CFG):
    """在贴完画面之后调用。描边压在最上层，否则会被画面盖住。"""
    w = int(cfg.get("stroke_width", 0))
    if w <= 0:
        return img
    x0, y0, x1, y1 = cfg["box"]
    ImageDraw.Draw(img).rounded_rectangle(
        [x0 + 1, y0 + 1, x1 - 1, y1 - 1], max(cfg["radius"] - 1, 0),
        outline=cfg["stroke"], width=w)
    return img


def make_mask(cfg=CFG):
    x0, y0, x1, y1 = cfg["box"]
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, x1 - x0 - 1, y1 - y0 - 1], cfg["radius"], fill=255)
    return m


def _layout(text, font, maxw):
    import re
    parts = re.findall(r"[^，。！？；：、]+[，。！？；：、]?", text)
    lines, cur = [], ""
    for p in parts:
        if font.getlength(cur + p) <= maxw or not cur:
            cur += p
        else:
            lines.append(cur)
            cur = p
    if cur:
        lines.append(cur)
    out = []
    for L in lines:
        while font.getlength(L) > maxw:
            k = len(L)
            while k > 1 and font.getlength(L[:k]) > maxw:
                k -= 1
            out.append(L[:k])
            L = L[k:]
        out.append(L)
    return out


def make_sub(text, cfg=CFG):
    """返回 (图, 高度)；叠到画面上时 y = sub_bottom - 高度。"""
    meas = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    start = 40 if len(text) > 30 else 44
    chosen = None
    for fs in [x for x in cfg["sub_fonts"] if x <= start]:
        f = ImageFont.truetype(cfg["font_bold"], fs)
        lines = _layout(text, f, cfg["sub_maxw"])
        if len(lines) == 1 or (fs <= 40 and len(lines) <= 2):
            chosen = (f, fs, lines)
            break
    if not chosen:
        f = ImageFont.truetype(cfg["font_bold"], cfg["sub_fonts"][-1])
        chosen = (f, cfg["sub_fonts"][-1], _layout(text, f, cfg["sub_maxw"]))
    f, fs, lines = chosen

    lh = int(fs * 1.35)
    widths = [meas.textlength(L, font=f) for L in lines]
    bw = int(max(widths)) + 72
    bh = lh * len(lines) + 17
    img = Image.new("RGBA", (cfg["w"], bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([(cfg["w"] - bw) / 2, 0, (cfg["w"] + bw) / 2, bh - 1], 12, fill=cfg["sub_fill"])
    yy = 9
    for L, wd in zip(lines, widths):
        d.text(((cfg["w"] - wd) / 2, yy), L, font=f, fill=(255, 255, 255, 255))
        yy += lh
    return img, bh


def make_all(tags, texts, cfg=CFG):
    root = cfg["out_dir"]
    for sub in ("bg", "sub"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    make_mask(cfg).save(os.path.join(root, "mask.png"))
    plan = {}
    for tag in tags:
        make_base(tag, cfg).save(os.path.join(root, "bg", "%s.png" % tag))
        img, bh = make_sub(texts[tag], cfg)
        img.save(os.path.join(root, "sub", "%s.png" % tag))
        plan[tag] = {"sub_h": bh, "sub_y": cfg["sub_bottom"] - bh}
    return plan


if __name__ == "__main__":
    p = make_all(["S01", "S02"], {"S01": "你敢相信吗", "S02": "现在你只需要给AI一段文案"})
    print(p)
