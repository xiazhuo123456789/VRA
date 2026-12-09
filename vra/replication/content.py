"""新内容解析。方案 §10.1。

支持纯文本 / Markdown / 脚本。先理解结构再迁移风格；
不复制参考视频的原始口播或受保护表达。
"""

import os
import re

from ..errors import err


def parse_content(text):
    """把新文案拆成句子块。返回 {"blocks": [...], "total_chars": N}。"""
    text = (text or "").strip()
    if not text:
        raise err("CONTENT_EMPTY")
    # Markdown 标题作为章节标记
    blocks = []
    section = None
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        m = re.match(r"^#{1,6}\s+(.*)", para)
        if m:
            section = m.group(1).strip()
            para = para[m.end():].strip()
            if not para:
                continue
        # 按中文/英文句末标点切句
        sents = [s.strip() for s in re.split(r"(?<=[。！？!?；;])\s*", para) if s.strip()]
        for s in sents:
            blocks.append({"text": s, "section": section, "chars": len(s)})
    if not blocks:
        raise err("CONTENT_EMPTY", "没有解析出任何句子")
    return {"blocks": blocks, "total_chars": sum(b["chars"] for b in blocks)}


def load_content(path_or_text):
    if os.path.isfile(path_or_text):
        with open(path_or_text, encoding="utf-8") as fp:
            return parse_content(fp.read())
    return parse_content(path_or_text)


def estimate_speech_seconds(text, chars_per_second=4.2, pause_seconds=0.25):
    """中文口播时长估计：约 4.2 字/秒 + 句尾停顿。这是估计值，TTS 后应以实测替换。"""
    n = len(re.sub(r"\s", "", text))
    return round(n / chars_per_second + pause_seconds, 2)