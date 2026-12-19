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


def chunks(pcm: bytes, seconds: int, *, search_seconds: int = 4):
    """每段不超过上限，优先在尾部低音量处切分，不重叠、不丢采样。"""
    if seconds < 2 or search_seconds < 1:
        raise ValueError("分段上限至少两秒，搜索窗口至少一秒")
    samples = np.frombuffer(pcm, dtype="<i2")
    frame = RATE // 50
    start, limit = 0, RATE * seconds
    while len(samples) - start > limit:
        end = start + limit
        lo = end - min(search_seconds, seconds - 1) * RATE
        window = samples[lo:end].astype(np.float32).reshape(-1, frame)
        energy = np.mean(window * window, axis=1)
        # 用连续 180 毫秒的能量选停顿，避免把单帧低谷当作断句处。
        # 刚超过分段上限时，给尾段至少留一秒，避免单独识别几毫秒的碎片。
        width = 9
        pauses = np.convolve(energy, np.ones(width), mode="valid")
        first = lo + width * frame // 2
        count = max(1, (len(samples) - RATE - first) // frame + 1)
        pauses = pauses[:count]
        # 一段连续静音的中间最适合切分，给前后两句各留一点余量。
        left = right = int(pauses.argmin())
        while right + 1 < len(pauses) and pauses[right + 1] == pauses[left]:
            right += 1
        split = first + (left + right) // 2 * frame
        yield pcm[start * 2:split * 2]
        start = split
    yield pcm[start * 2:]


def paraformer(pcm: bytes) -> str:
    pieces = []
    # 本地模型长段混说时容易漏句。在第 3 至 10 秒内找停顿，短录音直接识别。
    for part in chunks(pcm, 10, search_seconds=7):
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
