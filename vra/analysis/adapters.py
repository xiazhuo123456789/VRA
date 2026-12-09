"""外部模型适配器：OCR / ASR / LLM。方案 §6.5 / §6.7。

模型和服务一律通过 Adapter 接入，保留名称、版本和参数。
不可用时返回明确的 NOT_AVAILABLE 状态，绝不编造结果。
"""

import os
import shutil
import subprocess


def ocr_status():
    exe = shutil.which("tesseract")
    if not exe:
        return {"available": False, "engine": None}
    try:
        ver = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15)
        version = (ver.stdout or ver.stderr).splitlines()[0]
    except Exception:
        version = "unknown"
    langs = []
    try:
        r = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=15)
        langs = [l.strip() for l in (r.stdout or r.stderr).splitlines()[1:] if l.strip()]
    except Exception:
        pass
    return {"available": True, "engine": "tesseract", "version": version, "langs": langs}


def ocr_image(image_path, lang=None, timeout=60):
    """OCR 一张图，返回词级框。坐标为原图像素。失败返回 None，不猜。"""
    st = ocr_status()
    if not st["available"]:
        return None
    if lang is None:
        lang = "chi_sim+eng" if "chi_sim" in st["langs"] else "eng"
    try:
        r = subprocess.run([shutil.which("tesseract"), image_path, "stdout",
                            "-l", lang, "--psm", "11", "tsv"],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0:
        return None
    words = []
    lines = r.stdout.splitlines()
    if len(lines) < 2:
        return words
    header = lines[0].split("\t")
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) != len(header):
            continue
        d = dict(zip(header, parts))
        try:
            conf = float(d.get("conf", -1))
            text = (d.get("text") or "").strip()
            if conf < 30 or not text:
                continue
            words.append({"text": text, "conf": round(conf, 1),
                          "x": int(d["left"]), "y": int(d["top"]),
                          "w": int(d["width"]), "h": int(d["height"])})
        except (ValueError, KeyError):
            continue
    return words


def asr_status():
    for name in ("whisper", "whisperx"):
        if shutil.which(name):
            return {"available": True, "engine": name}
    try:
        import faster_whisper  # noqa: F401
        return {"available": True, "engine": "faster_whisper"}
    except ImportError:
        pass
    return {"available": False, "engine": None,
            "note": "未安装 ASR 引擎；语音文本标记为 NOT_AVAILABLE，不编造"}


def llm_status():
    """叙事推断可选接 LLM。当前环境无凭证时用语义规则推断并标 inferred。"""
    if os.environ.get("VRA_LLM_ENDPOINT") and os.environ.get("VRA_LLM_KEY"):
        return {"available": True, "engine": "custom_endpoint"}
    return {"available": False, "engine": None,
            "note": "叙事分析使用测量数据 + 规则推断，全部标 inferred"}