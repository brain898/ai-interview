"""优先调用百炼。离线时复用本地模型，不在面试中下载权重。"""
from __future__ import annotations

import base64
import logging
from functools import lru_cache
from threading import Lock
from time import monotonic

from .. import llm
from ..config import settings
from ..schemas import AsrResult
from .audio import AudioError, as_wav, normalize

log = logging.getLogger(__name__)
_local_lock = Lock()


def _qwen(wav: bytes) -> str:
    data = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
    messages = [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": data}}]}]
    return llm.chat(messages, asr=True, timeout=15).strip()


@lru_cache(maxsize=1)
def _load_model(model: str, device: str):
    from faster_whisper import WhisperModel

    return WhisperModel(model, device=device, compute_type="int8" if device == "cpu" else "default",
                        local_files_only=True)


def _local(pcm: bytes) -> str:
    import numpy as np

    # 已经是单声道 16 kHz，直接送浮点采样，避免 Whisper 二次解码。
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    # 模型和分段迭代器都在锁内使用，避免并发首次加载多份模型。
    with _local_lock:
        model = _load_model(settings.whisper_model, settings.whisper_device)
        segments, _ = model.transcribe(samples, language="zh", vad_filter=True, beam_size=3,
                                       condition_on_previous_text=False)
        return "".join(segment.text for segment in segments).strip()


def transcribe(audio: bytes, filename: str) -> AsrResult:
    start = monotonic()
    pcm, duration = normalize(audio, filename)
    if settings.asr_provider not in ("qwen-asr", "whisper-local"):
        raise AudioError(502, "语音服务配置有误，请改用文字输入")

    text = ""
    provider = "qwen-asr"
    if settings.asr_provider == provider and settings.asr_api_key not in ("", "sk-xxx"):
        try:
            text = _qwen(as_wav(pcm))
        except (llm.LLMError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            # 原始错误可能包含服务端回显的语音内容，只记错误类型。
            log.warning("云端转写失败，切换本地识别（%s）", type(exc).__name__)

    if not text:
        provider = "whisper-local"
        try:
            text = _local(pcm)
        except Exception as exc:
            log.warning("本地识别不可用（%s），请检查模型和运行环境", type(exc).__name__)
            raise AudioError(502, "语音识别暂不可用，请重试或改用文字输入") from exc
    if not text:
        raise AudioError(400, "没有听清，请重新录音或改用文字输入")
    return AsrResult(text=text, duration_sec=round(duration, 3), provider=provider,
                     latency_ms=round((monotonic() - start) * 1000))
