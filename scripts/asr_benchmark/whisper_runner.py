"""在 Whisper 工具自己的虚拟环境里运行：加载一次模型，逐个识别，输出 JSON 到标准输出。
用法：<Whisper 工具>/.venv/Scripts/python.exe -I whisper_runner.py <Whisper 工具目录> a.wav b.wav ..."""
import json, sys, time
from pathlib import Path

tool = Path(sys.argv[1])
sys.path.insert(0, str(tool))
import transcribe as T  # 复用工具里的 GPU DLL 配置和音频解码
from faster_whisper import WhisperModel
import ctranslate2

device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
t0 = time.monotonic()
model = WhisperModel(str(T.MODEL_DIR), device=device, compute_type="float16" if device == "cuda" else "int8")
load_sec = time.monotonic() - t0
out = {"device": device, "load_sec": round(load_sec, 2), "items": []}
for f in sys.argv[2:]:
    t = time.monotonic()
    segs, _ = model.transcribe(T.load_audio(f), language="zh", beam_size=5, vad_filter=True,
                               initial_prompt=T.ZH_PROMPT, condition_on_previous_text=False)
    text = "".join(s.text.strip() for s in segs)
    out["items"].append({"file": f, "text": text, "latency_sec": round(time.monotonic() - t, 2)})
sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
