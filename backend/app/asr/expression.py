"""逐轮表达统计。只做词频与语速计算，评分留给评估模块。"""
from __future__ import annotations

import math

from ..schemas import ExpressionStats

WORDS = {
    "fillers": ("然后", "就是", "嗯", "啊", "那个", "呃"),
    "hedges": ("可能", "大概", "应该", "好像", "基本上"),
    "self_weakening": ("我觉得", "我不太清楚", "我不是很确定"),
    "buzzwords": ("赋能", "闭环", "抓手", "沉淀", "对齐", "链路"),
}


def analyze_expression(text: str, duration_sec: float | None = None) -> ExpressionStats:
    # 与接口样例一致，保留句内空格和标点。文字输入的估计语速不能用于扣分。
    text = text.strip()
    size = len(text)
    estimated = duration_sec is None or not math.isfinite(duration_sec) or duration_sec <= 0
    seconds = size / 3 if estimated else duration_sec
    counts = {
        group: {word: text.count(word) for word in words if word in text}
        for group, words in WORDS.items()
    }
    return ExpressionStats(
        char_count=size, duration_sec=round(seconds, 3), duration_estimated=estimated,
        speed_cpm=round(size * 60 / seconds) if seconds else 0, **counts,
    )
