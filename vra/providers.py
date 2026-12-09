"""ASR / TTS Provider 注册表。方案 2.x §14。

环境里没有可用引擎就如实标 NOT_AVAILABLE，不伪造转写/配音结果。
接入新引擎：实现 transcribe/synthesize 并 register。
"""

import importlib.util
import os
import shutil


def _whisper_available():
    if shutil.which("whisper"):
        return "whisper-cli"
    if importlib.util.find_spec("whisper"):
        return "whisper-python"
    if importlib.util.find_spec("faster_whisper"):
        return "faster-whisper"
    return None


def _tts_available():
    if importlib.util.find_spec("edge_tts"):
        return "edge-tts"
    if shutil.which("espeak-ng") or shutil.which("espeak"):
        return "espeak"
    return None


def asr_status():
    engine = _whisper_available()
    if engine:
        return {"status": "AVAILABLE", "engine": engine}
    return {"status": "NOT_AVAILABLE", "engine": None,
            "reason": "环境未安装 whisper/faster-whisper；转写不可用，不伪造文本"}


def tts_status():
    engine = _tts_available()
    if engine:
        return {"status": "AVAILABLE", "engine": engine}
    return {"status": "NOT_AVAILABLE", "engine": None,
            "reason": "环境未安装 TTS 引擎；配音不可用，渲染走静音轨并标注"}


def transcribe(audio_path, model_size="tiny"):
    """faster-whisper 转写。模型下载/推理失败如实返回 NOT_AVAILABLE。"""
    st = asr_status()
    if st["status"] != "AVAILABLE":
        return {"status": "NOT_AVAILABLE", "text": None, "reason": st["reason"]}
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, info = model.transcribe(audio_path)
        text = "".join(s.text for s in segments).strip()
        return {"status": "OK", "text": text, "engine": st["engine"],
                "language": info.language, "model": model_size}
    except Exception as e:
        return {"status": "NOT_AVAILABLE", "text": None,
                "reason": "faster-whisper 运行失败：%s" % str(e)[:200]}


def synthesize(text, out_path, voice="zh-CN-XiaoxiaoNeural"):
    """edge-tts 合成。网络/服务失败如实返回 NOT_AVAILABLE，不伪造音频。"""
    st = tts_status()
    if st["status"] != "AVAILABLE":
        return {"status": "NOT_AVAILABLE", "path": None, "reason": st["reason"]}
    try:
        import asyncio

        import edge_tts

        async def _run():
            await edge_tts.Communicate(text, voice).save(out_path)
        asyncio.run(_run())
        if not os.path.isfile(out_path) or os.path.getsize(out_path) < 1000:
            return {"status": "NOT_AVAILABLE", "path": None,
                    "reason": "edge-tts 未产出有效音频"}
        return {"status": "OK", "path": out_path, "engine": st["engine"], "voice": voice}
    except Exception as e:
        return {"status": "NOT_AVAILABLE", "path": None,
                "reason": "edge-tts 运行失败：%s" % str(e)[:200]}