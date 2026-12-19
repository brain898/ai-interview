"""面试节奏的全部规则都在这一个文件里。想改「问几题、追问几次、什么时候升档」只改这里。

总原则：程序决定「做什么」，大模型只决定「怎么说」。
"""
from __future__ import annotations

# 模拟面试的环节顺序和每个环节问几道主问题（追问不算）
STAGES: list[tuple[str, str | None, int]] = [
    # (环节名, 对应题型, 主问题数)
    ("self_intro", None, 1),
    ("tech", "tech", 4),
    ("project", "project", 2),
    ("scene", "scene", 1),
    ("behavior", "behavior", 1),
    ("reverse_qa", None, 1),
]

# 一场面试每种题型至少要有几道题，开始面试前按它检查题量。由上面的 STAGES 算出来，不单独维护。
QUOTAS: dict[str, int] = {qtype: n for _, qtype, n in STAGES if qtype}

STAGE_NAMES = {
    "self_intro": "自我介绍",
    "tech": "技术问题",
    "project": "项目深挖",
    "scene": "场景题",
    "behavior": "行为题",
    "reverse_qa": "反问环节",
}

# 难度三档：每题追问上限、可选题目难度、面试官语气
TIERS = ["friendly", "probing", "pressure"]
TIER_RULES = {
    "friendly": {"max_follow_ups": 1, "difficulty": (1, 2)},
    "probing": {"max_follow_ups": 2, "difficulty": (2, 2)},
    "pressure": {"max_follow_ups": 3, "difficulty": (2, 3)},
}

# 升档：每答完这么多道主问题检查一次，这几题平均分达到门槛就升一档。只升不降。
UPGRADE_EVERY = 3
UPGRADE_THRESHOLD = 4.0

# 回答的平均分（1 到 5）低于这个值，视为基本没答上，不再追问，直接换题
GIVE_UP_SCORE = 1.5
GAVE_UP_MAX_SCORE = 2.0

# 单题分以主问题为主，各轮追问合计占 35%。
MAIN_QUESTION_WEIGHT = 0.65
FOLLOW_UP_WEIGHT = 0.35


def start_tier(history_count: int, pressure: bool) -> str:
    """起始档位：第一次练友好档，练过 1 到 2 次追问档，3 次以上或打开压力面开关直接压力档。"""
    if pressure or history_count >= 3:
        return "pressure"
    if history_count >= 1:
        return "probing"
    return "friendly"


def next_tier(tier: str) -> str:
    i = TIERS.index(tier)
    return TIERS[min(i + 1, len(TIERS) - 1)]


def follow_up_limit(tier: str, core: bool) -> int:
    return TIER_RULES[tier]["max_follow_ups"] + (1 if core else 0)
