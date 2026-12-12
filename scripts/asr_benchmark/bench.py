"""语音识别选型实测：同一批录音分别交给几家识别，比字错率、技术词识别率和耗时。

用法：python bench.py
- 录音在 audio/<id>.wav，标准文本在 samples.json。
- 百炼 qwen3-asr-flash：读环境变量 DASHSCOPE_API_KEY，国内服务直连不走代理。
- 本地 Whisper large-v3：用 D:/创业中台/公共资源/工具/Whisper 的环境，WHISPER_TOOL 可改路径。
结果写到 results/。
"""
import base64, json, os, re, subprocess, sys, time, wave
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
SAMPLES = json.loads((HERE / "samples.json").read_text(encoding="utf-8"))
WHISPER_TOOL = Path(os.environ.get("WHISPER_TOOL", "D:/创业中台/公共资源/工具/Whisper"))

CN_DIGITS = str.maketrans("零一二三四五六七八九", "0123456789")


def normalize(s: str) -> str:
    s = s.lower().translate(CN_DIGITS)
    return re.sub(r"[\s，。、；：？！,.;:?!“”\"'「」（）()\-—…]+", "", s)


def cer(ref: str, hyp: str) -> float:
    r, h = normalize(ref), normalize(hyp)
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hc in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return round(prev[-1] / max(len(r), 1), 4)


def terms(ref: str) -> list[str]:
    """标准文本里的英文技术词和数字，例如 HashMap、Vue、3、B+。"""
    return re.findall(r"[A-Za-z][A-Za-z0-9+]*|\d+", ref)


def term_hits(ref: str, hyp: str) -> tuple[int, int]:
    h = normalize(hyp)
    ts = terms(ref)
    return sum(1 for t in ts if normalize(t) in h), len(ts)


def duration(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def qwen(path: Path) -> tuple[str, float]:
    b64 = base64.b64encode(path.read_bytes()).decode()
    body = {"model": "qwen3-asr-flash", "stream": False,
            "messages": [{"role": "user", "content": [
                {"type": "input_audio", "input_audio": {"data": "data:audio/wav;base64," + b64}}]}]}
    t = time.monotonic()
    r = httpx.post("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions", json=body,
                   headers={"Authorization": "Bearer " + os.environ["DASHSCOPE_API_KEY"]},
                   timeout=60, trust_env=False)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"], round(time.monotonic() - t, 2)


def whisper(paths: list[Path]) -> dict:
    py = WHISPER_TOOL / ".venv" / "Scripts" / "python.exe"
    p = subprocess.run([str(py), "-I", str(HERE / "whisper_runner.py"), str(WHISPER_TOOL), *map(str, paths)],
                       capture_output=True, check=True)
    return json.loads(p.stdout.decode("utf-8"))


def main():
    paths = [HERE / "audio" / f"{s['id']}.wav" for s in SAMPLES]
    rows = []
    for s, p in zip(SAMPLES, paths):
        text, lat = qwen(p)
        rows.append({"provider": "qwen3-asr-flash", "id": s["id"], "text": text, "latency_sec": lat})
    w = whisper(paths)
    for s, item in zip(SAMPLES, w["items"]):
        rows.append({"provider": f"whisper-large-v3 ({w['device']})", "id": s["id"], "text": item["text"],
                     "latency_sec": item["latency_sec"]})
    ref = {s["id"]: s["text"] for s in SAMPLES}
    for r in rows:
        r["audio_sec"] = round(duration(HERE / "audio" / f"{r['id']}.wav"), 1)
        r["cer"] = cer(ref[r["id"]], r["text"])
        r["term_hit"], r["term_total"] = term_hits(ref[r["id"]], r["text"])
    out = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
           "whisper_load_sec": w["load_sec"], "rows": rows}
    (HERE / "results").mkdir(exist_ok=True)
    dst = HERE / "results" / f"bench_{datetime.now():%Y%m%d_%H%M}.json"
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写入", dst)
    for prov in dict.fromkeys(r["provider"] for r in rows):
        rs = [r for r in rows if r["provider"] == prov]
        print(prov, "平均字错率", round(sum(r["cer"] for r in rs) / len(rs), 4),
              "技术词", f"{sum(r['term_hit'] for r in rs)}/{sum(r['term_total'] for r in rs)}",
              "平均耗时", round(sum(r["latency_sec"] for r in rs) / len(rs), 2), "秒")
        for r in rs:
            print("  ", r["id"], r["cer"], f"{r['term_hit']}/{r['term_total']}", r["latency_sec"], r["text"])


if __name__ == "__main__":
    main()
