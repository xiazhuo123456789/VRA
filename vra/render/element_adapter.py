"""元素级渲染后端。方案 2.x §10。

PIL 逐帧合成 → ffmpeg rawvideo 管道。支持任意位置/透明度/缩放/位移动画，
缓动曲线与逆向测量共用同一套定义（测到什么就能渲什么）。
转场：cut / dissolve（帧混合）。音轨复用共享混音函数。
"""

import os
import shutil
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..errors import err
from ..replication.planner import validate_timeline
from ..reverse.animation import EASINGS
from ..schema import write_json
from .base import RenderAdapter
from .ffmpeg_adapter import _hex_rgb, _wrap, find_cjk_font, mix_audio_tracks


def _ease_out_back(u):
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2


_CURVES = dict(EASINGS)
_CURVES["ease_out_back"] = _ease_out_back
_CURVES["ease_out"] = EASINGS["ease_out_quad"]
_CURVES["ease_in"] = EASINGS["ease_in_quad"]

_DIR_VEC = {"bottom_to_top": (0.0, 1.0), "top_to_bottom": (0.0, -1.0),
            "left_to_right": (-1.0, 0.0), "right_to_left": (1.0, 0.0)}


class ElementAdapter(RenderAdapter):
    name = "element"

    def check_available(self):
        exe = shutil.which("ffmpeg")
        if not exe:
            return {"available": False, "reason": "找不到 ffmpeg"}
        try:
            r = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True,
                               text=True, timeout=30)
            if "libx264" not in r.stdout:
                return {"available": False, "reason": "ffmpeg 缺 libx264 编码器"}
        except Exception as e:
            return {"available": False, "reason": str(e)}
        font = find_cjk_font()
        return {"available": True, "reason": None, "font": font,
                "font_warning": None if font else "未找到中文字体，中文将显示为方块"}

    def validate(self, manifest):
        validate_timeline(manifest["shots"])
        if not manifest.get("canvas", {}).get("width"):
            raise err("MANIFEST_INVALID", "缺画布尺寸")
        for s in manifest["shots"]:
            if not s.get("elements") and not s.get("visual", {}).get("background"):
                raise err("MANIFEST_INVALID", "%s 缺元素与背景" % s["shot_id"])
        return True

    def _run(self, cmd, timeout=900):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise err("RENDER_FAILED", (r.stderr or "").strip()[-500:], cmd=" ".join(cmd[:3]))
        return r

    # ---------- 图层 ----------
    def _build_layers(self, shot, canvas, font_path):
        w, h = canvas
        layers = []
        for e in sorted(shot.get("elements", []), key=lambda x: x.get("layer", 0)):
            if e["kind"] == "text":
                size = max(8, int(e.get("font_size", 0.05) * h))
                font = ImageFont.truetype(font_path, size)
                max_w = int(e.get("max_width", 0.86) * w)
                tmp = ImageDraw.Draw(Image.new("RGB", (8, 8)))
                lines = _wrap(tmp, e["text"], font, max_w)
                line_h = int(size * 1.25)
                tw = max(int(tmp.textlength(l, font=font)) for l in lines) + 8
                th = line_h * len(lines) + 8
                img = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
                d = ImageDraw.Draw(img)
                for i, l in enumerate(lines):
                    d.text((4, 4 + i * line_h), l, font=font,
                           fill=_hex_rgb(e.get("color", "#FFFFFF")) + (255,))
            elif e["kind"] == "rect":
                bw = max(2, int(e.get("width", 0.1) * w))
                bh = max(2, int(e.get("height", 0.04) * h))
                img = Image.new("RGBA", (bw, bh), _hex_rgb(e.get("color", "#E8B84B")) + (255,))
            else:
                raise err("MANIFEST_INVALID", "未知元素类型 %s" % e["kind"])
            layers.append((e, img))
        return layers

    def _shot_frame(self, shot, layers, canvas, t_local, cache):
        w, h = canvas
        settled = max([e.get("animation", {}).get("offset", 0)
                       + e.get("animation", {}).get("duration", 0)
                       for e, _ in layers] or [0])
        if cache.get("frame") is not None and t_local >= settled:
            return cache["frame"]
        bg = _hex_rgb(shot.get("visual", {}).get("background", "#101418"))
        frame = Image.new("RGB", (w, h), bg)
        for e, base in layers:
            anim = e.get("animation") or {}
            dur = anim.get("duration", 0)
            off = anim.get("offset", 0)
            u = float(np.clip((t_local - off) / dur, 0, 1)) if dur > 0 else 1.0
            curve = _CURVES.get(anim.get("easing", "linear"), _CURVES["linear"])
            prog = float(curve(u))
            cx, cy = e.get("position", [0.5, 0.5])
            dist = anim.get("distance_norm", 0)
            vec = _DIR_VEC.get(anim.get("direction"), (0.0, 0.0))
            px = (cx + vec[0] * dist * (1 - prog)) * w
            py = (cy + vec[1] * dist * (1 - prog)) * h
            op0 = anim.get("opacity_from", 1.0)
            alpha = op0 + (1 - op0) * prog
            sc0 = anim.get("scale_from", 1.0)
            scale = sc0 + (1 - sc0) * prog
            if alpha <= 0.01:
                continue
            sw = max(2, int(base.width * scale))
            sh = max(2, int(base.height * scale))
            layer = base.resize((sw, sh), Image.LANCZOS) if (sw, sh) != base.size else base
            if alpha < 0.999:
                a = layer.getchannel("A").point(lambda v: int(v * alpha))
                layer = layer.copy()
                layer.putalpha(a)
            frame.paste(layer, (int(px - sw / 2), int(py - sh / 2)), layer)
        arr = np.asarray(frame, dtype=np.uint8)
        if t_local >= settled:
            cache["frame"] = arr
        return arr

    # ---------- 渲染 ----------
    def render(self, manifest, output_path, workdir=None, log=print):
        st = self.check_available()
        if not st["available"]:
            raise err("BACKEND_UNAVAILABLE", st["reason"])
        self.validate(manifest)
        font = st.get("font")
        if not font:
            raise err("TOOL_MISSING", "没有可用中文字体")
        workdir = workdir or os.path.join(os.path.dirname(os.path.abspath(output_path)),
                                          "render_work_element")
        os.makedirs(workdir, exist_ok=True)
        canvas = (manifest["canvas"]["width"], manifest["canvas"]["height"])
        fps = manifest["fps"]
        shots = manifest["shots"]
        layers = [self._build_layers(s, canvas, font) for s in shots]
        caches = [{} for _ in shots]
        total = manifest["total_seconds"]
        n = int(round(total * fps))
        merged = os.path.join(workdir, "merged.mp4")
        cmd = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", "%dx%d" % canvas, "-r", str(fps), "-i", "-",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", merged, "-y"]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for k in range(n):
                t = k / fps
                idx = next((i for i, s in enumerate(shots) if s["start"] <= t < s["end"]),
                           len(shots) - 1)
                s = shots[idx]
                frame = self._shot_frame(s, layers[idx], canvas, t - s["start"], caches[idx])
                tsec = s.get("transition_seconds", 0)
                if s.get("transition_out") == "dissolve" and tsec > 0 and idx + 1 < len(shots) \
                        and t >= s["end"] - tsec:
                    nxt = shots[idx + 1]
                    f2 = self._shot_frame(nxt, layers[idx + 1], canvas,
                                          max(0.0, t - nxt["start"]), caches[idx + 1])
                    wgt = float(np.clip((t - (s["end"] - tsec)) / tsec, 0, 1))
                    frame = ((1 - wgt) * frame.astype(np.float32)
                             + wgt * f2.astype(np.float32)).astype(np.uint8)
                p.stdin.write(frame.tobytes())
                if k % (fps * 5) == 0:
                    log("元素渲染 %.1f/%.1fs" % (t, total))
        finally:
            p.stdin.close()
            err_out = p.stderr.read().decode()[:400]
            if p.wait() != 0:
                raise err("RENDER_FAILED", err_out)
        audio_state = mix_audio_tracks(merged, manifest, output_path, self._run)
        write_json(os.path.join(workdir, "render_log.json"),
                   {"backend": self.name, "output": output_path, "frames": n,
                    "audio": audio_state,
                    "note": "元素级逐帧渲染；缓动曲线与逆向测量共用定义"})
        return output_path