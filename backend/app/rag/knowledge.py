"""按岗位和考点精确读取知识库，供题目评分和题卡选题复用。"""
from __future__ import annotations

from pathlib import Path

from ..schemas import Chunk
from . import KNOWLEDGE_DIR, _position_ids, _sections

TOPIC_SECTIONS = ("核心讲解", "常见误区", "优秀回答范例", "打分要点")


def read_topic(position: str, topic: str, root: Path = KNOWLEDGE_DIR) -> dict[str, Chunk]:
    """按岗位和二级标题等值读取，不使用学生回答参与匹配。"""
    if not topic or position not in _position_ids():
        return {}
    matches: dict[str, Chunk] = {}
    matched_source: str | None = None
    for path in sorted((root / position).glob("*.md")):
        for name, section, body in _sections(path.read_text(encoding="utf-8")):
            if name != topic:
                continue
            source = f"knowledge_base/knowledge/{position}/{path.name}"
            if (matched_source is not None and source != matched_source) or section in matches:
                raise ValueError(f"考点正文或小节重复：{position}/{topic}/{section}")
            matched_source = source
            matches[section] = Chunk(chunk_id=f"{position}/{path.name}#{topic}#{section}",
                                     position=position, topic=topic, section=section,
                                     text=body, score=1.0, source=source)
    return matches
