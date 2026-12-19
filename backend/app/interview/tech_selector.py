"""技术考察选题策略（4 道主问题）。

配额分配：
- 第 1、2 题：优先从本场实际讨论（自我介绍 + 项目深挖）及已确认简历中挑选岗位相关技术考点，优先衔接刚讲过的项目；
- 第 3 题：岗位核心基础考点（core=True）；
- 第 4 题：同一用户同一岗位的历史薄弱考点（首次面试或候选不足时从剩余岗位考点补齐）。

约束：
- 严格限定在当前岗位题库内，不跨岗位取题、不虚构经历；
- 按题目 ID 和已深考考点去重；
- 返回题目、来源类别和简短选择理由，供状态记录与答辩核查。
"""
from __future__ import annotations

import random
import re

from ..schemas import ProjectState, Question, ResumeProfile
from .question_bank import QuestionBank

# 各岗位考点关键词映射（只用于把候选人经历映射到本岗位已有考点，不跨岗位）
TOPIC_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "java_backend": {
        "Redis": ("redis", "缓存", "击穿", "穿透", "雪崩", "分布式锁", "过期", "热key", "淘汰"),
        "MySQL": ("mysql", "sql", "索引", "b+树", "慢查询", "explain", "聚簇", "数据库", "订单", "库存"),
        "事务与 MVCC": ("事务", "mvcc", "隔离级别", "幻读", "锁", "回滚", "超卖", "一致性", "acid"),
        "并发": ("并发", "线程", "线程池", "synchronized", "reentrantlock", "volatile", "cas", "juc", "死锁", "重试", "超时", "异步"),
        "系统设计": ("系统设计", "秒杀", "超卖", "限流", "降级", "熔断", "重试", "超时", "幂等", "高并发", "外部调用", "模型调用", "消息队列", "异步"),
        "Spring IoC": ("spring boot", "spring", "ioc", "bean", "依赖注入", "自动装配"),
        "Spring AOP": ("aop", "代理", "切面", "事务注解", "@transactional", "拦截"),
        "JVM": ("jvm", "gc", "垃圾回收", "内存", "oom", "类加载", "堆", "栈"),
        "集合框架": ("hashmap", "concurrenthashmap", "arraylist", "集合", "红黑树"),
        "Java 基础": ("equals", "hashcode", "string", "反射", "泛型", "异常", "java"),
    },
    "web_frontend": {
        "Promise 与 async": ("promise", "async", "await", "异步", "请求", "超时", "重试", "过期", "竞态", "abortcontroller", "axios", "fetch"),
        "Vue 组件通信": ("组件通信", "props", "emit", "provide", "inject", "pinia", "vuex", "状态管理", "弹窗", "父子组件", "插槽", "vue"),
        "Vue 响应式": ("vue 3", "vue3", "vue", "响应式", "ref", "reactive", "computed", "watch", "proxy", "双向绑定"),
        "性能优化": ("性能优化", "卡顿", "虚拟列表", "防抖", "节流", "懒加载", "搜索", "列表", "加载", "首屏"),
        "HTTP 缓存": ("http", "缓存", "etag", "cache-control", "协商缓存", "强缓存", "静态资源", "vite"),
        "JavaScript 事件循环": ("事件循环", "event loop", "微任务", "宏任务", "settimeout", "javascript", "js"),
        "原型链与闭包": ("闭包", "原型", "原型链", "this", "作用域", "防抖", "节流"),
        "浏览器渲染": ("渲染", "重排", "回流", "重绘", "dom", "帧率", "动画", "浏览器"),
        "跨域": ("跨域", "cors", "代理", "预检", "options", "接口"),
        "CSS": ("css", "flex", "grid", "布局", "bfc", "居中", "响应式布局", "移动端"),
    },
}


def _position_tech_topics(bank: QuestionBank, position: str) -> set[str]:
    return {q.topic for q in bank.questions if q.position == position and q.type == "tech"}


def _rank_topics_for_text(text: str, position: str, valid_topics: set[str]) -> list[str]:
    if not text or not valid_topics:
        return []
    low = text.casefold()
    aliases = TOPIC_ALIASES.get(position, {})
    scored: list[tuple[int, str]] = []
    for topic in sorted(valid_topics):
        score = 0
        if topic.casefold() in low:
            score += 4
        for kw in aliases.get(topic, ()):
            if kw.isascii():
                if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", low):
                    score += 3 if len(kw) >= 3 else 2
            elif kw in low:
                score += 2
        if score > 0:
            scored.append((score, topic))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [topic for _, topic in scored]


def _pick_from_pool(pool: list[Question], difficulty: tuple[int, int], rng: random.Random,
                    *, prefer_core: bool = False) -> Question | None:
    if not pool:
        return None
    in_range = [q for q in pool if difficulty[0] <= q.difficulty <= difficulty[1]]
    base = in_range or pool
    if prefer_core:
        core_only = [q for q in base if q.core]
        if core_only:
            base = core_only
    return rng.choice(base)


def _match_project_and_resume_topics(bank: QuestionBank, position: str,
                                     project_state: ProjectState | None,
                                     resume: ResumeProfile | None,
                                     intro_text: str) -> tuple[list[str], list[str]]:
    valid = _position_tech_topics(bank, position)
    project_parts: list[str] = [intro_text or ""]
    if project_state:
        project_parts.append(project_state.selected_project)
        project_parts.extend(project_state.tech_mentioned)
        project_parts.extend([
            project_state.facts.goal,
            project_state.facts.contribution,
            project_state.facts.architecture,
            project_state.facts.challenge,
            project_state.facts.result,
        ])
    project_topics = _rank_topics_for_text(" ".join(p for p in project_parts if p), position, valid)

    resume_parts: list[str] = []
    if resume:
        for p in resume.projects:
            resume_parts.extend([p.name, p.role, p.summary, *p.tech_stack, *p.challenges])
        resume_parts.extend(sk.name for sk in resume.skills)
        resume_parts.extend(resume.internships)
    resume_topics = [t for t in _rank_topics_for_text(" ".join(p for p in resume_parts if p), position, valid)
                     if t not in project_topics]
    return project_topics, resume_topics


def pick_tech_question(
    *,
    bank: QuestionBank,
    position: str,
    slot_index: int,
    difficulty: tuple[int, int],
    exclude_ids: set[str],
    used_topics: set[str],
    project_state: ProjectState | None,
    resume: ResumeProfile | None,
    intro_text: str,
    weak_topics: list[str],
    rng: random.Random,
) -> tuple[Question | None, str, str]:
    """按 4 道技术题槽位规则选题，返回 (Question, selection_source, selection_reason)。"""
    all_tech = [q for q in bank.questions if q.position == position and q.type == "tech" and q.id not in exclude_ids]
    if not all_tech:
        return None, "", ""

    fresh_topic_pool = [q for q in all_tech if q.topic not in used_topics]
    project_topics, resume_topics = _match_project_and_resume_topics(
        bank, position, project_state, resume, intro_text
    )

    def _pick_by_topics(topics: list[str], allow_revisit: bool = False) -> Question | None:
        for topic in topics:
            if not allow_revisit and topic in used_topics:
                continue
            cand = [q for q in all_tech if q.topic == topic]
            chosen = _pick_from_pool(cand, difficulty, rng)
            if chosen is not None:
                return chosen
        return None

    # 第 1、2 题：优先本场项目讨论相关技术，其次已确认简历相关技术
    if slot_index in (0, 1):
        chosen = _pick_by_topics(project_topics, allow_revisit=False)
        if chosen is not None:
            return chosen, "project_experience", f"衔接项目讨论中涉及的「{chosen.topic}」"
        chosen = _pick_by_topics(resume_topics, allow_revisit=False)
        if chosen is not None:
            return chosen, "resume_experience", f"结合简历中提到的「{chosen.topic}」"
        # 若经历中只涉及一个技术考点但第 2 题仍希望衔接项目，换一道同考点不同角度题（若有足够候选）
        if slot_index == 1 and project_topics:
            chosen = _pick_by_topics(project_topics[:1], allow_revisit=True)
            if chosen is not None:
                return chosen, "project_experience", f"换角度深挖项目涉及的「{chosen.topic}」"

    # 第 3 题：岗位核心基础考点（优先未考过的核心题）
    if slot_index == 2:
        core_fresh = [q for q in fresh_topic_pool if q.core]
        chosen = _pick_from_pool(core_fresh, difficulty, rng)
        if chosen is not None:
            return chosen, "position_core", f"岗位核心基础考点「{chosen.topic}」"
        core_any = [q for q in all_tech if q.core]
        chosen = _pick_from_pool(core_any, difficulty, rng)
        if chosen is not None:
            return chosen, "position_core", f"岗位核心基础考点「{chosen.topic}」"

    # 第 4 题：优先同用户同岗位的历史薄弱考点
    if slot_index == 3 and weak_topics:
        valid_weak = [t for t in weak_topics if any(q.topic == t for q in all_tech)]
        chosen = _pick_by_topics(valid_weak, allow_revisit=False)
        if chosen is not None:
            return chosen, "weak_topic", f"针对历史薄弱考点「{chosen.topic}」"
        chosen = _pick_by_topics(valid_weak, allow_revisit=True)
        if chosen is not None:
            return chosen, "weak_topic", f"换角度复查历史薄弱考点「{chosen.topic}」"

    # 兜底：从剩余未考过的岗位考点补齐；若全部考点都已考过，则从剩余题目补齐
    chosen = _pick_from_pool(fresh_topic_pool, difficulty, rng, prefer_core=(slot_index == 2))
    if chosen is not None:
        return chosen, "position_fallback", f"补齐岗位技术考点「{chosen.topic}」"
    chosen = _pick_from_pool(all_tech, difficulty, rng)
    if chosen is not None:
        return chosen, "position_fallback", f"补齐岗位技术考点「{chosen.topic}」"
    return None, "", ""
