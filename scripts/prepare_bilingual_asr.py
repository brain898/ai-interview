"""首次使用前运行。下载固定版本，校验 SHA256 后再启用，已有缓存可离线复用。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

MODEL = "csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09"
REVISION = "63ddc3cd0f2810b68289a7b3876e62ef5d53d6df"
FILES = {
    "tokens.txt": "4b2d964e18b9cf139b473003b6698fb2ed9a2a5ec55b93daa677b28f578897aa",
    "model.int8.onnx": "3ef6c19369b912f7caf3cef8e545c5ccd1a33d9d7ec792a46668dc41c4b229ec",
}


def digest(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def prepare(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = dest / name
        if target.is_file() and digest(target) == expected:
            continue
        url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
        print(f"正在下载 {name}")
        tmp = None
        try:
            with urlopen(url, timeout=90) as r:
                with NamedTemporaryFile(dir=dest, delete=False) as out:
                    tmp = Path(out.name)
                    for block in iter(lambda: r.read(1024 * 1024), b""):
                        out.write(block)
            if digest(tmp) != expected:
                raise RuntimeError(f"{name} 校验失败，原文件未变更")
            os.replace(tmp, target)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    print(f"双语模型校验完成，目录为 {dest}")


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.config import settings

    prepare(Path(settings.paraformer_dir))
