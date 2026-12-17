"""每次只使用一个指定的云端服务。云端不可用时仅在本机重试。"""
from __future__ import annotations

import base64
import logging
from functools import lru_cache
from threading import Lock
from time import monotonic

import httpx

from .. import llm
from ..config import settings
from ..schemas import AsrResult
from . import bilingual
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
        # faster-whisper 1.1+ 的 multilingual 在每个窗口复用编码结果检测语言，
        # 覆盖初始语言令牌。给出初始值可省去 language=None 触发的重复首窗编码。
        segments, _ = model.transcribe(
            samples, task="transcribe", language="zh", multilingual=True,
            vad_filter=True, beam_size=2, temperature=0.0, condition_on_previous_text=False,
        )
        return "".join(segment.text for segment in segments).strip()


def transcribe(audio: bytes, filename: str) -> AsrResult:
    start = monotonic()
    pcm, duration = normalize(audio, filename)
    mode = settings.asr_provider
    if mode not in ("qwen-asr", "whisper-local", "deepseek-asr", "paraformer-local"):
        raise AudioError(502, "语音服务配置有误，请改用文字输入")

    text = ""
    provider = mode
    try:
        if mode == "qwen-asr" and settings.asr_api_key not in ("", "sk-xxx"):
            text = _qwen(as_wav(pcm))
        elif mode == "deepseek-asr" and settings.deepseek_asr_api_key not in ("", "sk-xxx"):
            text = bilingual.deepseek(pcm)
    except (llm.LLMError, httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        log.warning("云端转写失败，切换本地识别（%s）", type(exc).__name__)

    if not text:
        # 显式指定的本地模型只调用自己。云端失败后优先使用已准备好的轻量双语模型。
        local_only = mode in ("whisper-local", "paraformer-local")
        choices = [mode] if local_only else (
            ["paraformer-local", "whisper-local"] if bilingual.available() else ["whisper-local"]
        )
        ran = False
        for provider in choices:
            try:
                text = bilingual.paraformer(pcm) if provider == "paraformer-local" else _local(pcm)
            except Exception as exc:
                log.warning("%s 不可用（%s）", provider, type(exc).__name__)
                continue
            ran = True
            # 识别结果为空时继续试下一个本地模型，全部为空才提示没听清。
            if text:
                break
        if not ran:
            raise AudioError(502, "语音识别暂不可用，请重试或改用文字输入")
    if not text:
        raise AudioError(400, "没有听清，请重新录音或改用文字输入")
    return AsrResult(text=text, duration_sec=round(duration, 3), provider=provider,
                     latency_ms=round((monotonic() - start) * 1000))
