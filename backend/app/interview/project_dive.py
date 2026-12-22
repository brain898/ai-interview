"""项目深挖连续对话状态机与场景/行为题个性化适配。

设计原则：
- 程序控制选项目、缺口优先级、转场条件、轮次/时间上限和兜底。
- 严格基于候选人已说内容和已确认简历，不编造未提及的技术栈、数字或团队冲突。
- 场景题与行为题保留题库原题的 id、topic 和 key_points，确保评分标准一致。
"""
from __future__ import annotations

import logging
import random
import re
from typing import Iterable

from ..schemas import ProjectFacts, ProjectState, Question, ResumeProfile, ResumeProject
from . import rules
from .projects import extract_project_hooks
from .question_bank import QuestionBank
from .resume import KNOWN_SKILLS

log = logging.getLogger(__name__)

# 检测模糊量化宣称（缺少基线或测量方式）
_VAGUE_METRIC_RE = re.compile(
    r"(?:提升|提高|优化|降低|减少|加快|缩短|增长|翻倍|翻了)\s*(?:了)?\s*(?:近|约|大概|差不多)?\s*"
    r"(?:\d+(?:\.\d+)?\s*[%％倍]|\d+%|一倍|两倍|一半|很多|明显)"
)
_METRIC_METHOD_SIGNALS = (
    "压测", "jmeter", "wrk", "ab", "benchmark", "基线", "从", "降到", "提到", "对比",
    "监控", "日志", "p99", "p95", "毫秒", "ms", "qps", "tps", "flame", "profiler", "lighthouse",
)
_COLLECTIVE_RE = re.compile(r"(?:我们(?:一起|共同|团队|小组)?(?:做了|实现|完成|开发|搭建|设计|负责)|团队(?:一起|共同)?(?:做了|实现|完成))")
_PERSONAL_SIGNALS = ("我负责", "我独立", "我主要负责", "我设计了", "我实现了", "我写了", "我自己", "本人负责", "我承担")
_SOLO_SIGNALS = ("独立完成", "独立开发", "一个人做", "个人项目", "个人练习", "自己做", "课程作业", "大作业")
_TEAM_SIGNALS = ("队友", "团队", "小组", "成员", "分工", "联调", "协作", "合作", "组长", "组员", "产品经理", "前端同学", "后端同学")
_SKIP_SIGNALS = ("跳过", "换个话题", "换下一题", "不想聊这个", "先跳过", "直接下一个", "不用聊项目", "略过")
_DENIAL = re.compile(
    r"(?:我|目前|暂时|现在|确实|也|都|还|暂|并|从来|一直|完全|真|真的|一个)*"
    r"(?:没(?:有)?(?:做|写|参加|参与|接触|尝试)?过?|暂无|无)(?:的|啊|呢|吧|了)?"
)
_NO_PROJECT = re.compile(
    r"(?:没(?:有)?|暂无|从未|未曾)(?:做过?|写过?|参加过?|参与过?|接触过?)?"
    r"(?:任何|什么|相关|实际|完整|正式|独立|类似|这类|这样的|的)*"
    r"(?:项目|课设|课程|大?作业|个人练习|实践|实战|经历|经验)"
)
_PROJECT_ACTION = re.compile(r"(?:做过|做了|写过|写了|实现了|开发了|负责|参与了|搭建了|独立完成)")


def _affirmed_work(text: str) -> str:
    """把「没有实习，但做过商城」分开判断，避免否定句本身被抽成项目名。"""
    parts = re.split(r"[，,。！？!?；;\n]|但是?|不过|然而|只是|可我", text)
    return "，".join(part.strip() for part in parts if part.strip() and not re.search(
        r"(?:没(?:有)?|未曾|从未|不曾)(?:实际|真正|独立)?(?:做|写|负责|参与|开发|实现|搭建|接触)", part
    ))


def is_no_experience_answer(text: str) -> bool:
    """判断候选人是否明确声明暂无项目、课程作业或个人练习经历。"""
    # 仅在询问课程实践、尚未选定项目时调用。否定实习不等于否定项目。
    cleaned = re.sub(r"\s+", "", text or "").strip("，,。.!！?？~～")
    work = _affirmed_work(cleaned)
    if _PROJECT_ACTION.search(work) or extract_project_hooks(work, []):
        return False
    clauses = [part for part in re.split(r"[，,。；;]", cleaned) if part]
    return bool((clauses and all(_DENIAL.fullmatch(part) for part in clauses)) or _NO_PROJECT.search(cleaned)
                or cleaned.endswith(("都没有", "都没做过", "只刷过题", "都是看书")))


def has_substantive_project_detail(text: str) -> bool:
    """判断回答是否已包含职责、方案、难点或结果等实质项目内容（而非单纯选项目或报项目名）。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    snippets = _extract_slot_snippets(cleaned)
    if any(k in snippets for k in ("contribution", "architecture", "challenge", "result")):
        return True
    if extract_mentioned_tech(cleaned):
        return True
    return False
_NEGATION_TECH_RE = re.compile(r"(?:没有用|没用|不用|没上|没用到|其实没用|后来没用|改成了|换成了)\s*([A-Za-z0-9\u4e00-\u9fff.+#]{2,16})")

# 槽位提取规则信号
_GOAL_SIGNALS = ("目标是", "为了解决", "用于", "面向", "做的是", "用来", "背景是", "主要功能", "核心功能", "提供")
_ARCH_SIGNALS = ("架构", "方案", "选型", "为什么选", "对比", "权衡", "取舍", "设计", "采用", "底层", "通过", "利用", "机制", "缓存", "事务", "锁", "重试", "队列", "组件", "状态管理", "异步")
_CHALLENGE_SIGNALS = ("难点", "困难", "问题", "坑", "踩坑", "报错", "异常", "超卖", "超时", "并发", "死锁", "卡顿", "竞态", "过期", "一致", "排查", "定位", "解决", "修复", "重试", "慢查询")
_RESULT_SIGNALS = ("结果", "效果", "上线", "部署", "验证", "测试", "压测", "提升", "降低", "耗时", "响应", "qps", "吞吐", "通过", "稳定运行", "复用", "复盘", "覆盖率")


def extract_mentioned_tech(text: str) -> list[str]:
    """从自然语言或简历中提取明确出现的技术词（保持出现顺序）。"""
    found: list[str] = []
    if not text:
        return found
    for skill in KNOWN_SKILLS:
        pat = r"(?<![A-Za-z0-9])" + re.escape(skill) + r"(?![A-Za-z0-9])" if skill.isascii() else re.escape(skill)
        if re.search(pat, text, re.IGNORECASE):
            if skill not in found:
                found.append(skill)
    # 补充常见中文技术表达，便于技术选题与场景匹配
    cn_terms = ("缓存", "索引", "事务", "并发", "线程池", "分布式锁", "超卖", "消息队列", "重试", "超时",
                "幂等", "异步", "组件通信", "响应式", "虚拟列表", "跨域", "性能优化", "浏览器缓存", "接口")
    for term in cn_terms:
        if term in text and term not in found:
            found.append(term)
    return found


def _match_resume_project(name: str, resume: ResumeProfile | None) -> ResumeProject | None:
    if not resume or not resume.projects or not name:
        return None
    low = name.casefold()
    for p in resume.projects:
        pn = p.name.casefold()
        if pn == low or pn in low or low in pn:
            return p
    return None


def _extract_slot_snippets(text: str) -> dict[str, str]:
    """用确定性规则从一段回答中提取五槽位线索，保证离线和单测稳定可用。"""
    sentences = [s.strip() for s in re.split(r"[。！？!\n；;]+", text) if s.strip()]
    out: dict[str, str] = {}
    for sent in sentences:
        low = sent.casefold()
        if "goal" not in out and any(k in sent for k in _GOAL_SIGNALS):
            out["goal"] = sent[:140]
        if "contribution" not in out and any(k in sent for k in (*_PERSONAL_SIGNALS, "负责", "开发了", "实现了", "主导", "承担")):
            # 只有「我们做了」而没有明确个人职责时，不填满 contribution
            if not (_COLLECTIVE_RE.search(sent) and not any(p in sent for p in _PERSONAL_SIGNALS)):
                out["contribution"] = sent[:140]
        if "architecture" not in out and (any(k in low for k in _ARCH_SIGNALS) or len(extract_mentioned_tech(sent)) >= 2):
            out["architecture"] = sent[:160]
        if "challenge" not in out and any(k in low for k in _CHALLENGE_SIGNALS):
            out["challenge"] = sent[:160]
        if "result" not in out and any(k in low for k in _RESULT_SIGNALS):
            out["result"] = sent[:160]
    return out


def _has_vague_metric(text: str) -> bool:
    if not _VAGUE_METRIC_RE.search(text):
        return False
    low = text.casefold()
    has_baseline = any(sig in low for sig in ("基线", "从", "降到", "提到", "对比", "p99", "p95", "毫秒", "ms", "qps", "tps"))
    has_method = any(sig in low for sig in ("压测", "jmeter", "wrk", "ab", "benchmark", "监控", "日志", "profiler", "lighthouse"))
    return not (has_baseline and has_method)


def _needs_personal_clarification(text: str, facts: ProjectFacts) -> bool:
    if facts.contribution:
        return False
    return bool(_COLLECTIVE_RE.search(text) and not any(p in text for p in _PERSONAL_SIGNALS))


def _detect_discrepancies(text: str, resume_proj: ResumeProject | None,
                          resume: ResumeProfile | None, existing: list[str]) -> list[str]:
    """检测候选人口述与简历之间的明显差异（例如简历写了某技术但口述明确表示没用/换了）。"""
    found = list(existing)
    if not text or not resume:
        return found
    resume_techs: list[str] = []
    if resume_proj:
        resume_techs.extend(resume_proj.tech_stack)
    resume_techs.extend(sk.name for sk in resume.skills)
    for m in _NEGATION_TECH_RE.finditer(text):
        negated = m.group(1).strip()
        for rt in resume_techs:
            if rt.casefold() in negated.casefold() or negated.casefold() in rt.casefold():
                note = f"简历写到「{rt}」，口述提到「{m.group(0)}」"
                if note not in found:
                    found.append(note)
    return found


def _recompute_gaps(state: ProjectState, *, text: str = "", resume_proj: ResumeProject | None = None,
                    resume: ResumeProfile | None = None) -> None:
    gaps: list[str] = []
    if state.needs_confirmation:
        gaps.append("confirm_project")

    # 检查新的口述-简历差异（未澄清的）
    for disc in _detect_discrepancies(text, resume_proj, resume, []):
        if disc not in state.discrepancies:
            state.discrepancies.append(disc)
        tag = f"discrepancy:{disc}"
        if tag not in state.asked_angles and tag not in gaps:
            gaps.append(tag)

    # 模糊集体表述 -> 优先澄清个人贡献
    if text and _needs_personal_clarification(text, state.facts) and "personal_contribution" not in state.asked_angles:
        gaps.append("personal_contribution")

    # 模糊量化指标 -> 优先追问基线与测量方式
    if text and _has_vague_metric(text) and "result_metric" not in state.asked_angles:
        gaps.append("result_metric")

    # 保留尚未解决的紧急缺口
    for old in state.pending_gaps:
        if old.startswith(("discrepancy:", "personal_contribution", "result_metric")):
            if old not in state.asked_angles and old not in gaps:
                gaps.append(old)

    # 按价值顺序补充五槽位缺口：个人贡献 -> 方案与取舍 -> 困难与解决 -> 结果与验证 -> 项目目标
    slot_order = [
        ("contribution", state.facts.contribution),
        ("architecture", state.facts.architecture),
        ("challenge", state.facts.challenge),
        ("result", state.facts.result),
        ("goal", state.facts.goal),
    ]
    for slot, val in slot_order:
        if not val and slot not in state.asked_angles and slot not in gaps:
            gaps.append(slot)

    state.pending_gaps = gaps


def _update_solo_flag(state: ProjectState, text: str) -> None:
    if any(s in text for s in _TEAM_SIGNALS):
        state.is_solo_project = False
    elif state.is_solo_project is None and any(s in text for s in _SOLO_SIGNALS):
        state.is_solo_project = True


def init_project_state(intro_text: str, intro_keywords: list[str],
                       resume: ResumeProfile | None, position: str) -> ProjectState:
    """自我介绍结束后初始化项目深挖状态。"""
    intro_projects = extract_project_hooks(intro_text, intro_keywords)
    resume_projects = [p.name for p in (resume.projects if resume else []) if p.name]

    # 若自我介绍原文直接提到简历里的项目名（即使不含特定后缀），也视为自我介绍主动提及
    for rp in resume_projects:
        if rp in intro_text and rp not in intro_projects:
            intro_projects.append(rp)
    intro_projects = [h for h in intro_projects if not any(h != other and h in other for other in intro_projects)]

    state = ProjectState(
        max_questions=rules.PROJECT_MAX_QUESTIONS,
        time_budget_sec=rules.PROJECT_TIME_BUDGET_SEC,
        tech_mentioned=extract_mentioned_tech(intro_text),
    )
    _update_solo_flag(state, intro_text)

    # 从自我介绍里先填充已有事实（绝不重复问已经讲清楚的内容）
    snippets = _extract_slot_snippets(intro_text)
    state.facts = ProjectFacts(**snippets)

    if len(intro_projects) == 1:
        state.selected_project = intro_projects[0]
        state.source = "self_intro"
        state.candidate_projects = intro_projects
    elif len(intro_projects) >= 2:
        state.candidate_projects = intro_projects[:3]
        # 检查是否明确标出了一个主力项目（如「主要负责/重点介绍」紧邻其中一个）
        primary = _detect_primary_project(intro_text, intro_projects)
        if primary:
            state.selected_project = primary
            state.source = "self_intro"
        else:
            state.selected_project = intro_projects[0]
            state.source = "self_intro"
            state.needs_confirmation = True
    elif resume_projects:
        state.selected_project = resume_projects[0]
        state.source = "resume"
        state.candidate_projects = resume_projects[:3]
        if len(resume_projects) >= 2:
            state.needs_confirmation = False  # 简历里直接挑首个核心项目开启，允许候选人改选
    else:
        state.selected_project = ""
        state.source = "coursework"

    matched = _match_resume_project(state.selected_project, resume)
    _recompute_gaps(state, text=intro_text, resume_proj=matched, resume=resume)
    return state


def _detect_primary_project(intro_text: str, projects: list[str]) -> str | None:
    """如果自我介绍里对某一个项目明显展开了职责/技术细节而其他只是一笔带过，返回该项目名。"""
    scores: list[tuple[int, str]] = []
    for name in projects:
        idx = intro_text.find(name)
        window = intro_text[max(0, idx - 12): idx + len(name) + 45] if idx >= 0 else ""
        score = 0
        if any(k in window for k in ("主导", "主要负责", "核心负责", "重点", "独立负责")):
            score += 2
        if any(k in window for k in ("负责", "实现", "解决", "优化")):
            score += 1
        scores.append((score, name))
    scores.sort(key=lambda x: x[0], reverse=True)
    if len(scores) >= 2 and scores[0][0] >= scores[1][0] + 2:
        return scores[0][1]
    return None


def update_project_state(state: ProjectState, answer_text: str, resume: ResumeProfile | None,
                         elapsed_delta_sec: float, *, current_angle: str = "") -> tuple[bool, bool, bool]:
    """根据候选人在项目环节的最新一轮回答更新 ProjectState。

    返回 (new_info_added, explicit_skip, entered_hypothetical)。
    """
    text = (answer_text or "").strip()
    state.elapsed_sec = round(state.elapsed_sec + max(0.0, elapsed_delta_sec), 1)
    _update_solo_flag(state, text)

    explicit_skip = any(sig in text for sig in _SKIP_SIGNALS)
    if explicit_skip:
        return False, True, False

    entered_hypothetical = False
    new_info = False

    # 1. 多项目确认轮
    if state.needs_confirmation:
        chosen = _resolve_confirmed_project(text, state.candidate_projects)
        if chosen:
            state.selected_project = chosen
            state.needs_confirmation = False
            new_info = True
        else:
            # 没明确选就沿用第一个，继续聊，不再卡在确认上
            state.needs_confirmation = False

    # 2. 询问课程设计/作业/个人练习轮
    if state.source == "coursework" and not state.selected_project:
        if is_no_experience_answer(text):
            state.source = "hypothetical"
            state.hypothetical_mode = True
            entered_hypothetical = True
            return True, False, True
        work = _affirmed_work(text)
        hooks = extract_project_hooks(work, [])
        if hooks:
            state.selected_project = hooks[0]
            new_info = True
        elif _PROJECT_ACTION.search(work) or (
            len(text) >= 12 and not any(g in text for g in ("没有", "没做", "不会", "不清楚"))
        ):
            state.selected_project = "你提到的课程作业或练习"
            new_info = True

    # 3. 合并本轮新提到的技术词
    for t in extract_mentioned_tech(text):
        if t not in state.tech_mentioned:
            state.tech_mentioned.append(t)
            new_info = True

    # 4. 如果这一轮明确回应了之前的差异澄清，接受候选人更正并消除差异项
    if current_angle.startswith("discrepancy:") and len(text) >= 8:
        new_info = True
        # 接受更正后，不再重复质疑同一条差异
        disc_desc = current_angle.removeprefix("discrepancy:")
        if disc_desc in state.discrepancies:
            state.discrepancies = [d for d in state.discrepancies if d != disc_desc]

    # 5. 如果本轮回应了指标测量方式或个人贡献澄清
    if current_angle == "result_metric" and (
        any(sig in text.casefold() for sig in _METRIC_METHOD_SIGNALS) or len(text) >= 18
    ):
        state.facts.result = _merge_fact(state.facts.result, text[:160])
        new_info = True
    if current_angle == "personal_contribution" and (
        any(p in text for p in _PERSONAL_SIGNALS) or len(text) >= 15
    ):
        state.facts.contribution = _merge_fact(state.facts.contribution, text[:160])
        new_info = True

    # 6. 常规五槽位填充
    snippets = _extract_slot_snippets(text)
    for slot in ("goal", "contribution", "architecture", "challenge", "result"):
        val = snippets.get(slot, "")
        old = getattr(state.facts, slot)
        if val and not old:
            setattr(state.facts, slot, val)
            new_info = True
        elif val and val not in old and len(val) >= 12:
            setattr(state.facts, slot, _merge_fact(old, val))
            new_info = True

    # 若回答直接回应了当前追问的槽位（即使未触发通用词表）
    if current_angle in ("goal", "contribution", "architecture", "challenge", "result"):
        old = getattr(state.facts, current_angle)
        if len(text) >= 14 and not any(g in text for g in ("不会", "不清楚", "忘了", "记不清", "没有更多", "就这些")):
            if not old:
                setattr(state.facts, current_angle, text[:160])
                new_info = True
            elif text[:20] not in old:
                setattr(state.facts, current_angle, _merge_fact(old, text[:160]))
                new_info = True

    if new_info:
        state.no_new_info_streak = 0
    else:
        state.no_new_info_streak += 1

    matched = _match_resume_project(state.selected_project, resume)
    _recompute_gaps(state, text=text, resume_proj=matched, resume=resume)
    return new_info, False, entered_hypothetical


def _merge_fact(old: str, addition: str) -> str:
    if not old:
        return addition[:220]
    if addition in old:
        return old
    return f"{old}；{addition}"[:260]


def _resolve_confirmed_project(text: str, candidates: list[str]) -> str | None:
    for c in candidates:
        if c in text:
            return c
    if len(candidates) >= 1 and any(k in text for k in ("第一个", "前者", "前面那个", "1")):
        return candidates[0]
    if len(candidates) >= 2 and any(k in text for k in ("第二个", "后者", "后面那个", "2")):
        return candidates[1]
    if len(candidates) >= 3 and any(k in text for k in ("第三个", "3")):
        return candidates[2]
    return None


def filled_slot_count(facts: ProjectFacts) -> int:
    return sum(1 for v in (facts.goal, facts.contribution, facts.architecture, facts.challenge, facts.result) if v)


def should_stop_project_dive(state: ProjectState, *, explicit_skip: bool, gave_up: bool,
                             off_topic_twice: bool) -> str:
    """判断是否应结束项目深挖并转入场景延伸；返回空串表示继续，非空串为停止原因。"""
    if explicit_skip:
        return "候选人要求跳过"
    if off_topic_twice:
        return "跑题拉回后仍未回应"
    if gave_up and (state.questions_asked >= 2 or state.no_new_info_streak >= 1):
        return "候选人无更多可补充"
    if state.hypothetical_mode and state.questions_asked >= 2:
        return "假设场景讨论已完成"
    if state.questions_asked >= state.max_questions:
        return f"已达项目提问上限（{state.max_questions} 次）"
    if state.elapsed_sec >= state.time_budget_sec:
        return "已达项目阶段时间预算"
    if state.no_new_info_streak >= rules.PROJECT_NO_NEW_INFO_LIMIT:
        return "连续两次未新增有效信息"

    has_urgent_gap = any(
        g.startswith(("confirm_project", "discrepancy:", "personal_contribution", "result_metric"))
        for g in state.pending_gaps
    )
    if (
        not state.needs_confirmation
        and not has_urgent_gap
        and state.questions_asked >= rules.PROJECT_MIN_TURNS_BEFORE_SUFFICIENT
        and filled_slot_count(state.facts) >= rules.PROJECT_MIN_SUFFICIENT_SLOTS
        and bool(state.facts.contribution)
    ):
        return "项目核心信息已充分"
    return ""


def next_project_question(state: ProjectState, resume: ResumeProfile | None,
                          position: str, style: str, *, is_opening: bool = False) -> tuple[str, str]:
    """根据当前项目状态和最高优先级缺口生成下一句单焦点问题。

    返回 (angle_key, question_text)。不编造未提及的技术栈或团队冲突。
    """
    proj = state.selected_project
    matched = _match_resume_project(proj, resume)

    # A. 明确无经历 -> 假设场景（不编造项目，不扣分）
    if state.hypothetical_mode:
        if "hypothetical_design" not in state.asked_angles:
            if position == "web_frontend":
                return "hypothetical_design", "没关系，没有完整项目经历不影响考察。假设现在要你做一个带搜索和筛选的商品列表页，你会怎么拆分组件并管理请求状态？"
            return "hypothetical_design", "没关系，没有完整项目经历不影响考察。假设现在要你做一个简单的商品下单接口，你会怎么设计表结构和扣减库存流程？"
        if "hypothetical_edge" not in state.asked_angles:
            if position == "web_frontend":
                return "hypothetical_edge", "顺着这个列表页，如果用户快速连续输入关键词，旧请求比新请求晚返回，你会怎么避免页面显示错乱？"
            return "hypothetical_edge", "顺着这个下单接口，如果多个请求同时来扣同一件商品的库存，你会怎么避免超卖？"
        return "hypothetical_wrap", "如果这个功能要上线给真实用户用，你最先会补哪类测试或监控？"

    # B. 两边都没有项目 -> 先问课程设计、作业或个人练习
    if state.source == "coursework" and not proj:
        return "coursework_probe", "刚才没听到具体项目，你可以挑一个做过的课程设计、大作业或个人练习来聊，最完整的是哪一个？"

    # C. 自我介绍提了多个项目且有歧义 -> 先问一句确认
    if state.needs_confirmation and len(state.candidate_projects) >= 2:
        p1, p2 = state.candidate_projects[0], state.candidate_projects[1]
        return "confirm_project", f"你刚才提到了「{p1}」和「{p2}」，这两个项目里你本人参与更深、最想展开聊的是哪一个？"

    # D. 挑最高优先级缺口
    gap = state.pending_gaps[0] if state.pending_gaps else ""

    # 1. 简历与口述差异 -> 中性澄清
    if gap.startswith("discrepancy:"):
        detail = gap.removeprefix("discrepancy:")
        return gap, f"核对一个小细节，{detail}。以你实际做过的为准，这块当时最后是怎么落地的？"

    # 2. 模糊集体表述 -> 澄清个人贡献
    if gap == "personal_contribution":
        return gap, f"刚才听你说「我们做了」，在「{proj}」里具体哪几个模块或关键逻辑是你本人独立设计并编码完成的？"

    # 3. 模糊量化指标 -> 追问指标定义、基线和测量方式
    if gap == "result_metric":
        if style == "pressure":
            return gap, f"你提到在「{proj}」里有明显提升，具体看的是哪个指标？优化前的基线是多少，你是用什么工具或数据验证出来的？"
        return gap, f"你提到「{proj}」做了优化并有明显提升，能说说具体指标、优化前的基线以及当时是怎么测出来的吗？"

    # 4. 首次切入简历项目（自我介绍没提项目，但简历里有）
    if is_opening and state.source == "resume" and proj:
        role_hint = f"，写到你负责「{matched.role[:36]}」" if matched and matched.role else ""
        return "contribution", f"简历里看到你做过「{proj}」{role_hint}，能先具体讲讲这个项目的目标和你本人负责的核心部分吗？"

    # 5. 五槽位依次补齐（引用候选人刚提到的具体项目名与技术）
    tech_hint = f"（比如你刚提到的 {state.tech_mentioned[0]}）" if state.tech_mentioned else ""

    if gap == "contribution":
        if is_opening:
            return "contribution", f"你刚才提到「{proj}」，能先说说这个项目要解决什么问题，以及其中哪一块是你本人具体负责的吗？"
        return "contribution", f"在「{proj}」里，你本人直接负责设计和实现的核心功能是哪一部分？"

    if gap == "architecture":
        if style == "pressure":
            return "architecture", f"在「{proj}」里你为什么选现在这套方案{tech_hint}？当时对比过哪些替代方案，如果流量或数据量翻十倍，这套设计最先顶不住的是哪里？"
        if style == "practice":
            return "architecture", f"在「{proj}」里，你负责的模块是怎么设计的{tech_hint}？可以从数据流向或当时做过的技术取舍讲起。"
        return "architecture", f"在「{proj}」中，你负责的核心部分采用了什么方案{tech_hint}？当时为什么这么选而不是别的做法？"

    if gap == "challenge":
        if style == "pressure":
            return "challenge", f"做「{proj}」时遇到最棘手的一次故障或边界问题是什么？当时怎么拿到证据定位根因的，怎么确定不是碰巧好了？"
        if style == "practice":
            return "challenge", f"做「{proj}」的过程中遇到过最难排查的一个问题是什么？可以按现象、排查步骤和最终解决来说。"
        return "challenge", f"「{proj}」开发或联调过程中遇到最难的一个问题是什么？你当时怎么一步步定位并解决的？"

    if gap == "result":
        if style == "pressure":
            return "result", f"「{proj}」做完后你怎么验证它真的达到了预期？有没有具体的测试数据、线上指标或能说明效果的证据？"
        return "result", f"「{proj}」最终的落地效果怎么样？你是怎么测试或验证自己负责这部分确实有效的？"

    if gap == "goal":
        return "goal", f"「{proj}」最开始要面向谁、解决什么核心痛点？"

    # 所有槽位都有内容但未达停止条件时，深挖一个未问过的边界/复盘点
    fallback_angles = [
        ("tradeoff_revisit", f"回头看「{proj}」，如果现在让你重构你负责的这部分，你最想改掉哪一个设计，为什么？"),
        ("boundary_check", f"在「{proj}」里，如果遇到异常输入或依赖故障，你负责的模块是怎么做容错和降级的？"),
    ]
    for key, qtext in fallback_angles:
        if key not in state.asked_angles:
            return key, qtext
    return "project_wrap", f"关于「{proj}」，还有哪一个你觉得最能体现自己工程能力的细节想补充？"


# ---------------------------------------------------------------- 场景题与行为题适配

_SCENE_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Redis": ("redis", "缓存", "热key", "击穿", "穿透", "雪崩", "分布式锁"),
    "MySQL": ("mysql", "sql", "索引", "慢查询", "订单", "数据库", "库存"),
    "事务与 MVCC": ("事务", "mvcc", "一致", "扣减", "报表", "订单", "库存"),
    "并发": ("并发", "线程", "线程池", "锁", "死锁", "异步", "调用"),
    "系统设计": ("秒杀", "超卖", "库存", "订单", "重试", "超时", "幂等", "批量", "导入", "外部", "模型", "调用"),
    "Spring IoC": ("spring", "bean", "测试", "mock", "依赖注入"),
    "JVM": ("jvm", "gc", "内存", "延迟", "尖峰"),
    "Promise 与 async": ("async", "await", "promise", "请求", "超时", "重试", "异步", "过期", "竞态", "搜索"),
    "Vue 组件通信": ("vue", "组件", "通信", "弹窗", "筛选", "props", "emit", "pinia", "vuex", "表单"),
    "Vue 响应式": ("vue", "响应式", "reactive", "ref", "列表", "更新"),
    "性能优化": ("列表", "搜索", "滚动", "卡顿", "性能", "大文件", "渲染"),
    "HTTP 缓存": ("缓存", "发布", "部署", "白屏", "静态资源", "vite"),
    "跨域": ("跨域", "cors", "接口", "上传", "域名"),
    "浏览器渲染": ("动画", "重排", "回流", "掉帧", "渲染", "css"),
}

_SCENE_QUESTION_SIGNALS: dict[str, tuple[str, ...]] = {
    "java-scene-001": ("秒杀", "超卖", "库存", "抢购", "扣减", "座位", "预约", "限购", "商品"),
    "java-scene-002": ("mysql", "索引", "慢查询", "explain", "订单", "查询", "数据库"),
    "java-scene-003": ("redis", "缓存", "击穿", "穿透", "雪崩", "热点", "降级"),
    "java-scene-004": ("死锁", "锁", "并发", "线程", "账户", "加锁"),
    "java-scene-005": ("事务", "mvcc", "报表", "隔离级别", "一致", "快照读"),
    "java-scene-006": ("spring", "bean", "ioc", "mock", "依赖注入", "支付", "测试"),
    "java-scene-007": ("jvm", "gc", "停顿", "延迟", "内存", "尖峰"),
    "java-scene-008": ("批量", "导入", "重试", "超时", "幂等", "消费", "消息", "入库", "任务", "外部", "模型", "重复"),
    "fe-scene-001": ("列表", "滚动", "卡顿", "虚拟列表", "渲染", "分页", "数据"),
    "fe-scene-002": ("动画", "掉帧", "重排", "回流", "渲染", "css"),
    "fe-scene-003": ("缓存", "发布", "部署", "白屏", "静态资源", "vite", "webpack"),
    "fe-scene-004": ("跨域", "cors", "上传", "域名", "代理"),
    "fe-scene-005": ("promise", "async", "await", "异步", "请求", "重试", "报错", "超时", "搜索"),
    "fe-scene-006": ("弹窗", "筛选", "状态", "组件通信", "props", "emit", "pinia", "vuex", "表单", "搜索", "vue"),
    "fe-scene-007": ("响应式", "reactive", "ref", "proxy", "vue"),
    "fe-scene-008": ("导入", "文件", "解析", "卡顿", "主线程", "worker", "大文件"),
}

_SOLO_FRIENDLY_BEHAVIOR_TOPICS = ("判断与取舍", "担当与复盘", "抗压", "学习能力", "需求澄清")


def _signal_in_text(signal: str, low_text: str) -> bool:
    if signal.isascii():
        return bool(re.search(r"(?<![a-z0-9_])" + re.escape(signal) + r"(?![a-z0-9_])", low_text))
    return signal in low_text


def pick_adapted_scene_question(bank: QuestionBank, position: str, state: ProjectState | None,
                                resume: ResumeProfile | None, exclude: set[str],
                                rng: random.Random) -> tuple[Question | None, str, str]:
    """结合刚聊完的项目挑选真正相关的场景题；无明确关联时切为独立工程场景，不生硬套项目名。"""
    pool = [q for q in bank.questions if q.type == "scene" and q.position == position and q.id not in exclude]
    if not pool:
        return None, "", ""

    context_text = _project_context_blob(state, resume).casefold()
    scored: list[tuple[int, Question]] = []
    for q in pool:
        score = 0
        specific_signals = _SCENE_QUESTION_SIGNALS.get(q.id)
        if specific_signals:
            for kw in specific_signals:
                if _signal_in_text(kw, context_text):
                    score += 3
        else:
            for kw in _SCENE_TOPIC_KEYWORDS.get(q.topic, ()):
                if _signal_in_text(kw, context_text):
                    score += 2
            for token in ("库存", "订单", "超卖", "超时", "重试", "缓存", "慢查询", "并发", "列表", "搜索", "筛选", "弹窗", "异步", "报错", "响应式"):
                if token in q.question and token in context_text:
                    score += 3
        scored.append((score, q))

    best_score = max(s for s, _ in scored)
    candidates = [q for s, q in scored if s == best_score]
    chosen = candidates[0] if len(candidates) == 1 else rng.choice(candidates)

    proj = state.selected_project if state and state.selected_project and not state.hypothetical_mode else ""
    if proj and best_score >= 6:
        adapted_text = f"结合你在「{proj}」里的实践，我们看一个相关场景：{chosen.question}"
        reason = f"基于项目「{proj}」的「{chosen.topic}」场景延伸"
        return chosen.model_copy(update={"question": adapted_text}), "project_adapted_scene", reason
    return chosen, "position_scene", f"独立工程场景考察「{chosen.topic}」"


def pick_adapted_behavior_question(bank: QuestionBank, position: str, state: ProjectState | None,
                                   exclude: set[str], rng: random.Random) -> tuple[Question | None, str, str]:
    """根据项目是否独立完成挑选合适行为题，独立项目不假设团队冲突，保留原考点与 key_points。"""
    pool = [q for q in bank.questions if q.type == "behavior" and q.position in (position, "common") and q.id not in exclude]
    if not pool:
        return None, "", ""

    is_solo = state.is_solo_project is True if state else False
    # 没有明确证据说明存在团队合作时，优先选独立项目也能回答的题型（取舍/复盘/抗压/学习）
    prefer_solo = is_solo or (state is not None and state.is_solo_project is None)
    preferred = [q for q in pool if q.topic in _SOLO_FRIENDLY_BEHAVIOR_TOPICS] if prefer_solo else pool
    chosen = rng.choice(preferred or pool)

    proj = state.selected_project if state and state.selected_project else ""
    if proj and state and not state.hypothetical_mode:
        adapted = f"结合你做「{proj}」或平时开发的实际经历，{chosen.question}"
        reason = f"结合项目「{proj}」的实际分工考察「{chosen.topic}」"
        return chosen.model_copy(update={"question": adapted}), "project_adapted_behavior", reason
    return chosen, "position_behavior", f"行为考察「{chosen.topic}」"


def _project_context_blob(state: ProjectState | None, resume: ResumeProfile | None) -> str:
    parts: list[str] = []
    if state:
        parts.append(state.selected_project)
        parts.extend(state.tech_mentioned)
        parts.extend([state.facts.goal, state.facts.contribution, state.facts.architecture,
                      state.facts.challenge, state.facts.result])
    if resume:
        for p in resume.projects:
            parts.extend([p.name, p.role, p.summary, *p.tech_stack, *p.challenges])
        parts.extend(sk.name for sk in resume.skills)
    return " ".join(p for p in parts if p)
