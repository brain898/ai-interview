"""用 Windows 自带的离线语音合成（Microsoft Huihui）生成测试录音，再用 ffmpeg 转成 16kHz 单声道 wav。

合成音和真人录音差别很大：没有口音和环境噪声，但英文单词读得生硬。测出来的结果只能用来比较几家接口，
不能当真实准确率。真人录音放进 audio/ 同名（s1.wav 等）覆盖后重跑 bench.py 即可。
"""
import json, os, subprocess
import win32com.client

HERE = os.path.dirname(os.path.abspath(__file__))

voice = win32com.client.Dispatch("SAPI.SpVoice")
for v in voice.GetVoices():
    if "Huihui" in v.GetDescription():
        voice.Voice = v
for s in json.load(open(os.path.join(HERE, "samples.json"), encoding="utf-8")):
    raw = os.path.join(HERE, "audio", s["id"] + "_raw.wav")
    wav = os.path.join(HERE, "audio", s["id"] + ".wav")
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Open(raw, 3)
    voice.AudioOutputStream = stream
    voice.Speak(s["text"])
    stream.Close()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-ar", "16000", "-ac", "1", wav], check=True)
    os.remove(raw)
    print(s["id"], "ok")
