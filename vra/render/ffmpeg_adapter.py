"""FFmpeg 渲染后端。方案 §11.2。

流程：风格参数 → PIL 渲染每镜卡片（CJK 字体）→ ffmpeg 逐镜成片
（scale_in 用 zoompan，fade_in 用 fade）→ 硬切 concat / 叠化 xfade → 混音轨。
不依赖任何单一第三方服务；缺字体/编码器时返回结构化错误。
"""

import os
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont

from ..errors import err
from ..replication.planner import validate_timeline
from ..schema import write_json
from .base import RenderAdapter

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
]


def find_cjk_font():
    for p in FONT_CANDIDATES:
        if os.path.isfile(p):
            return p
    # fc-list 兜底
    if shutil.which("fc-list"):
        try:
            r = subprocess.run(["fc-list", ":lang=zh", "file"], capture_output=True,
                               text=True, timeout=15)
            for line in r.stdout.splitlines():
                p = line.split(":")[0].strip()
                if os.path.isfile(p):
                    return p
        except Exception:
            pass
    return None


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def render_card(shot, canvas, font_path, out_path):
    """按分镜的 visual 参数画一张卡片。全部参数来自风格规则，可执行、可复算。"""
    w, h = canvas
    v = shot["visual"]
    im = Image.new("RGB", (w, h), _hex_rgb(v["background"]))
    d = ImageDraw.Draw(im)
    # 强调色装饰条（取自风格色板第二色）
    palette = v.get("palette") or [v["background"]]
    accent = palette[1] if len(palette) > 1 else palette[0]
    d.rectangle([0, int(h * 0.06), int(w * 0.12), int(h * 0.06) + max(4, h // 200)],
                fill=_hex_rgb(accent))
    if v.get("title"):
        size = max(24, int(v.get("title_size", 0.09) * h))
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(d, v["title"], font, int(w * 0.84))
        ty = int(h * 0.30)
        for line in lines[:3]:
            tw = d.textlength(line, font=font)
            d.text(((w - tw) / 2, ty), line, font=font, fill=_hex_rgb(v["text_color"]))
            ty += int(size * 1.3)
    if v.get("subtitle"):
        size = max(16, int(v.get("subtitle_size", 0.045) * h))
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(d, v["subtitle"], font, int(w * 0.86))
        cy = v.get("subtitle_center_y", 0.85)
        total_h = len(lines) * size * 1.35
        sy = int(h * cy - total_h / 2)
        for line in lines[:4]:
            tw = d.textlength(line, font=font)
            d.text(((w - tw) / 2, sy), line, font=font, fill=_hex_rgb(v["text_color"]))
            sy += int(size * 1.35)
    im.save(out_path)
    return out_path


class FFmpegAdapter(RenderAdapter):
    name = "ffmpeg"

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
            if not s.get("visual", {}).get("background"):
                raise err("MANIFEST_INVALID", "%s 缺背景色" % s["shot_id"])
        return True

    def _run(self, cmd, timeout=900):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise err("RENDER_FAILED", (r.stderr or "").strip()[-500:], cmd=" ".join(cmd[:3]))
        return r

    def render(self, manifest, output_path, workdir=None, log=print):
        st = self.check_available()
        if not st["available"]:
            raise err("BACKEND_UNAVAILABLE", st["reason"])
        self.validate(manifest)
        font = st.get("font")
        if not font:
            raise err("TOOL_MISSING", "没有可用中文字体，无法渲染文字卡片")
        workdir = workdir or os.path.join(os.path.dirname(os.path.abspath(output_path)), "render_work")
        os.makedirs(workdir, exist_ok=True)
        canvas = (manifest["canvas"]["width"], manifest["canvas"]["height"])
        fps = manifest["fps"]
        shots = manifest["shots"]
        clips = []
        for i, s in enumerate(shots):
            card = os.path.join(workdir, "%s.png" % s["shot_id"])
            render_card(s, canvas, font, card)
            dur = round(s["end"] - s["start"], 3)
            clip = os.path.join(workdir, "%s.mp4" % s["shot_id"])
            motion = s.get("motion", {})
            if motion.get("type") == "scale_in":
                nframes = max(2, int(round(dur * fps)))
                growth = 0.05
                vf = ("zoompan=z='1+%f*on/%d':d=%d:s=%dx%d:fps=%d,"
                      "format=yuv420p" % (growth, nframes, nframes, canvas[0], canvas[1], fps))
                cmd = ["ffmpeg", "-v", "error", "-i", card, "-vf", vf,
                       "-t", "%.3f" % dur, "-c:v", "libx264", "-preset", "veryfast",
                       "-r", str(fps), clip, "-y"]
            else:
                fade_d = min(motion.get("duration", 0.4), dur / 2)
                vf = "scale=%d:%d,fade=t=in:st=0:d=%.2f,format=yuv420p" % (canvas[0], canvas[1], fade_d)
                cmd = ["ffmpeg", "-v", "error", "-loop", "1", "-i", card,
                       "-vf", vf, "-t", "%.3f" % dur, "-c:v", "libx264",
                       "-preset", "veryfast", "-r", str(fps), clip, "-y"]
            log("渲染 %s（%.2fs，%s）" % (s["shot_id"], dur, motion.get("type", "fade_in")))
            self._run(cmd)
            clips.append(clip)

        merged = os.path.join(workdir, "merged.mp4")
        use_dissolve = any(s.get("transition_out") == "dissolve" for s in shots[:-1])
        if len(clips) == 1:
            shutil.copyfile(clips[0], merged)
        elif not use_dissolve:
            lst = os.path.join(workdir, "concat.txt")
            with open(lst, "w", encoding="utf-8") as fp:
                for c in clips:
                    fp.write("file '%s'\n" % os.path.abspath(c).replace("'", r"'\''"))
            self._run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0",
                       "-i", lst, "-c", "copy", merged, "-y"])
        else:
            # xfade 链：offset 累计减去转场时长
            inputs = []
            for c in clips:
                inputs += ["-i", c]
            fc, prev, offset = [], "[0:v]", 0.0
            for i in range(1, len(clips)):
                d = shots[i - 1]["end"] - shots[i - 1]["start"]
                offset += d - shots[i - 1].get("transition_seconds", 0.3)
                label = "[v%d]" % i
                fc.append("%s[%d:v]xfade=transition=fade:duration=%.2f:offset=%.3f%s"
                          % (prev, i, shots[i - 1].get("transition_seconds", 0.3), offset, label))
                prev = label
            self._run(["ffmpeg", "-v", "error"] + inputs +
                      ["-filter_complex", ";".join(fc), "-map", prev,
                       "-c:v", "libx264", "-preset", "veryfast", "-r", str(fps), merged, "-y"])

        # 音轨：有则混，无则静音轨（TTS 属外部依赖，明确标注）
        audio_state = mix_audio_tracks(merged, manifest, output_path, self._run)
        write_json(os.path.join(workdir, "render_log.json"),
                   {"backend": self.name, "clips": clips, "output": output_path,
                    "audio": audio_state})
        return output_path


def mix_audio_tracks(merged, manifest, output_path, run):
    """混音轨（共享给各渲染后端）。无音轨时渲染静音轨并明确标注。"""
    tracks = manifest.get("audio", {}).get("tracks") or []
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    if tracks:
        inputs = ["-i", merged]
        fc, maps = [], []
        for i, tr in enumerate(tracks):
            if not os.path.isfile(tr["path"]):
                raise err("ASSET_MISSING", tr["path"])
            inputs += ["-i", tr["path"]]
            delay = int(tr.get("start_seconds", 0) * 1000)
            fc.append("[%d:a]adelay=%d|%d[a%d]" % (i + 1, delay, delay, i))
            maps.append("[a%d]" % i)
        if len(tracks) == 1:
            cmd = ["ffmpeg", "-v", "error"] + inputs + ["-filter_complex", ";".join(fc),
                   "-map", "0:v", "-map", maps[0], "-c:v", "copy", "-c:a", "aac",
                   "-ar", "44100", "-shortest", output_path, "-y"]
        else:
            fc.append("%samix=inputs=%d:duration=longest[aout]" % ("".join(maps), len(maps)))
            cmd = ["ffmpeg", "-v", "error"] + inputs + ["-filter_complex", ";".join(fc),
                   "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac",
                   "-ar", "44100", "-shortest", output_path, "-y"]
        run(cmd)
    else:
        run(["ffmpeg", "-v", "error", "-i", merged,
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
             "-shortest", output_path, "-y"])
    return "mixed" if tracks else "silent(TTS外部依赖)"