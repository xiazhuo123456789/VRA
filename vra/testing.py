"""合成测试视频生成器。方案 2.x §13.2。

生成参数完全已知的动画视频（位移/透明度/缩放/缓动），
让逆向引擎测量后与真值对比误差——验证的是测量能力，不是文字描述。
"""

import json
import os
import subprocess
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .errors import err
from .render.ffmpeg_adapter import find_cjk_font
from .reverse.animation import EASINGS


def make_animation_clip(path, size=(640, 360), fps=30, duration=4.0,
                        enter_start=0.5, enter_duration=0.5,
                        y0=0.85, y1=0.5, x=0.5,
                        opacity0=0.0, scale0=0.8, easing="ease_out_cubic",
                        bg="#101820", text="测试标题", with_static_rect=True,
                        with_audio=False):
    """渲染已知动画参数的合成片。返回真值 dict（同时写 path+'.truth.json'）。"""
    exe = shutil.which("ffmpeg")
    font_path = find_cjk_font()
    if not exe or not font_path:
        raise err("TOOL_MISSING", "需要 ffmpeg 和中文字体")
    w, h = size
    fn = EASINGS[easing]
    font_size = int(h * 0.12)
    font = ImageFont.truetype(font_path, font_size)
    # 基础文字图层（RGBA）
    tmp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    tw = d.textlength(text, font=font)
    base = Image.new("RGBA", (int(tw) + 8, font_size + 12), (0, 0, 0, 0))
    bd = ImageDraw.Draw(base)
    bd.text((4, 2), text, font=font, fill=(255, 255, 255, 255))
    bg_rgb = tuple(int(bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    rect = None
    if with_static_rect:
        rect = {"bbox_norm": [0.06, 0.08, 0.16, 0.12], "color": "#E8B84B"}
    cmd = [exe, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", "%dx%d" % (w, h), "-r", str(fps), "-i", "-"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=%.2f" % duration]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd += [path, "-y"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    n = int(round(duration * fps))
    for k in range(n):
        t = k / fps
        u = float(np.clip((t - enter_start) / enter_duration, 0, 1))
        prog = float(fn(u))
        cy = y0 + (y1 - y0) * prog
        alpha = opacity0 + (1 - opacity0) * prog
        scale = scale0 + (1 - scale0) * prog
        frame = Image.new("RGB", (w, h), bg_rgb)
        if rect:
            rd = ImageDraw.Draw(frame)
            bx, by, bw, bh = rect["bbox_norm"]
            rc = tuple(int(rect["color"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            rd.rectangle([bx * w, by * h, bw * w, bh * h], fill=rc)
        if alpha > 0.01:
            sw = max(2, int(base.width * scale))
            sh = max(2, int(base.height * scale))
            layer = base.resize((sw, sh), Image.LANCZOS)
            a = layer.getchannel("A").point(lambda v: int(v * alpha))
            layer.putalpha(a)
            px = int(x * w - sw / 2)
            py = int(cy * h - sh / 2)
            frame.paste(layer, (px, py), layer)
        p.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())
    p.stdin.close()
    err_out = p.stderr.read().decode()[:300]
    if p.wait() != 0:
        raise err("RENDER_FAILED", "合成片渲染失败: " + err_out)
    truth = {
        "file": os.path.basename(path), "size": list(size), "fps": fps, "duration": duration,
        "text_element": {
            "text": text, "enter_start": enter_start, "enter_duration": enter_duration,
            "x": x, "y_start": y0, "y_end": y1,
            "opacity_from": opacity0, "opacity_to": 1.0,
            "scale_from": scale0, "scale_to": 1.0,
            "easing": easing, "direction": "bottom_to_top" if y1 < y0 else "top_to_bottom",
        },
        "static_rect": rect,
    }
    with open(path + ".truth.json", "w", encoding="utf-8") as fp:
        json.dump(truth, fp, ensure_ascii=False, indent=1)
    return truth


def make_vfr_clip(path, size="320x180"):
    """变帧率样本：setpts 非线性时间戳。用于 VFR 时间体系测试。"""
    exe = shutil.which("ffmpeg")
    cmd = [exe, "-v", "error", "-f", "lavfi", "-i",
           "color=c=0x203040:s=%s:r=30:d=3" % size,
           "-vf", "setpts='PTS*(1+0.3*sin(N/10))'", "-fps_mode", "vfr",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", path, "-y"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        # ffmpeg 4.4 没有 -fps_mode，用 -vsync
        cmd = [c if c != "-fps_mode" else "-vsync" for c in cmd]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise err("RENDER_FAILED", r.stderr[:300])
    return path