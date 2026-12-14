"""不联网，不要求模型文件。真实浏览器和本地模型联调见测试记录。"""
import base64
import json
import wave
from array import array
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import av
import httpx
import pytest
from fastapi.testclient import TestClient

from app import llm
from app.asr import analyze_expression, service, transcribe
from app.asr.audio import MAX_BYTES, MAX_SECONDS, normalize
from app.config import settings
from app.main import app

# autouse 夹具会替换 _complete，这里先留一份真实函数，用来检查请求头。
_real_complete = llm._complete
SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"
client = TestClient(app)


def wav(seconds=1, silent=False):
    data = BytesIO()
    with wave.open(data, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", ""))
        sample = b"\x00\x00" if silent else b"\x01\x12"
        w.writeframes(sample * 8000 * seconds)
    return data.getvalue()


def upload(content, name="answer.wav"):
    return client.post("/api/asr", files={"audio": (name, content, "application/octet-stream")})


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(settings, "asr_provider", "qwen-asr")
    monkeypatch.setattr(settings, "asr_api_key", "test-only")
    monkeypatch.setattr(llm, "_complete", Mock(return_value=" 识别结果 "))
    monkeypatch.setattr(service, "_local", Mock(return_value="本地结果"))


def test_upload_qwen():
    response = upload(wav(), "ANSWER.WAV")
    assert response.status_code == 200
    data = response.json()
    assert data["text"] == "识别结果" and data["provider"] == "qwen-asr"
    assert data["duration_sec"] == 1 and data["latency_ms"] >= 0
    body, base, key, timeout = llm._complete.call_args.args
    assert body["model"] == "qwen3-asr-flash" and "enable_thinking" not in body
    assert base == settings.asr_base_url and key == settings.asr_api_key
    url = body["messages"][0]["content"][0]["input_audio"]["data"]
    assert url.startswith("data:audio/wav;base64,")
    with wave.open(BytesIO(base64.b64decode(url.split(",")[1]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    service._local.assert_not_called()


@pytest.mark.parametrize("provider,key", [("whisper-local", "test-only"), ("qwen-asr", "")])
def test_local_only(monkeypatch, provider, key):
    monkeypatch.setattr(settings, "asr_provider", provider)
    monkeypatch.setattr(settings, "asr_api_key", key)
    assert transcribe(wav(), "voice.wav").provider == "whisper-local"
    llm._complete.assert_not_called()


@pytest.mark.parametrize("failure", [llm.LLMError("云端超时"), KeyError("choices"), ValueError("JSON")])
def test_fallback(failure):
    llm._complete.side_effect = failure
    data = upload(wav()).json()
    assert data["text"] == "本地结果" and data["provider"] == "whisper-local"


def test_services_unavailable():
    llm._complete.return_value = ""
    service._local.side_effect = RuntimeError("internal information")
    response = upload(wav())
    assert response.status_code == 502
    assert "文字输入" in response.json()["detail"]
    assert "internal information" not in response.text


def test_no_speech():
    llm._complete.return_value = " "
    service._local.return_value = ""
    assert upload(wav()).status_code == 400


@pytest.mark.parametrize("name,data,status", [
    ("voice.webm", b"", 400), ("empty.wav", wav(silent=True), 400),
    ("bad.webm", wav(), 415), ("test.ogg", wav(), 415),
    ("bad.wav", b"invalid", 415), ("bad.mp3", b"broken", 415),
], ids=["empty", "silence", "wrong-format", "unsupported", "bad-wav", "bad-mp3"])
def test_invalid_audio(name, data, status):
    response = upload(data, name)
    assert response.status_code == status and response.json()["detail"]
    llm._complete.assert_not_called()
    service._local.assert_not_called()


@pytest.mark.parametrize("fmt,codec", [("webm", "libopus"), ("mp3", "libmp3lame")])
def test_compressed_audio(fmt, codec):
    # 生成一秒钟的压缩音频，不把录音样本放进仓库。
    buf = BytesIO()
    with av.open(buf, mode="w", format=fmt) as container:
        stream = container.add_stream(codec, rate=48000)
        stream.codec_context.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=48000)
        frame.sample_rate = 48000
        frame.planes[0].update(array("h", [1000] * 48000))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    response = upload(buf.getvalue(), "sample." + fmt)
    assert response.status_code == 200
    assert response.json()["duration_sec"] == pytest.approx(1, abs=0.05)


def test_size_and_duration():
    assert upload(b"0" * (MAX_BYTES + 1)).status_code == 413
    assert upload(wav(MAX_SECONDS + 1)).status_code == 413
    assert normalize(wav(MAX_SECONDS), "limit.wav")[1] == MAX_SECONDS
    llm._complete.assert_not_called()


def test_expression_matches_samples():
    answer = json.loads((SAMPLES / "answer_voice.json").read_text(encoding="utf-8"))
    expected = json.loads((SAMPLES / "expression_stats.json").read_text(encoding="utf-8"))
    stats = analyze_expression(answer["text"], answer["duration_sec"])
    assert stats.model_dump() == expected


def test_word_counts():
    stats = analyze_expression("嗯，嗯，然后我觉得可能要对齐，应该对齐。", 6)
    assert not stats.duration_estimated
    assert stats.fillers == {"嗯": 2, "然后": 1}
    assert stats.hedges == {"可能": 1, "应该": 1}
    assert stats.self_weakening == {"我觉得": 1}
    assert stats.buzzwords == {"对齐": 2}


@pytest.mark.parametrize("duration", [None, 0, -1, float("nan")])
def test_estimated(duration):
    stats = analyze_expression("示例文字回答", duration)
    assert stats.duration_estimated and stats.duration_sec == 2 and stats.speed_cpm == 180
    assert analyze_expression("  ", duration).speed_cpm == 0


def test_asr_sends_its_own_key(monkeypatch):
    """语音服务单独配置时，只能带语音密钥，不能把文本模型密钥发出去。"""
    sent = {}

    class FakeClient:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass

        def post(self, url, headers, json):
            sent.update(url=url, auth=headers["Authorization"])
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm.httpx, "Client", FakeClient)
    monkeypatch.setattr(settings, "llm_api_key", "llm-key")
    monkeypatch.setattr(settings, "asr_api_key", "asr-key")
    monkeypatch.setattr(settings, "asr_base_url", "https://asr.example/v1")
    monkeypatch.setattr(llm, "_complete", _real_complete)
    assert llm.chat([], asr=True) == "ok"
    assert sent == {"url": "https://asr.example/v1/chat/completions", "auth": "Bearer asr-key"}
