"""ASR/TTS Provider 真实往返验收（环境有引擎时实测，无引擎如实 NOT_AVAILABLE）。"""
import os

from vra.providers import asr_status, synthesize, transcribe, tts_status


def test_tts_asr_roundtrip(tmp_path):
    st = tts_status()
    if st["status"] != "AVAILABLE":
        r = synthesize("测试", str(tmp_path / "x.mp3"))
        assert r["status"] == "NOT_AVAILABLE" and r["reason"]
        return
    out = str(tmp_path / "voice.mp3")
    r = synthesize("逆影万物，元素级视频逆向工程。", out)
    assert r["status"] == "OK", r
    assert os.path.getsize(out) > 1000
    ast = asr_status()
    if ast["status"] != "AVAILABLE":
        return
    t = transcribe(out)
    assert t["status"] == "OK", t
    assert t["text"], "转写结果为空"
    assert t["language"] == "zh"