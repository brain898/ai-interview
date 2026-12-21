"""面试引擎：一场模拟面试的状态机。

一轮的流程：
    学生回答 → 逐题评估（评估模块）→ 决策（policy.decide，纯规则）
             → 面试官措辞（speaker，大模型或模板）→ 返回给前端

题库、评估器、措辞器和项目题卡检索器通过构造参数传入，单测可替换。
"""
from __future__ import annotations

import logging
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock
from typing import Callable, Protocol

from ..asr import analyze_expression
from ..rag.knowledge import TOPIC_SECTIONS, read_topic
from ..rag.project_questions import ContextTurn, SelectedQuestion
from ..schemas import Answer, Chunk, InterviewerMessage, Question, TurnEvaluation
from . import rules
from .policy import decide
from .question_bank import QuestionBank
from .speaker import SpeakContext, TemplateSpeaker

logger = logging.getLogger(__name__)


class Evaluator(Protocol):
    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation: ...


class Speaker(Protocol):
    def say(self, ctx: SpeakContext) -> str: ...


KnowledgeReader = Callable[[str, str], dict[str, Chunk]]
ProjectRetriever = Callable[..., SelectedQuestion | Question | None]

SELF_INTRO = Question(id="self_intro", position="common", type="behavior", topic="自我介绍",
                      difficulty=1, question="请做一个简单的自我介绍",
                      key_points=["学校专业", "做过的项目或经历", "个人负责的部分和结果", "求职方向"])
SELF_INTRO_PULL_BACK = "请做一个自我介绍，讲清学校专业、做过的项目或经历、你负责的部分和结果"
OFF_TOPIC_NOTE = ("学生被拉回后仍然答非所问。先用一句话点明上一个问题没有回答，不展开；"
                  "下面要问的是另一道题，不要说「换个问法」「换个角度」")


@dataclass
class QuestionRecord:
    """一道主问题从问出到换题的全过程。"""
    question_id: str
    stage: str
    topic: str
    turn_scores: list[float] = field(default_factory=list)
    follow_ups: int = 0
    hit_points: set[str] = field(default_factory=set)      # 这道题各轮累计答到的要点
    asked_points: set[str] = field(default_factory=set)    # 已经针对追问过的遗漏要点

    @property
    def score(self) -> float:
        # 一道题的分 = 主问题和各次追问回答的平均分
        return round(sum(self.turn_scores) / len(self.turn_scores), 2) if self.turn_scores else 0.0


@dataclass
class InterviewSession:
    position: str
    bank: QuestionBank
    evaluator: Evaluator
    speaker: Speaker
    knowledge_reader: KnowledgeReader = read_topic
    project_retriever: ProjectRetriever | None = None
    history_count: int = 0                 # 这个用户在该岗位已经练过几场，决定起始档位
    pressure: bool = False
    weak_topics: list[str] = field(default_factory=list)   # 上次没答好的考点，优先抽
    seed: int | None = None

    session_id: str = field(default_factory=lambda: "s_" + uuid.uuid4().hex[:12])
    created_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    tier: str = "friendly"
    stage_index: int = 0
    stage_asked: int = 0
    current: Question | None = None
    finished: bool = False
    turns: list[dict] = field(default_factory=list)
    evaluations: list[TurnEvaluation] = field(default_factory=list)
    records: list[QuestionRecord] = field(default_factory=list)
    tier_trace: list[dict] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    project_hooks: list[str] = field(default_factory=list)

    _asked: set[str] = field(default_factory=set)
    _used_follow_ups: set[str] = field(default_factory=set)
    _pulled_back: bool = False
    _rng: random.Random = field(default_factory=random.Random)
    _self_intro: str = ""
    _knowledge_reference: list[Chunk] = field(default_factory=list)
    _project_reference: list[Chunk] | None = None
    _used_project_points: list[tuple[str, int | None, str]] = field(default_factory=list)
    _current_project_card: dict | None = None
    lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def __post_init__(self):
        if self.seed is not None:
            self._rng = random.Random(self.seed)
        self.tier = rules.start_tier(self.history_count, self.pressure)
        reason = "打开了压力面" if self.pressure else f"该岗位已练 {self.history_count} 次"
        self.tier_trace.append({"after_question": 0, "tier": self.tier, "reason": reason})

    # ------------------------------------------------------------------ 对外的两个方法

    def start(self) -> InterviewerMessage:
        self.current = SELF_INTRO
        self.stage_asked = 1
        return self._emit("open")

    def answer(self, ans: Answer) -> InterviewerMessage:
        if self.finished:
            raise RuntimeError("面试已经结束")
        if self.current is None:
            raise RuntimeError("还没开始，请先调用 start()")
        # 评分看校对后的回答，语速和口头禅只看实际说过的部分。
        asr = ans.asr if ans.input_type == "voice" else None
        duration = ans.duration_sec if asr else None
        stats = analyze_expression(asr.raw_text if asr else ans.text, duration)
        turn = {"role": "student", "text": ans.text, "input_type": ans.input_type,
                "duration_sec": duration, "question_id": self.current.id,
                "expression_stats": stats.model_dump()}
        if asr:
            turn["asr"] = asr.model_dump()

        stage = self.stage
        if stage == "reverse_qa":
            self.turns.append(turn)
            self.finished = True
            return self._emit("answer_reverse", reverse_question=ans.text, finished=True)

        chunks = self._retrieve()
        if chunks:
            turn["references"] = [c.chunk_id for c in chunks]
        ev = self.evaluator.evaluate(self.current, ans, chunks)
        self.turns.append(turn)
        self.evaluations.append(ev)

        if stage == "self_intro":
            # 自我介绍不追问，但跑题要拉回一次；拉回后还跑题，点明一句后直接进技术题
            if ev.off_topic and not self._pulled_back:
                self._pulled_back = True
                self.decisions.append({"question_id": SELF_INTRO.id, "action": "pull_back",
                                       "reason": "自我介绍跑题，拉回"})
                return self._emit("pull_back", question_text=SELF_INTRO_PULL_BACK)
            if ev.off_topic:
                self.decisions.append({"question_id": SELF_INTRO.id, "action": "next",
                                       "reason": "拉回后仍然跑题，进入技术题"})
            self._self_intro = "" if ev.off_topic else ans.text
            self.project_hooks = [k for k in ev.keywords if k]
            return self._advance(note=OFF_TOPIC_NOTE if ev.off_topic else "")

        rec = self.records[-1]
        rec.turn_scores.append(ev.overall)
        # 追问后的回答只针对追问，前几轮已经答到的要点不能再算漏，追问过的要点也不重复追
        rec.hit_points.update(ev.hit_points)
        pending = [p for p in ev.missed_points if p not in rec.hit_points and p not in rec.asked_points]
        limit = rules.follow_up_limit(self.tier, self.current.core)
        d = decide(self.current, ev.model_copy(update={"missed_points": pending}), answer_text=ans.text, follow_ups_done=rec.follow_ups,
                   limit=limit, used_follow_ups=self._used_follow_ups, pulled_back=self._pulled_back)
        self.decisions.append({"question_id": self.current.id, "action": d.action, "reason": d.reason})

        if d.action == "next":
            self._close_question()
            return self._advance(note=OFF_TOPIC_NOTE if ev.off_topic else "")

        rec.follow_ups += 1
        if d.action == "pull_back":
            self._pulled_back = True
            return self._emit("pull_back", question_text=self.current.question)
        if d.action == "follow_up_bank":
            self._used_follow_ups.add(d.follow_up_text)
        if d.action == "follow_up_missing":
            rec.asked_points.add(d.follow_up_text)
        return self._emit(d.action, follow_up_text=d.follow_up_text, last_answer=ans.text)

    # ------------------------------------------------------------------ 内部

    @property
    def stage(self) -> str:
        return rules.STAGES[self.stage_index][0]

    def _load_question_reference(self, q: Question | None, stage: str) -> list[Chunk]:
        """选题时按岗位和考点锁定正文，回答内容不参与读取。"""
        if q is None or stage not in ("tech", "scene"):
            return []
        try:
            sections = self.knowledge_reader(q.position, q.topic)
            if any(name not in sections or sections[name].position != q.position
                   or sections[name].topic != q.topic for name in TOPIC_SECTIONS):
                logger.warning("考点正文缺失或不匹配：%s/%s", q.position, q.topic)
                return []
            return [sections[name] for name in TOPIC_SECTIONS]
        except Exception:
            logger.exception("考点正文读取失败：%s/%s", q.position, q.topic)
            return []

    def _retrieve(self) -> list[Chunk]:
        """评分复用选题时确定的正文或项目题卡依据。"""
        if self._project_reference is not None:
            return list(self._project_reference)
        return list(self._knowledge_reference)

    def _close_question(self):
        """一道主问题结束：每满 UPGRADE_EVERY 道检查一次升档。"""
        scored = [r for r in self.records if r.turn_scores]
        n = len(scored)
        if n and n % rules.UPGRADE_EVERY == 0 and self.tier != "pressure":
            recent = scored[-rules.UPGRADE_EVERY:]
            avg = round(sum(r.score for r in recent) / len(recent), 2)
            if avg >= rules.UPGRADE_THRESHOLD:
                self.tier = rules.next_tier(self.tier)
                self.tier_trace.append({"after_question": n, "tier": self.tier,
                                        "reason": f"最近 {rules.UPGRADE_EVERY} 题均分 {avg}"})

    def _advance(self, note: str = "") -> InterviewerMessage:
        """问本环节的下一题；本环节问够了就进入下一个环节。题库里没题的环节直接跳过。

        note 是给面试官措辞的补充说明，例如上一题拉回后仍然跑题。
        """
        changed_stage = False
        while True:
            name, qtype, quota = rules.STAGES[self.stage_index]
            if self.stage_asked < quota:
                if name == "reverse_qa":
                    self.stage_asked += 1
                    self.current = Question(id="reverse_qa", position="common", type="behavior",
                                            topic="反问", difficulty=1, question="你有什么想问我的吗？")
                    return self._emit("reverse_qa", note=note)
                if name == "project" and self.project_retriever is not None:
                    q, reference = self._next_project_question()
                    if q is None:
                        q = self._pick(qtype)
                else:
                    q, reference = self._pick(qtype), None
                if q is not None:
                    self.stage_asked += 1
                    self._start_question(q, name, reference)
                    return self._emit("next_stage" if changed_stage else "ask",
                                      question_text=self.current.question, note=note)
            if self.stage_index + 1 >= len(rules.STAGES):
                self.finished = True
                return self._emit("end", finished=True, note=note)
            self.stage_index += 1
            self.stage_asked = 0
            changed_stage = True

    def _pick(self, qtype: str) -> Question | None:
        lo, hi = rules.TIER_RULES[self.tier]["difficulty"]
        return self.bank.pick(position=self.position, qtype=qtype, difficulty=(lo, hi),
                              exclude=self._asked, prefer_topics=self.weak_topics, rng=self._rng)

    def _start_question(self, q: Question, stage: str, reference: list[Chunk] | None = None):
        self._asked.add(q.id)
        if "{project}" in q.question:
            used = sum(1 for r in self.records if r.stage == "project")
            hooks = self.project_hooks
            # 学生提了几个项目就轮着问；只提了一个就两轮都问它；一个都没提才用泛称
            project = hooks[used % len(hooks)] if hooks else "你做过的一个项目"
            q = q.model_copy(update={"question": q.question.replace("{project}", project)})
        self.current = q
        self._pulled_back = False
        self._knowledge_reference = self._load_question_reference(q, stage)
        self._project_reference = list(reference) if reference is not None else None
        if stage != "project" or reference is None:
            self._current_project_card = None
        self.records.append(QuestionRecord(question_id=q.id, stage=stage, topic=q.topic))

    def _project_context(self) -> tuple[tuple[ContextTurn, ...], str]:
        """取项目环节的最近回答和更早对话；进入项目环节前两者都为空。"""
        start = next((index for index, turn in enumerate(self.turns)
                      if turn["role"] == "interviewer" and turn.get("stage") == "project"), None)
        if start is None:
            return (), ""
        last_student = next((index for index in range(len(self.turns) - 1, start, -1)
                             if self.turns[index]["role"] == "student"), None)
        if last_student is None:
            return (), ""
        history = tuple(
            ContextTurn("interviewer" if turn["role"] == "interviewer" else "student", turn["text"])
            for turn in self.turns[start:last_student]
        )
        return history[-6:], self.turns[last_student]["text"]

    def _next_project_question(self) -> tuple[Question | None, list[Chunk] | None]:
        """调用题卡检索；返回 None 时由调用方退回项目模板，保证面试继续。"""
        assert self.project_retriever is not None
        history, recent = self._project_context()
        used = sum(1 for record in self.records if record.stage == "project")
        hooks = self.project_hooks
        project = hooks[used % len(hooks)] if hooks else "你做过的一个项目"
        lo, hi = rules.TIER_RULES[self.tier]["difficulty"]
        try:
            result = self.project_retriever(
                position=self.position, intro=self._self_intro, recent=recent,
                project=project, exclude=set(self._asked), difficulty=(lo, hi),
                history=history, used_points=tuple(self._used_project_points), rng=self._rng,
            )
        except Exception:
            logger.exception("项目题卡检索失败，退回项目模板：position=%s", self.position)
            return None, None
        if isinstance(result, SelectedQuestion):
            if result.question.id in self._asked:
                logger.warning("题卡返回已问过的题目，退回项目模板：%s", result.question.id)
                return None, None
            self._used_project_points.append(
                (result.question.id, result.rubric.follow_up_index, result.rubric.point_id))
            self.decisions.append({
                "question_id": result.question.id,
                "action": "project_card",
                "reason": (f"题卡命中评分范围「{result.rubric.point_id}」"
                           f"（{result.rubric.original}），学生原话引用自{result.quote_from}"),
            })
            self._current_project_card = result.record()
            return result.question, list(result.reference)
        if isinstance(result, Question):
            return result, None
        return None, None

    def _emit(self, action: str, *, finished: bool = False, **ctx_kwargs) -> InterviewerMessage:
        ctx = SpeakContext(action=action, tier=self.tier, position=self.position, stage=self.stage,
                           history=self.turns[-6:], **ctx_kwargs)
        if self._current_project_card is not None and action in ("ask", "next_stage", "pull_back"):
            # 项目题卡已由选题模型改写，保持问句与本轮评分范围一致。
            text = TemplateSpeaker().say(ctx)
        else:
            text = self.speaker.say(ctx)
        msg = InterviewerMessage(text=text, stage=self.stage, action=action,
                                 question_id=self.current.id if self.current else None,
                                 tier=self.tier, finished=finished)
        self.turns.append({"role": "interviewer", "text": text, "action": action,
                           "stage": self.stage, "question_id": msg.question_id, "tier": self.tier})
        return msg

    def snapshot(self) -> dict:
        """给前端和评估报告用的完整记录。"""
        return {
            "session_id": self.session_id,
            "position": self.position,
            "created_at": self.created_at,
            "finished": self.finished,
            "stage": self.stage,
            "tier": self.tier,
            "turns": self.turns.copy(),
            "evaluations": [e.model_dump() for e in self.evaluations],
            "questions": [{"question_id": r.question_id, "stage": r.stage, "topic": r.topic,
                           "score": r.score, "follow_ups": r.follow_ups} for r in self.records],
            "tier_trace": self.tier_trace.copy(),
            "decisions": self.decisions.copy(),
            "knowledge_reference": [chunk.model_dump() for chunk in self._knowledge_reference],
            "project_state": {
                "intro": self._self_intro,
                "used_points": [list(point) for point in self._used_project_points],
                "reference": ([chunk.model_dump() for chunk in self._project_reference]
                              if self._project_reference is not None else None),
                "current_card": self._current_project_card,
            },
        }
