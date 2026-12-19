"""按解码后的样本数限制时长，兼容浏览器没有写入时长的 WebM。"""
from __future__ import annotations

import wave
from io import BytesIO
from pathlib import Path

RATE = 16000
MAX_SECONDS = 180
MAX_BYTES = 10 * 1024 * 1024


class AudioError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def normalize(audio: bytes, filename: str) -> tuple[bytes, float]:
    if len(audio) > MAX_BYTES:
        raise AudioError(413, "录音超过 10 MB，请重新录音")
    if not audio:
        raise AudioError(400, "录音为空，请重新录音")

    suffix = Path(filename).suffix.lower()
    if suffix not in (".webm", ".wav", ".mp3"):
        raise AudioError(415, "仅支持 WebM、WAV 和 MP3 录音")
    if suffix == ".webm" and b"webm" not in audio[:128]:
        raise AudioError(415, "WebM 录音格式不正确，请重新录音")

    # 旧环境未装解码依赖时仍允许启动后端和文字面试。
    try:
        import av
    except ImportError as exc:
        raise AudioError(502, "缺少音频解码器，请改用文字输入") from exc

    pcm = bytearray()

    def append(frame: av.AudioFrame) -> None:
        if len(pcm) + frame.samples * 2 > MAX_SECONDS * RATE * 2:
            raise AudioError(413, "录音超过 3 分钟，请重新录音")
        # 单声道 16 位，忽略底层缓冲区末尾的对齐字节。
        pcm.extend(memoryview(frame.planes[0])[:frame.samples * 2])

    try:
        with av.open(BytesIO(audio), format=suffix[1:]) as container:
            if len(container.streams) != 1 or not container.streams.audio:
                raise AudioError(415, "请上传单条音频轨道的录音")
            converter = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            for original in container.decode(audio=0):
                for frame in converter.resample(original):
                    append(frame)
            for frame in converter.resample(None):
                append(frame)
    except AudioError:
        raise
    except (av.error.FFmpegError, ValueError, OverflowError) as exc:
        raise AudioError(415, "无法读取录音，请重新录音") from exc

    if not pcm or not any(pcm):
        raise AudioError(400, "没有检测到声音，请重新录音")
    # 快速连点可能只留下几十毫秒的非静音尾包，避免送去云端或本地推理。
    if len(pcm) < RATE * 2 // 10:
        raise AudioError(400, "录音太短，请说完后再点完成录音")
    return bytes(pcm), len(pcm) / (RATE * 2)


def as_wav(pcm: bytes) -> bytes:
    buf = BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", ""))
        wav.writeframes(pcm)
    return buf.getvalue()
