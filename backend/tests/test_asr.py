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
_real_local = service._local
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
def offline(monkeypatch, tmp_path):
    # 与本机下载过的模型和环境变量隔离。
    monkeypatch.setattr(settings, "paraformer_dir", tmp_path)
    monkeypatch.setattr(settings, "deepseek_asr_api_key", "")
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


def test_bilingual_local_preserves_language(monkeypatch):
    from app.asr import bilingual

    monkeypatch.setattr(settings, "asr_provider", "paraformer-local")
    mixed = "我用 Java 设计 API 接口。I also use Python."
    recognize = Mock(return_value=mixed)
    monkeypatch.setattr(bilingual, "paraformer", recognize)
    res = upload(wav())
    assert res.status_code == 200 and res.json()["text"] == mixed
    assert res.json()["provider"] == "paraformer-local"
    recognize.assert_called_once()
    service._local.assert_not_called()
    llm._complete.assert_not_called()


def test_cached_bilingual_fallback(monkeypatch):
    from app.asr import bilingual

    monkeypatch.setattr(bilingual, "available", lambda: True)
    recognize = Mock(return_value="hello 你好")
    monkeypatch.setattr(bilingual, "paraformer", recognize)
    # 原云端配置成功时不重复识别。
    assert upload(wav()).json()["provider"] == "qwen-asr"
    recognize.assert_not_called()
    llm._complete.side_effect = llm.LLMError("timeout")
    assert upload(wav()).json()["text"] == "hello 你好"
    recognize.assert_called_once()
    service._local.assert_not_called()
    recognize.side_effect = RuntimeError("model not available")
    assert upload(wav()).json()["provider"] == "whisper-local"
    service._local.assert_called_once()


def test_empty_bilingual_result_tries_whisper(monkeypatch):
    from app.asr import bilingual

    monkeypatch.setattr(bilingual, "available", lambda: True)
    monkeypatch.setattr(bilingual, "paraformer", Mock(return_value=""))
    llm._complete.side_effect = llm.LLMError("timeout")
    res = upload(wav())
    assert res.status_code == 200 and res.json()["provider"] == "whisper-local"
    service._local.return_value = ""
    assert upload(wav()).status_code == 400


def test_deepseek_only_uses_its_own_key(monkeypatch):
    from app.asr import bilingual

    monkeypatch.setattr(settings, "asr_provider", "deepseek-asr")
    deep = Mock(return_value="English 和中文")
    monkeypatch.setattr(bilingual, "deepseek", deep)
    assert upload(wav()).json()["provider"] == "whisper-local"
    deep.assert_not_called()
    monkeypatch.setattr(settings, "deepseek_asr_api_key", "dedicated-test-key")
    data = upload(wav()).json()
    assert data["provider"] == "deepseek-asr" and data["text"] == "English 和中文"
    deep.assert_called_once()
    llm._complete.assert_not_called()


def test_deepseek_long_request(monkeypatch):
    from app.asr import bilingual

    monkeypatch.setattr(settings, "asr_provider", "deepseek-asr")
    monkeypatch.setattr(settings, "deepseek_asr_api_key", "dedicated-test-key")
    received = []

    class Client:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass

        def post(self, url, headers, files):
            assert url == "https://api.deepseek.com/v1/tools/asr"
            assert headers["Authorization"] == "Bearer dedicated-test-key"
            fname, data, mime = files["file"]
            assert fname.endswith(".wav") and mime == "audio/wav" and len(data) < 8 * 1024**2
            with wave.open(BytesIO(data), "rb") as audio:
                assert audio.getnframes() <= 120 * 16000
                received.append(audio.readframes(audio.getnframes()))
            return httpx.Response(200, request=httpx.Request("POST", url),
                                  json={"text": "中英" if len(received) == 1 else "mixed"})

    monkeypatch.setattr(bilingual.httpx, "Client", Client)
    pcm = b"\x01\x12" * (180 * 16000)
    assert bilingual.deepseek(pcm) == "中英 mixed"
    assert len(received) == 2 and b"".join(received) == pcm


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("timeout"), ValueError("JSON"), KeyError("text")])
def test_deepseek_failure_is_local_only(monkeypatch, failure):
    from app.asr import bilingual

    monkeypatch.setattr(settings, "asr_provider", "deepseek-asr")
    monkeypatch.setattr(settings, "deepseek_asr_api_key", "dedicated-test-key")
    monkeypatch.setattr(bilingual, "deepseek", Mock(side_effect=failure))
    assert upload(wav()).json()["provider"] == "whisper-local"
    llm._complete.assert_not_called()
    service._local.assert_called_once()


def test_whisper_auto_detects_per_window(monkeypatch):
    from types import SimpleNamespace

    model = Mock()
    model.transcribe.return_value = ([SimpleNamespace(text="Hello"), SimpleNamespace(text=" 你好")], None)
    monkeypatch.setattr(service, "_load_model", lambda *a: model)
    assert _real_local(b"\x11\x11" * 16000) == "Hello 你好"
    kwargs = model.transcribe.call_args.kwargs
    assert kwargs["task"] == "transcribe" and kwargs["multilingual"] is True


@pytest.mark.parametrize("seconds", [1, 10, 11, 24, 25, 119, 120, 179, 180])
def test_chunks_are_contiguous(seconds):
    from app.asr.bilingual import chunks

    pcm = bytes(range(250)) * (seconds * 128)
    for limit in [10, 24, 119]:
        parts = list(chunks(pcm, limit))
        assert all(0 < len(part) <= limit * 32000 for part in parts)
        assert b"".join(parts) == pcm


def test_short_click_does_not_request_asr():
    from app.asr.audio import RATE, as_wav

    sample = b"\x01\x12"
    response = upload(as_wav(sample * (RATE // 10 - 1)))
    assert response.status_code == 400 and "太短" in response.json()["detail"]
    llm._complete.assert_not_called()
    service._local.assert_not_called()
    assert upload(as_wav(sample * (RATE // 10))).status_code == 200


@pytest.mark.parametrize("limit", [10, 24, 119])
def test_chunks_reserve_tail_when_just_over_limit(limit):
    from app.asr.audio import RATE
    from app.asr.bilingual import chunks

    # 最后一帧为静音，整段仅超出一个采样点。
    pcm = b"\x01\x12" * (limit * RATE - 320) + b"\x00\x00" * 321
    parts = list(chunks(pcm, limit))
    assert len(parts) == 2 and b"".join(parts) == pcm
    assert all(RATE * 2 <= len(p) <= limit * RATE * 2 for p in parts)


@pytest.mark.parametrize("limit", [10, 24, 119])
def test_chunks_prefer_real_pause_over_quiet_frame(limit):
    from app.asr.audio import RATE
    from app.asr.bilingual import chunks

    samples = array("h", [3000] * ((limit + 3) * RATE))
    # 一个完全静音的瞬间，随后有整段低音量的停顿。
    short = (limit - 3) * RATE
    samples[short:short + 320] = array("h", [0] * 320)
    pause = (limit - 2) * RATE
    samples[pause:pause + RATE // 2] = array("h", [20] * (RATE // 2))
    parts = list(chunks(samples.tobytes(), limit))
    cut = len(parts[0]) // 2
    assert pause < cut < pause + RATE // 2
    assert b"".join(parts) == samples.tobytes()


def test_local_cut_inside_first_pause():
    from app.asr.audio import RATE
    from app.asr.bilingual import chunks

    pcm = b"\x10\x10" * (RATE * 4) + b"\x00\x00" * RATE + b"\x10\x10" * (RATE * 8)
    parts = list(chunks(pcm, 10, search_seconds=7))
    assert len(parts) == 2 and b"".join(parts) == pcm
    assert len(parts[0]) / (2 * RATE) == pytest.approx(4.5, abs=0.02)
