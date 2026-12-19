"""面试引擎：一场模拟面试的状态机。

一轮的流程：
    学生回答 → 逐题评估（评估模块）→ 决策（policy.decide，纯规则）
             → 面试官措辞（speaker，大模型或模板）→ 返回给前端

引擎只依赖三个可替换的部件：题库 QuestionBank、评估器 Evaluator、措辞器 Speaker，
外加一个可选的检索函数 retriever。都通过构造参数传进来，单测里换成假的即可。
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
from ..schemas import Answer, Chunk, InterviewerMessage, Question, TurnEvaluation
from . import rules
from .policy import decide
from .projects import extract_project_hooks
from .question_bank import QuestionBank
from .speaker import SpeakContext


class Evaluator(Protocol):
    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation: ...


class Speaker(Protocol):
    def say(self, ctx: SpeakContext) -> str: ...


Retriever = Callable[[str, str, int], list[Chunk]]
RETRIEVE_TOP_K = 4
log = logging.getLogger(__name__)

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
    question: str = ""
    turn_scores: list[float] = field(default_factory=list)
    follow_ups: int = 0
    hit_points: set[str] = field(default_factory=set)      # 这道题各轮累计答到的要点
    asked_points: set[str] = field(default_factory=set)    # 已经针对追问过的遗漏要点

    @property
    def score(self) -> float:
        if not self.turn_scores:
            return 0.0
        main, *follow_ups = self.turn_scores
        if not follow_ups:
            return main
        follow_up_avg = sum(follow_ups) / len(follow_ups)
        return round(rules.MAIN_QUESTION_WEIGHT * main + rules.FOLLOW_UP_WEIGHT * follow_up_avg, 2)


@dataclass
class InterviewSession:
    position: str
    bank: QuestionBank
    evaluator: Evaluator
    speaker: Speaker
    retriever: Retriever | None = None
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
    lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def __post_init__(self):
        if self.seed is not None:
            self._rng = random.Random(self.seed)
        self.tier = rules.start_tier(self.history_count, self.pressure)
        reason = "打开了压力面" if self.pressure else f"该岗位已练 {self.history_count} 次"
        self.tier_trace.append({"after_question": 0, "tier": self.tier, "reason": reason})

    # ------------------------------------------------------------------ 对外方法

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

        chunks = self._retrieve(stage, ans.text)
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
            self.project_hooks = extract_project_hooks(ans.text, ev.keywords)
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
            note = OFF_TOPIC_NOTE if ev.off_topic and self._pulled_back else ""
            self._close_question()
            return self._advance(note=note)

        rec.follow_ups += 1
        if d.action == "pull_back":
            self._pulled_back = True
            return self._emit("pull_back", question_text=self.current.question)
        if d.action == "follow_up_bank":
            self._used_follow_ups.add(d.follow_up_text)
        if d.action == "follow_up_missing":
            rec.asked_points.add(d.follow_up_text)
        return self._emit(d.action, follow_up_text=d.follow_up_text, last_answer=ans.text)

    def finish_early(self) -> InterviewerMessage:
        if self.finished:
            raise RuntimeError("面试已经结束")
        if not any(r.turn_scores for r in self.records):
            raise ValueError("请至少回答一道面试题后再结束")
        question_id = self.current.id
        while self.records and not self.records[-1].turn_scores:
            self.records.pop()
        self.finished = True
        self.current = None
        self.decisions.append({"question_id": question_id, "action": "end", "reason": "学生提前结束"})
        return self._emit("end", finished=True)

    # ------------------------------------------------------------------ 内部

    @property
    def stage(self) -> str:
        return rules.STAGES[self.stage_index][0]

    def _retrieve(self, stage: str, answer_text: str) -> list[Chunk]:
        """按「考点 + 题干 + 回答」检索岗位知识库，给评估器当参考。

        自我介绍和行为题与岗位技术知识无关，不检索。检索失败只记日志，不打断面试。
        同考点的片段排在前面，题库题目的 topic 与知识库二级标题一致。
        """
        if self.retriever is None or stage in ("self_intro", "behavior") or self.current is None:
            return []
        q = self.current
        query = f"{q.topic} {q.question} {answer_text}"
        try:
            chunks = list(self.retriever(query, self.position, RETRIEVE_TOP_K))
        except Exception as exc:  # 知识库读取失败时退回无参考评估
            log.warning("知识库检索失败，本轮不带参考：%s", type(exc).__name__)
            return []
        return sorted(chunks, key=lambda c: c.topic != q.topic)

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
                q = self._pick(qtype)
                if q is not None:
                    self.stage_asked += 1
                    self._start_question(q, name)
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

    def _start_question(self, q: Question, stage: str):
        self._asked.add(q.id)
        if "{project}" in q.question:
            used = sum(1 for r in self.records if r.stage == "project")
            hooks = self.project_hooks
            # 学生提了几个项目就轮着问；只提了一个就两轮都问它；一个都没提才用泛称
            project = hooks[used % len(hooks)] if hooks else "你做过的一个项目"
            q = q.model_copy(update={"question": q.question.replace("{project}", project)})
        self.current = q
        self._pulled_back = False
        self.records.append(QuestionRecord(question_id=q.id, stage=stage, topic=q.topic, question=q.question))

    def _emit(self, action: str, *, finished: bool = False, **ctx_kwargs) -> InterviewerMessage:
        ctx = SpeakContext(action=action, tier=self.tier, position=self.position, stage=self.stage,
                           history=self.turns[-6:], **ctx_kwargs)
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
                           "question": r.question,
                           "score": r.score, "follow_ups": r.follow_ups} for r in self.records],
            "tier_trace": self.tier_trace.copy(),
            "decisions": self.decisions.copy(),
        }
