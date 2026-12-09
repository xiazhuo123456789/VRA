#!/usr/bin/env python3
"""
contact_sheet.py — 把某几秒拆成连续帧拼图，用来看「从哪一帧开始变、变了多少」。

用法：
    python3 contact_sheet.py ref.mp4 --from 194 --to 198 --n 27 --out 联系表.jpg
    python3 contact_sheet.py ref.mp4 --from 6.4 --to 7.0 --n 20 --cols 5 --width 260
    python3 contact_sheet.py ref.mp4 --from 194 --to 198 --n 27 --fast   # 只取关键帧，快但起点可能偏

默认走精确定位（先解码到起点），适合几秒的片段。--fast 走关键帧定位，长片前段用它会快很多，但起点可能偏几帧。
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont


def grab(video, t0, t1, n, outdir, width, fast):
    dur = max(0.04, t1 - t0)
    fps = n / dur
    vf = "fps=%.4f,scale=%d:-2" % (fps, width)
    if fast:
        cmd = ["ffmpeg", "-v", "error", "-ss", "%.3f" % t0, "-t", "%.3f" % dur,
               "-i", video, "-vf", vf, "-q:v", "2", os.path.join(outdir, "%03d.jpg"), "-y"]
    else:
        cmd = ["ffmpeg", "-v", "error", "-i", video, "-ss", "%.3f" % t0, "-t", "%.3f" % dur,
               "-vf", vf, "-q:v", "2", os.path.join(outdir, "%03d.jpg"), "-y"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("ffmpeg 抽帧失败: " + r.stderr.strip()[:400])
    files = sorted(f for f in os.listdir(outdir) if f.endswith(".jpg"))
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--from", dest="t0", type=float, required=True, help="起点秒")
    ap.add_argument("--to", dest="t1", type=float, required=True, help="终点秒")
    ap.add_argument("--n", type=int, default=12, help="要几帧，默认 12")
    ap.add_argument("--cols", type=int, default=0, help="每行几格，默认自动")
    ap.add_argument("--width", type=int, default=320, help="每格宽度像素，默认 320")
    ap.add_argument("--out", default="contact_sheet.jpg")
    ap.add_argument("--no-label", action="store_true", help="不写时间标签")
    ap.add_argument("--fast", action="store_true", help="关键帧定位，快但起点可能偏")
    args = ap.parse_args()

    if args.t1 <= args.t0:
        sys.exit("--to 必须大于 --from")

    tmp = tempfile.mkdtemp(prefix="cs_")
    try:
        files = grab(args.video, args.t0, args.t1, args.n, tmp, args.width, args.fast)
        if not files:
            sys.exit("没抽到帧，检查 --from/--to 是否超出片长")
        imgs = [Image.open(os.path.join(tmp, f)).convert("RGB") for f in files]
        cw, ch = imgs[0].size
        cols = args.cols or min(len(imgs), 7)
        rows = (len(imgs) + cols - 1) // cols
        pad = 4
        label_h = 0 if args.no_label else 16
        sheet = Image.new("RGB", (cols * (cw + pad) + pad,
                                 rows * (ch + pad + label_h) + pad), (24, 24, 24))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.load_default(size=13)
        except TypeError:
            font = ImageFont.load_default()
        step = (args.t1 - args.t0) / max(1, len(imgs))
        for i, im in enumerate(imgs):
            r, c = divmod(i, cols)
            x = pad + c * (cw + pad)
            y = pad + r * (ch + pad + label_h)
            sheet.paste(im, (x, y))
            if not args.no_label:
                t = args.t0 + i * step
                draw.text((x + 3, y + ch + 1), "+%.2fs (%.2f)" % (i * step, t),
                          fill=(235, 235, 235), font=font)
        sheet.save(args.out, quality=92)
        print("已写出 %s  共 %d 帧  每格 %dx%d  步长 %.3fs" % (
            args.out, len(imgs), cw, ch, step))
        print("起点 %.3fs 到 %.3fs" % (args.t0, args.t1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
