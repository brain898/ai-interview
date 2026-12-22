"""面试节奏的全部规则都在这一个文件里。想改「环节顺序、问几题、追问上限、时间预算、难度调节」只改这里。

总原则：程序决定「做什么」，大模型只决定「怎么说」。
"""
from __future__ import annotations

# 模拟面试的固定环节顺序和每个环节的主问题配额（追问不算）
# 选岗位与准备简历 -> 自我介绍 -> 项目深挖 -> 场景延伸 -> 行为考察 -> 技术考察 -> 候选人反问 -> 报告
STAGES: list[tuple[str, str | None, int]] = [
    # (环节名, 对应题型, 主问题数)
    ("self_intro", None, 1),
    ("project", "project", 1),
    ("scene", "scene", 1),
    ("behavior", "behavior", 1),
    ("tech", "tech", 4),
    ("reverse_qa", None, 1),
]

# 旧版快照的环节顺序，仅用于恢复历史未完成会话，不用于新会话。
LEGACY_STAGES: list[tuple[str, str | None, int]] = [
    ("self_intro", None, 1),
    ("tech", "tech", 4),
    ("project", "project", 2),
    ("scene", "scene", 1),
    ("behavior", "behavior", 1),
    ("reverse_qa", None, 1),
]

SCHEMA_VERSION = 2

# 一场面试每种题型至少要有几道题，开始面试前按它检查题量。由上面的 STAGES 算出来，不单独维护。
QUOTAS: dict[str, int] = {qtype: n for _, qtype, n in STAGES if qtype}

STAGE_NAMES = {
    "self_intro": "自我介绍",
    "project": "项目深挖",
    "scene": "场景延伸",
    "behavior": "行为考察",
    "tech": "技术考察",
    "reverse_qa": "候选人反问",
}

# 建议时间预算（秒），仅用于节奏控制，不强制等满、不在录音或输入中途切题。
STAGE_TIME_BUDGET_SEC: dict[str, tuple[int, int]] = {
    "self_intro": (60, 120),    # 1-2 分钟
    "project": (480, 600),      # 8-10 分钟
    "scene": (180, 300),        # 3-5 分钟
    "behavior": (120, 180),     # 2-3 分钟
    "tech": (360, 480),         # 6-8 分钟
    "reverse_qa": (60, 120),    # 1-2 分钟
}

# 项目深挖动态追问的集中配置阈值
PROJECT_MAX_QUESTIONS = 6          # 默认最多 6 次有效项目提问（含主问和追问）
PROJECT_TIME_BUDGET_SEC = 600.0    # 项目深挖总预算约 10 分钟
PROJECT_NO_NEW_INFO_LIMIT = 2      # 连续无新增有效信息达到此次数即转场
PROJECT_MIN_SUFFICIENT_SLOTS = 4   # 五个槽位中至少覆盖 4 个且无紧急缺口视为充分
PROJECT_MIN_TURNS_BEFORE_SUFFICIENT = 2  # 至少有效聊 2 轮后再按充分条件提前收束


def project_key_points(position: str, source: str) -> list[str]:
    """首答、恢复、报告和重答使用同一套项目考点。"""
    if source != "project_hypothetical":
        return ["项目目标与场景", "个人具体贡献", "核心方案与取舍", "困难定位与解决", "结果与验证方式"]
    if position == "web_frontend":
        return ["组件拆分（搜索、筛选、列表）", "状态归属（父组件、子组件）",
                "请求状态（加载、失败、空结果）", "过期响应处理（取消、序号）"]
    return ["表结构（订单表、库存表、商品编号）", "防重复下单（请求号、唯一索引、幂等）",
            "防超卖（库存、条件更新、影响行数）", "保证一致性（事务、回滚）"]

# 面试风格（用户主动选择，全程不因历史次数或答得好而自动切换成压力面）
STYLES = ("practice", "standard", "pressure")
STYLE_LABELS = {
    "practice": "练习面试",
    "standard": "标准面试",
    "pressure": "压力面试",
}
STYLE_RULES = {
    "practice": {"max_follow_ups": 1, "allow_hint": True, "tier": "friendly"},
    "standard": {"max_follow_ups": 2, "allow_hint": False, "tier": "probing"},
    "pressure": {"max_follow_ups": 3, "allow_hint": False, "tier": "pressure"},
}

# 题目难度档位（独立于面试风格，可根据答题表现从 1 升到 3，不改变面试风格）
DIFFICULTY_LEVELS = (1, 2, 3)
DIFFICULTY_RANGES: dict[int, tuple[int, int]] = {
    1: (1, 2),
    2: (2, 2),
    3: (2, 3),
}

# 兼容旧代码的 TIERS / TIER_RULES 映射
TIERS = ["friendly", "probing", "pressure"]
TIER_RULES = {
    "friendly": {"max_follow_ups": 1, "difficulty": (1, 2)},
    "probing": {"max_follow_ups": 2, "difficulty": (2, 2)},
    "pressure": {"max_follow_ups": 3, "difficulty": (2, 3)},
}

# 难度升档：每答完这么多道主问题检查一次，这几题平均分达到门槛就升高题目难度。只升不降，且不改变风格。
UPGRADE_EVERY = 3
UPGRADE_THRESHOLD = 4.0

# 回答的平均分（1 到 5）低于这个值，视为基本没答上，不再追问，直接换题
GIVE_UP_SCORE = 1.5
GAVE_UP_MAX_SCORE = 2.0

# 单题分以主问题为主，各轮追问合计占 35%。
MAIN_QUESTION_WEIGHT = 0.65
FOLLOW_UP_WEIGHT = 0.35


def group_score(scores: list[float], *, includes_main: bool = True) -> float:
    """题组统一加权。仅有相关追问时，按这些追问的均值展示技能表现。"""
    if not scores:
        return 0.0
    if len(scores) == 1 or not includes_main:
        return sum(scores) / len(scores)
    main, *follow_ups = scores
    return MAIN_QUESTION_WEIGHT * main + FOLLOW_UP_WEIGHT * (sum(follow_ups) / len(follow_ups))


def resolve_style(style: str | None = None, pressure: bool | None = None) -> str:
    """解析用户选择的面试风格。

    优先级：显式传入合法 style > 旧参数 pressure=True > 默认 standard。
    """
    if style in STYLES:
        return style
    if pressure is True:
        return "pressure"
    return "standard"


def style_to_tier(style: str) -> str:
    """将用户风格映射为兼容旧字段的 tier，确保标准模式不会变成 pressure。"""
    return STYLE_RULES.get(style, STYLE_RULES["standard"])["tier"]


def start_difficulty(history_count: int, style: str) -> int:
    """起始题目难度（1 基础、2 常规、3 深入），与面试风格解耦。"""
    if style == "pressure":
        return 3 if history_count >= 2 else 2
    if style == "practice":
        return 1 if history_count < 2 else 2
    if history_count >= 3:
        return 3
    if history_count >= 1:
        return 2
    return 1


def next_difficulty(level: int) -> int:
    return min(3, max(1, level) + 1)


def difficulty_range(level: int) -> tuple[int, int]:
    return DIFFICULTY_RANGES.get(max(1, min(3, level)), (2, 2))


def start_tier(history_count: int, pressure: bool, style: str | None = None) -> str:
    """兼容旧调用：返回与所选风格一致的 tier，不再因历史次数自动切到压力面。"""
    resolved = resolve_style(style=style, pressure=pressure)
    return style_to_tier(resolved)


def next_tier(tier: str) -> str:
    i = TIERS.index(tier)
    return TIERS[min(i + 1, len(TIERS) - 1)]


def follow_up_limit(style_or_tier: str, core: bool) -> int:
    if style_or_tier in STYLE_RULES:
        base = STYLE_RULES[style_or_tier]["max_follow_ups"]
    else:
        base = TIER_RULES[style_or_tier]["max_follow_ups"]
    return base + (1 if core else 0)
