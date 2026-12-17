"""双语转录。模型在面试开始前准备，识别请求不下载文件。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from threading import Lock

import httpx
import numpy as np

from ..config import settings
from .audio import RATE, as_wav

DEEPSEEK_URL = "https://api.deepseek.com/v1/tools/asr"
MODEL_FILE = "model.int8.onnx"
TOKENS = "tokens.txt"
_lock = Lock()


def available() -> bool:
    root = Path(settings.paraformer_dir)
    return (root / MODEL_FILE).is_file() and (root / TOKENS).is_file()


@lru_cache(maxsize=1)
def _load(directory: str):
    import sherpa_onnx

    root = Path(directory)
    return sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=str(root / MODEL_FILE), tokens=str(root / TOKENS),
        sample_rate=RATE, num_threads=2, provider="cpu",
    )


def chunks(pcm: bytes, seconds: int):
    """每段不超过上限，优先在尾部低音量处切分，不重叠、不丢采样。"""
    samples = np.frombuffer(pcm, dtype="<i2")
    frame = RATE // 50
    start, limit = 0, RATE * seconds
    while len(samples) - start > limit:
        end = start + limit
        lo = end - min(4 * RATE, limit // 4)
        window = samples[lo:end].astype(np.float32).reshape(-1, frame)
        energy = np.mean(window * window, axis=1)
        # 以低能量窗口的中心为边界，不切掉窗口本身。
        split = lo + int(energy.argmin()) * frame + frame // 2
        yield pcm[start * 2:split * 2]
        start = split
    yield pcm[start * 2:]


def paraformer(pcm: bytes) -> str:
    pieces = []
    # 限制一次推理的序列长度，避免长回答的注意力矩阵占用过多内存。
    for part in chunks(pcm, 24):
        samples = np.frombuffer(part, dtype="<i2").astype(np.float32) / 32768.0
        with _lock:
            model = _load(str(settings.paraformer_dir))
            stream = model.create_stream()
            stream.accept_waveform(RATE, samples)
            model.decode_stream(stream)
            text = stream.result.text.strip()
        if text:
            pieces.append(text)
    return " ".join(pieces)


def deepseek(pcm: bytes) -> str:
    """DeepSeek 限制每次 120 秒。单声道 16 kHz WAV 最大约 3.84 MB。"""
    key = settings.deepseek_asr_api_key
    if not key:
        return ""
    parts = []
    with httpx.Client(timeout=httpx.Timeout(18.0, connect=4.0),
                      trust_env=settings.llm_use_proxy) as client:
        for part in chunks(pcm, 119):
            response = client.post(
                DEEPSEEK_URL,
                headers={"Authorization": f"Bearer {key}"},
                files={"file": ("answer.wav", as_wav(part), "audio/wav")},
            )
            response.raise_for_status()
            text = response.json()["text"]
            if not isinstance(text, str) or not text.strip():
                # 不拼接半份结果。由调用方用整段原音频离线重试。
                return ""
            parts.append(text.strip())
    return " ".join(parts)
