"""把引擎定好的动作变成面试官说的一句话。

有两种实现：
- TemplateSpeaker：固定句式，不调大模型。单测用它，大模型挂了也用它兜底。
- LLMSpeaker：调大模型，按用户选择的面试风格（练习/标准/压力）调整问法。失败时自动退回模板。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from .. import llm
from ..config import POSITIONS_FILE

log = logging.getLogger(__name__)

# 岗位 id 到中文名，从 knowledge_base/positions.json 读，见 docs/接口约定.md 第一节第 0 条
POSITION_NAMES = {p["id"]: p["name"] for p in json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))}


@dataclass
class SpeakContext:
    action: str
    tier: str
    position: str
    stage: str
    style: str = "standard"        # practice / standard / pressure
    question_text: str = ""        # 要问的题（新题或被拉回的原题）
    follow_up_text: str = ""       # 预写追问原文、项目追问原文、方向提示词或要追问的遗漏要点
    last_answer: str = ""          # 学生上一轮的回答
    reverse_question: str = ""     # 反问环节学生问的问题
    history: list[dict] = field(default_factory=list)  # 最近几轮对话，给大模型衔接用
    note: str = ""                 # 引擎补充说明，例如上一题拉回后仍然跑题
    project_name: str = ""         # 当前讨论的项目名（用于自然过渡）


def _effective_style(ctx: SpeakContext) -> str:
    if ctx.style in ("practice", "standard", "pressure"):
        return ctx.style
    return {"friendly": "practice", "probing": "standard", "pressure": "pressure"}.get(ctx.tier, "standard")


class TemplateSpeaker:
    def say(self, ctx: SpeakContext) -> str:
        pos = POSITION_NAMES.get(ctx.position, ctx.position)
        style = _effective_style(ctx)
        a = ctx.action
        if a == "open":
            if style == "practice":
                return f"你好，欢迎参加{pos}岗位的练习面试，全程大概二三十分钟。先做个简单的自我介绍，可以顺带说说你最近做过的项目或练习。"
            if style == "pressure":
                return f"你好，我是今天的{pos}岗位面试官，面试约三十分钟，我会重点核实你的项目细节和技术依据。先做个简短的自我介绍吧。"
            return f"你好，我是今天的面试官，负责{pos}岗位的技术面试，大概三十分钟。先做个简单的自我介绍，说说你的背景和最熟悉的项目吧。"

        prefix = "这个问题你没有回答，先跳过。" if ctx.note else ""
        if a == "ask":
            if style == "pressure" and not ctx.question_text.startswith("请"):
                return prefix + ctx.question_text
            return prefix + ctx.question_text
        if a == "next_stage":
            if ctx.stage == "project":
                # 项目首问本身已经自然引用候选人刚提到的项目或简历，不再机械报幕
                return prefix + ctx.question_text
            if ctx.stage == "scene":
                if ctx.project_name and ctx.project_name in ctx.question_text:
                    return prefix + ctx.question_text
                return prefix + "换一个独立的工程场景来看：" + ctx.question_text
            if ctx.stage == "behavior":
                if ctx.project_name and ctx.project_name in ctx.question_text:
                    return prefix + ctx.question_text
                return prefix + "聊完技术方案，想了解一下你平时推进任务的方式。" + ctx.question_text
            if ctx.stage == "tech":
                return prefix + f"接下来集中看几个{pos}的基础和技术问题。" + ctx.question_text
            return prefix + ctx.question_text
        if a == "follow_up_project":
            return ctx.follow_up_text
        if a == "clarify_project":
            return ctx.follow_up_text
        if a == "follow_up_hint":
            direction = ctx.follow_up_text or "核心机制和使用场景"
            return f"先不着急，可以试着从「{direction}」在实际请求里的触发流程或解决的问题切入想一想，说说你的思路。"
        if a == "follow_up_bank":
            if style == "pressure":
                return f"进一步核实一下：{ctx.follow_up_text}"
            return ctx.follow_up_text
        if a == "follow_up_missing":
            if style == "practice":
                return f"刚才还没展开「{ctx.follow_up_text}」，你可以从它的作用或使用场景的角度补充一下吗？"
            if style == "pressure":
                return f"「{ctx.follow_up_text}」这一块刚才没有交代清楚，能给出具体机制或边界条件吗？"
            return f"刚才没听你讲到「{ctx.follow_up_text}」，这一块能具体说说吗？"
        if a == "pull_back":
            return f"你说的内容和问题无关。回到刚才的问题：{ctx.question_text}"
        if a == "reverse_qa":
            return prefix + "我这边的问题差不多了。你有什么想问我的吗？"
        if a == "answer_reverse":
            return "这个问题入职后团队会有更具体的介绍。今天的面试就到这里，感谢你的时间。"
        if a == "end":
            return prefix + "今天的面试就到这里，感谢你的时间。"
        raise ValueError(f"未知动作 {a}")


STYLE_PERSONA = {
    "practice": "专业平和、清晰引导。学生卡住时只给一句思考方向提示，绝对不泄露答案结论。",
    "standard": "严肃克制、自然直接，不寒暄，追问具体实现与取舍，回答含糊时要求说具体。",
    "pressure": "保持职业礼貌但要求严格，重点追问事实证据、数据基线、反例和边界条件，例如「高并发或异常场景下怎么保证」「这个数据是怎么测出来的」。不给提示，不使用侮辱或贬低语气。",
}

SYSTEM_PROMPT = """你是一家互联网公司的一线工程师，正在面试{pos}岗位的候选人。
要求：
- 第一人称，像真人面试官说话，口语化，一次只问一个重点，控制在一到三句。
- 不说自己是 AI，不机械报幕（「现在进入某某环节」「下面第几题」），不预告答案，不打分。
- 不夸奖，不附和。不要用「好的」「嗯」「不错」「很好」「明白了」开头，不要重复问候选人已经说过的事实。
- 过渡尽量引用候选人刚才提到的具体项目或事实。
- 引擎给你的问题意图和核心技术点必须完整保留，不能改题、不能加无关问题、不能编造候选人没提过的技术或团队冲突。
- 换题时不要评价难度，不说「换个简单的」「聊点更基础的」。
- 只输出面试官要说的话，不要加引号、旁白或括号说明。
面试风格：{persona}"""

ACTION_GUIDE = {
    "open": "开场：自报身份（{pos}方向面试官），说明大约三十分钟，请候选人简短自我介绍并提到最近做过的项目或实践。",
    "ask": "不评价上一轮，直接提出这个问题（一次只问一个重点）：{q}",
    "next_stage": "自然过渡到下一个话题（不要机械报幕环节名），直接问：{q}",
    "follow_up_project": "围绕候选人刚提到的项目事实继续单点追问，保留问题核心不要发散：{f}",
    "clarify_project": "用中性、客气的语气核对一下项目选择或简历差异，一次只问这一句：{f}",
    "follow_up_hint": "候选人当前卡住了。围绕「{f}」给一句思考方向提示，引导他自己组织思路，绝对不要透露任何答案结论。",
    "follow_up_bank": "针对候选人刚才的回答继续追问：{f}",
    "follow_up_missing": "候选人刚才没讲到要点「{f}」。围绕它提一个具体问题让他自己说，问句里不能泄露要点结论，例如要点是「需要手动 unlock」就问「加锁之后怎么释放」。",
    "pull_back": "候选人刚才答非所问。用一句话直接指出偏题，不客套，然后重新问：{q}",
    "reverse_qa": "提问环节结束，礼貌邀请候选人反问。",
    "answer_reverse": "候选人反问：「{r}」。站在面试官角度简短客观回答，然后结束面试并致谢。",
    "end": "结束面试并致谢。",
}


class LLMSpeaker:
    def __init__(self, fallback: TemplateSpeaker | None = None):
        self.fallback = fallback or TemplateSpeaker()

    def say(self, ctx: SpeakContext) -> str:
        from .rules import STAGE_NAMES

        pos = POSITION_NAMES.get(ctx.position, ctx.position)
        style = _effective_style(ctx)
        guide = ACTION_GUIDE[ctx.action].format(
            pos=pos, q=ctx.question_text, f=ctx.follow_up_text,
            r=ctx.reverse_question, stage=STAGE_NAMES.get(ctx.stage, ctx.stage))
        if ctx.note:
            guide = f"{ctx.note}。{guide}"
        messages = [{"role": "system",
                     "content": SYSTEM_PROMPT.format(pos=pos, persona=STYLE_PERSONA[style])}]
        for turn in ctx.history[-6:]:
            role = "assistant" if turn["role"] == "interviewer" else "user"
            messages.append({"role": role, "content": turn["text"]})
        messages.append({"role": "user", "content": f"[引擎指令，候选人看不到] {guide}"})
        try:
            text = llm.chat(messages, temperature=0.6, max_tokens=300, timeout=10).strip()
            return text or self.fallback.say(ctx)
        except llm.LLMError as e:
            log.warning("面试官措辞调用失败，改用模板：%s", e)
            return self.fallback.say(ctx)
