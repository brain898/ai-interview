"""从岗位 Markdown 正文检索可回查的小节。"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterator

from ..config import KNOWLEDGE_BASE_DIR, POSITIONS_FILE
from ..schemas import Chunk

KNOWLEDGE_DIR = KNOWLEDGE_BASE_DIR / "knowledge"
_BLOCK_LINE = re.compile(
    r"^ {0,3}(?:(?P<level>#{1,3})(?:[ \t]+(?P<title>.*))?"
    r"|(?P<fence>`{3,}|~{3,})(?P<tail>.*))[ \t]*$",
    re.MULTILINE,
)
_WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u4dbf\u4e00-\u9fff]+")


def _headings(markdown: str) -> Iterator[re.Match[str]]:
    fence = ""
    for match in _BLOCK_LINE.finditer(markdown):
        marker = match["fence"]
        if marker:
            if not fence:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not match["tail"].strip():
                fence = ""
        elif not fence:
            yield match


def _sections(markdown: str) -> Iterator[tuple[str, str, str]]:
    headings = list(_headings(markdown))
    topic = ""
    for index, heading in enumerate(headings):
        level = len(heading["level"])
        title = re.sub(r"[ \t]+#+[ \t]*$", "", heading["title"] or "").strip()
        if level < 3:
            topic = title if level == 2 else ""
        elif topic and title:
            end = headings[index + 1].start() if index + 1 < len(headings) else len(markdown)
            text = markdown[heading.end():end].strip()
            if text:
                yield topic, title, text


def _terms(text: str) -> Iterator[str]:
    # 引用标题保留，链接地址不参与检索。
    text = re.sub(r"\]\([^)\n]*\)", "]", text)
    for word in _WORDS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if word.isascii():
            yield word
        else:
            for index in range(len(word) - 1):
                yield word[index:index + 2]


def _position_ids() -> set[str]:
    positions = json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))
    if not isinstance(positions, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str)
        for item in positions
    ):
        raise ValueError("岗位清单格式错误")
    return {item["id"] for item in positions}


def search(query: str, position: str, top_k: int = 5) -> list[Chunk]:
    """检索单个岗位的小节。语料读取错误交给调用方处理。"""
    terms = set(_terms(query))
    if not terms or top_k <= 0:
        return []

    if position not in _position_ids():
        return []

    results = []
    for path in sorted((KNOWLEDGE_DIR / position).iterdir(), key=lambda file: file.name):
        if path.suffix != ".md":
            continue
        relative_path = path.relative_to(KNOWLEDGE_DIR).as_posix()
        for topic, section, text in _sections(path.read_text(encoding="utf-8")):
            counts = Counter(_terms(f"{topic} {section}\n{text}"))
            hits = sum(counts[term] for term in terms)
            if hits:
                results.append(Chunk(
                    chunk_id=f"{relative_path}#{topic}#{section}",
                    position=position,
                    topic=topic,
                    section=section,
                    text=text,
                    score=hits / (hits + len(terms)),
                    source=f"knowledge_base/knowledge/{relative_path}",
                ))

    # 排序稳定。同分时保留按文件名及正文小节出现顺序得到的次序。
    results.sort(key=lambda chunk: chunk.score, reverse=True)
    return results[:top_k]
