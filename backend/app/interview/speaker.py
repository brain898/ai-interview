"""把引擎定好的动作变成面试官说的一句话。

有两种实现：
- TemplateSpeaker：固定句式，不调大模型。单测用它，大模型挂了也用它兜底。
- LLMSpeaker：调大模型，按档位换语气，说得更像真人。失败时自动退回模板。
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
    question_text: str = ""        # 要问的题（新题或被拉回的原题）
    follow_up_text: str = ""       # 预写追问原文，或要追问的遗漏要点
    last_answer: str = ""          # 学生上一轮的回答
    reverse_question: str = ""     # 反问环节学生问的问题
    history: list[dict] = field(default_factory=list)  # 最近几轮对话，给大模型衔接用


class TemplateSpeaker:
    def say(self, ctx: SpeakContext) -> str:
        pos = POSITION_NAMES.get(ctx.position, ctx.position)
        a = ctx.action
        if a == "open":
            return f"你好，我是今天的面试官，负责{pos}岗位的技术面试，大概三十分钟。先做个简单的自我介绍吧。"
        if a == "ask":
            return ctx.question_text
        if a == "next_stage":
            lead = {"tech": "好，我们先聊几个技术问题。", "project": "接下来聊聊你做过的项目。",
                    "scene": "换个方向，给你一个场景。", "behavior": "最后问一个工作方式上的问题。"}
            return lead.get(ctx.stage, "") + ctx.question_text
        if a == "follow_up_bank":
            return ctx.follow_up_text
        if a == "follow_up_missing":
            return f"刚才没听你讲到「{ctx.follow_up_text}」，这一块能具体说说吗？"
        if a == "pull_back":
            return f"我们先回到刚才的问题：{ctx.question_text}"
        if a == "reverse_qa":
            return "我这边的问题差不多了。你有什么想问我的吗？"
        if a == "answer_reverse":
            return "这个问题入职后团队会有更具体的介绍。今天的面试就到这里，感谢你的时间。"
        if a == "end":
            return "今天的面试就到这里，感谢你的时间。"
        raise ValueError(f"未知动作 {a}")


TIER_PERSONA = {
    "friendly": "语气温和，节奏放慢。学生卡住时给一点提示。",
    "probing": "专业克制，不夸奖，不寒暄，追问细节和原理。",
    "pressure": "冷淡直接，带质疑，例如「数据量扩大一百倍还适用吗」「你确定？」。不给提示。",
}

SYSTEM_PROMPT = """你是一家互联网公司的一线工程师，正在面试{pos}岗位的实习生。
要求：
- 第一人称，像真人面试官说话，口语化，一次只说一到三句。
- 不说自己是 AI，不夸奖，不当场评价回答好坏，不报「第几题」。
- 引擎给你的问题内容必须原样问出来，技术点不能改、不能加，只能调整措辞和衔接。
- 换题时不要评价难度，不说「换个简单的」「聊点更基础的」。
- 只输出面试官要说的话，不要加引号、旁白或括号说明。
语气：{persona}"""

ACTION_GUIDE = {
    "open": "开场：自报身份（{pos}方向的面试官），说明大约三十分钟，请学生做自我介绍。",
    "ask": "自然衔接上一轮，然后问这道题：{q}",
    "next_stage": "换到「{stage}」环节，用一句话过渡，然后问：{q}",
    "follow_up_bank": "针对学生刚才的回答追问：{f}",
    "follow_up_missing": "学生刚才没讲到「{f}」，就这一点追问，不要直接说出答案。",
    "pull_back": "学生刚才的回答偏离了问题，礼貌地把话题拉回来，重新问：{q}",
    "reverse_qa": "面试问题结束，请学生提问。",
    "answer_reverse": "学生反问：「{r}」。站在面试官的角度简短回答，然后结束面试并致谢。",
    "end": "结束面试并致谢。",
}


class LLMSpeaker:
    def __init__(self, fallback: TemplateSpeaker | None = None):
        self.fallback = fallback or TemplateSpeaker()

    def say(self, ctx: SpeakContext) -> str:
        from .rules import STAGE_NAMES

        pos = POSITION_NAMES.get(ctx.position, ctx.position)
        guide = ACTION_GUIDE[ctx.action].format(
            pos=pos, q=ctx.question_text, f=ctx.follow_up_text,
            r=ctx.reverse_question, stage=STAGE_NAMES.get(ctx.stage, ctx.stage))
        messages = [{"role": "system",
                     "content": SYSTEM_PROMPT.format(pos=pos, persona=TIER_PERSONA[ctx.tier])}]
        for turn in ctx.history[-6:]:
            role = "assistant" if turn["role"] == "interviewer" else "user"
            messages.append({"role": role, "content": turn["text"]})
        messages.append({"role": "user", "content": f"[引擎指令，学生看不到] {guide}"})
        try:
            text = llm.chat(messages, temperature=0.7, max_tokens=300).strip()
            return text or self.fallback.say(ctx)
        except llm.LLMError as e:
            log.warning("面试官措辞调用失败，改用模板：%s", e)
            return self.fallback.say(ctx)
